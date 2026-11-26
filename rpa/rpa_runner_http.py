import json
import os
from pathlib import Path

from playwright.sync_api import (
    TimeoutError as PlaywrightTimeoutError,
    expect,
    sync_playwright
)


MOCK_SYSTEM_URL = "http://127.0.0.1:3000/"


def load_rpa_request(project_dir):
    """
    从外部JSON文件读取模拟的Dify请求。
    """

    request_path = (
        project_dir /
        "rpa_request_test.json"
    )

    if not request_path.exists():
        raise FileNotFoundError(
            "没有找到RPA请求文件："
            f"{request_path}"
        )

    try:
        with request_path.open(
            "r",
            encoding="utf-8"
        ) as request_file:

            data = json.load(
                request_file
            )

    except json.JSONDecodeError as error:
        raise ValueError(
            "rpa_request_test.json不是有效JSON："
            f"第{error.lineno}行，"
            f"第{error.colno}列"
        ) from error

    if not isinstance(data, dict):
        raise ValueError(
            "RPA请求必须是JSON对象"
        )

    print(
        "已读取RPA请求：",
        request_path
    )

    return data


# 普通输入框字段映射表
TEXT_FIELD_MAPPING = [
    ("application_id", "#application-id"),
    ("feishu_record_id", "#feishu-record-id"),
    ("approval.review_comment", "#review-comment"),
    ("employee.employee_id", "#employee-id"),
    ("employee.traveler_role", "#traveler-role"),
    ("project.project_name", "#project-name"),
    ("project.trip_purpose", "#trip-purpose"),
    ("trip.departure", "#departure"),
    ("trip.destination", "#destination"),
    ("trip.outbound_date", "#outbound-date"),
    ("trip.return_date", "#return-date"),
    ("trip.duration_days", "#duration-days"),
    (
        "reimbursement.claimed_amount_cny",
        "#claimed-amount"
    ),
    (
        "reimbursement.approved_amount_cny",
        "#approved-amount"
    )
]


# 下拉选择字段映射表
SELECT_FIELD_MAPPING = [
    ("task_type", "#task-type"),
    ("trip.trip_type", "#trip-type"),
    ("reimbursement.expense_type", "#expense-type"),
    (
        "reimbursement.payment_method",
        "#payment-method"
    ),
    ("reimbursement.currency", "#currency")
]


# 凭证字段映射表
FILE_UPLOAD_MAPPING = [
    {
        "file_index": 1,
        "material_type": "eticket_itinerary",
        "keyword": "lacuna",
        "display_name": "电子客票行程单"
    },
    {
        "file_index": 2,
        "material_type": "invoice",
        "keyword": "invoice",
        "display_name": "发票"
    },
    {
        "file_index": 3,
        "material_type": "payment_proof",
        "keyword": "payment",
        "display_name": "支付凭证"
    },
    {
        "file_index": 4,
        "material_type": "booking_confirmation",
        "keyword": "booking",
        "display_name": "订票确认单"
    },
    {
        "file_index": 5,
        "material_type": "actual_travel_proof",
        "keyword": "boarding",
        "display_name": "实际出行证明"
    }
]


def get_nested_value(data, field_path):
    """
    根据employee.employee_id这样的路径，
    从rpa_request中取得对应值。
    """

    value = data

    for field_name in field_path.split("."):
        value = value[field_name]

    return value


def set_readonly_value(
    page,
    selector,
    value
):
    """
    给网页只读字段写入Dify传来的系统数据。
    """

    page.locator(selector).evaluate(
        """
        (element, value) => {
            element.value = value;

            element.dispatchEvent(
                new Event(
                    "input",
                    {bubbles: true}
                )
            );

            element.dispatchEvent(
                new Event(
                    "change",
                    {bubbles: true}
                )
            );
        }
        """,
        value
    )


def find_test_file(
    folder,
    keywords
):
    """
    根据多个可能出现的关键词寻找文件。
    """

    allowed_extensions = {
        ".png",
        ".jpg",
        ".jpeg",
        ".pdf"
    }

    files = [
        file
        for file in folder.iterdir()
        if (
            file.is_file()
            and file.suffix.lower()
            in allowed_extensions
        )
    ]

    matched_files = []

    for file in files:

        lower_name = file.name.lower()

        if any(
            keyword.lower() in lower_name
            for keyword in keywords
        ):
            matched_files.append(file)

    if not matched_files:
        raise FileNotFoundError(
            "没有找到包含关键词"
            f"{keywords}的测试凭证"
        )

    if len(matched_files) > 1:
        raise ValueError(
            "找到多个包含关键词"
            f"{keywords}的文件："
            f"{[file.name for file in matched_files]}"
        )

    return matched_files[0]


def run_rpa(
    rpa_request,
    pause_before_close=True
):

    project_dir = Path(
        __file__
    ).resolve().parent

    evidence_dir = (
        project_dir /
        "evidence"
    )

    test_files_dir = (
        project_dir /
        "test_files"
    )

    evidence_dir.mkdir(
        exist_ok=True
    )

    if not test_files_dir.exists():
        raise FileNotFoundError(
            "没有找到test_files文件夹"
        )

    print(
        "Python读取的凭证文件夹：",
        test_files_dir
    )

    print("文件夹中的实际文件：")

    for test_file in test_files_dir.iterdir():
        print(
            repr(test_file.name),
            "扩展名：",
            repr(test_file.suffix)
        )


    with sync_playwright() as playwright:

        browser = (
            playwright.chromium.launch(
                channel="msedge",
                headless=False,
                slow_mo=300,
                args=[
                    "--no-proxy-server"
                ]
            )
        )

        page = browser.new_page()

        # 打开模拟系统
        page.goto(
            MOCK_SYSTEM_URL,
            wait_until="commit",
            timeout=30000
        )

        # 本地页面收到响应后，分别确认登录控件和脚本已加载。
        # 不再依赖可能被浏览器环境拖住的DOMContentLoaded事件。
        page.locator(
            "#login-username"
        ).wait_for(
            state="visible",
            timeout=15000
        )

        page.wait_for_function(
            "typeof window.showApp === 'function'",
            timeout=15000
        )

        print("1. Microsoft Edge启动成功")

        # 自动登录
        page.locator(
            "#login-username"
        ).fill(os.environ["CASE4_DEMO_USERNAME"])

        page.locator(
            "#login-password"
        ).fill(os.environ["CASE4_DEMO_PASSWORD"])

        page.locator(
            "#login-submit"
        ).click()

        try:
            page.get_by_role(
                "heading",
                name="RPA信息录入"
            ).wait_for(
                state="visible",
                timeout=10000
            )

        except PlaywrightTimeoutError as error:
            browser.close()

            raise RuntimeError(
                "登录失败：没有进入RPA信息录入页面"
            ) from error

        print("2. 自动登录成功")

        # 填写普通输入框
        for (
            field_path,
            selector
        ) in TEXT_FIELD_MAPPING:

            value = get_nested_value(
                rpa_request,
                field_path
            )

            page.locator(
                selector
            ).fill(
                str(value)
            )

            print(
                f"已填写：{field_path}"
            )

        # 填写下拉选择框
        for (
            field_path,
            selector
        ) in SELECT_FIELD_MAPPING:

            value = get_nested_value(
                rpa_request,
                field_path
            )

            page.locator(
                selector
            ).select_option(
                str(value)
            )

            print(
                f"已选择：{field_path}"
            )

        # 写入只读审批状态
        set_readonly_value(
            page,
            "#approval-status",
            rpa_request[
                "approval"
            ][
                "approval_status"
            ]
        )

        print("3. 业务字段填写完成")

        # 检查员工档案是否匹配
        expect(
            page.locator(
                "#employee-name"
            )
        ).to_have_value(
            "测试人员",
            timeout=5000
        )

        print("4. 员工档案匹配通过")
        # 从rpa_request读取凭证清单
        materials = rpa_request.get(
            "materials"
        )

        if not isinstance(materials, dict):
            raise ValueError(
                "materials必须是JSON对象"
            )

        material_summary = materials.get(
            "material_summary"
        )

        reimbursement_files = materials.get(
            "reimbursement_files"
        )

        if not isinstance(
            material_summary,
            list
        ):
            raise ValueError(
                "material_summary必须是数组"
            )

        if not material_summary:
            raise ValueError(
                "material_summary不能为空"
            )

        if not isinstance(
            reimbursement_files,
            list
        ):
            raise ValueError(
                "reimbursement_files必须是数组"
            )

        # 根据file_index建立文件索引
        file_by_index = {}

        for file_record in reimbursement_files:

            if not isinstance(
                file_record,
                dict
            ):
                raise ValueError(
                    "每个凭证文件必须是JSON对象"
                )

            file_index = file_record.get(
                "file_index"
            )

            if not isinstance(
                file_index,
                int
            ):
                raise ValueError(
                    "凭证file_index必须是整数"
                )

            if file_index in file_by_index:
                raise ValueError(
                    "发现重复的凭证file_index："
                    f"{file_index}"
                )

            file_by_index[
                file_index
            ] = file_record

        expected_file_count = len(
            material_summary
        )

        # 确认网页生成了对应数量的上传框
        upload_inputs = page.locator(
            '#attachment-list '
            'input[type="file"]'
        )

        expect(
            upload_inputs
        ).to_have_count(
            expected_file_count,
            timeout=5000
        )

        print(
            "5. 已发现凭证上传框：",
            expected_file_count
        )

        material_display_names = {
            item["material_type"]:
                item["display_name"]
            for item in FILE_UPLOAD_MAPPING
        }

        uploaded_files = []

        # 根据material_summary中的file_index逐份上传
        for material in material_summary:

            if not isinstance(
                material,
                dict
            ):
                raise ValueError(
                    "每个material_summary项目"
                    "必须是JSON对象"
                )

            file_index = material.get(
                "file_index"
            )

            material_type = material.get(
                "material_type"
            )

            file_record = file_by_index.get(
                file_index
            )

            if file_record is None:
                raise FileNotFoundError(
                    "没有找到file_index为"
                    f"{file_index}的凭证文件记录"
                )

            file_material_type = (
                file_record.get(
                    "material_type"
                )
            )

            if (
                file_material_type
                and
                file_material_type
                !=
                material_type
            ):
                raise ValueError(
                    "凭证类型不一致："
                    f"file_index={file_index}"
                )

            # HTTP正式接入后优先使用下载后的local_path。
            # 当前测试阶段使用test_files中的file_name。
            local_path = file_record.get(
                "local_path"
            )

            if local_path:

                local_file = Path(
                    local_path
                )

            else:

                file_name = file_record.get(
                    "file_name"
                )

                if (
                    not isinstance(
                        file_name,
                        str
                    )
                    or
                    not file_name.strip()
                ):
                    raise ValueError(
                        "凭证缺少file_name："
                        f"file_index={file_index}"
                    )

                safe_file_name = Path(
                    file_name
                ).name

                local_file = (
                    test_files_dir /
                    safe_file_name
                )

            if not local_file.is_file():
                raise FileNotFoundError(
                    "没有找到凭证文件："
                    f"{local_file}"
                )

            upload_selector = (
                "#attachment-file-"
                f"{file_index}"
            )

            upload_input = page.locator(
                upload_selector
            )

            upload_input.wait_for(
                state="attached",
                timeout=5000
            )

            upload_input.set_input_files(
                str(local_file)
            )

            state_selector = (
                "#attachment-state-"
                f"{file_index}"
            )

            expect(
                page.locator(
                    state_selector
                )
            ).to_contain_text(
                local_file.name,
                timeout=5000
            )

            uploaded_files.append(
                {
                    "file_index":
                        file_index,

                    "material_type":
                        material_type,

                    "file_name":
                        local_file.name
                }
            )

            display_name = (
                material_display_names.get(
                    material_type,
                    material_type
                )
            )

            print(
                "已上传：",
                file_index,
                display_name,
                "→",
                local_file.name
            )

        if (
            len(uploaded_files)
            !=
            expected_file_count
        ):
            raise ValueError(
                "实际上传数量与凭证清单不一致"
            )

        print(
            "6. 凭证全部选择完成：",
            len(uploaded_files)
        )

        # 点击“提交信息”
        page.locator(
            "#entry-submit"
        ).click()

        try:
            page.get_by_role(
                "heading",
                name="创建报销单"
            ).wait_for(
                state="visible",
                timeout=10000
            )

        except PlaywrightTimeoutError:

            error_box = page.locator(
                "#entry-errors"
            )

            if error_box.is_visible():
                error_text = (
                    error_box.inner_text()
                )
            else:
                error_text = (
                    "未进入创建报销单页面，"
                    "网页没有显示具体原因"
                )

            failed_path = (
                evidence_dir /
                "confirmation_failed.png"
            )

            page.screenshot(
                path=str(failed_path),
                full_page=True
            )

            print(
                "7. 提交前校验失败"
            )

            print(
                "错误内容：",
                error_text
            )

            print(
                "失败截图：",
                failed_path
            )

            if pause_before_close:
                input(
                    "检查页面后，"
                    "按回车关闭浏览器："
                )

            browser.close()

            raise RuntimeError(
                "提交前校验失败："
                f"{error_text}"
            )
        # 核对确认页申请编号
        expect(
            page.locator(
                "#confirm-application-id"
            )
        ).to_have_text(
            rpa_request["application_id"]
        )

        # 核对提交金额
        expected_amount_text = (
            "¥"
            f"{rpa_request['reimbursement']['approved_amount_cny']:,.2f}"
        )

        expect(
            page.locator(
                "#confirm-amount"
            )
        ).to_have_text(
            expected_amount_text
        )

        # 核对凭证数量
        expect(
            page.locator(
                "#confirm-attachment-count"
            )
        ).to_have_text(
            "5份凭证"
        )

        # 核对6项提交前检查
        check_items = page.locator(
            "#final-check-list li"
        )

        expect(
            check_items
        ).to_have_count(6)

        for index in range(
            check_items.count()
        ):
            expect(
                check_items.nth(index)
            ).to_contain_text(
                "通过"
            )

        # 核对确认页中的5个文件名
        confirmation_attachments = (
            page.locator(
                "#confirmation-attachments"
            )
        )

        for uploaded_file in uploaded_files:

            expect(
                confirmation_attachments
            ).to_contain_text(
                uploaded_file["file_name"]
            )

        print(
            "7. 确认页内容核对通过"
        )

        confirmation_path = (
            evidence_dir /
            "confirmation_ready.png"
        )

        page.screenshot(
            path=str(confirmation_path),
            full_page=True
        )

        print(
            "8. 确认页截图已保存"
        )

        # 正式提交
        page.locator(
            "#confirm-submit"
        ).click()

        try:
            page.get_by_role(
                "heading",
                name="报销单提交成功"
            ).wait_for(
                state="visible",
                timeout=10000
            )

        except PlaywrightTimeoutError:

            failed_path = (
                evidence_dir /
                "formal_submit_failed.png"
            )

            page.screenshot(
                path=str(failed_path),
                full_page=True
            )

            raise RuntimeError(
                "点击正式提交后，"
                "没有进入提交成功页面"
            )

        print(
            "9. 正式提交成功"
        )

        # 读取目标系统返回结果
        target_record_id = (
            page.locator(
                "#result-record-id"
            ).inner_text().strip()
        )

        result_application_id = (
            page.locator(
                "#result-application-id"
            ).inner_text().strip()
        )

        result_feishu_id = (
            page.locator(
                "#result-feishu-id"
            ).inner_text().strip()
        )

        result_employee = (
            page.locator(
                "#result-employee"
            ).inner_text().strip()
        )

        result_project = (
            page.locator(
                "#result-project"
            ).inner_text().strip()
        )

        result_amount = (
            page.locator(
                "#result-amount"
            ).inner_text().strip()
        )

        result_attachments = (
            page.locator(
                "#result-attachments"
            ).inner_text().strip()
        )

        result_time = (
            page.locator(
                "#result-time"
            ).inner_text().strip()
        )

        # 再次核对结果页关键字段
        if (
            result_application_id
            != rpa_request["application_id"]
        ):
            raise ValueError(
                "结果页申请编号与RPA任务不一致"
            )

        if (
            result_feishu_id
            != rpa_request["feishu_record_id"]
        ):
            raise ValueError(
                "结果页飞书记录ID不一致"
            )

        if result_amount != expected_amount_text:
            raise ValueError(
                "结果页提交金额不一致"
            )

        if result_attachments != "5份":
            raise ValueError(
                "结果页凭证数量不一致"
            )

        # 保存成功页面截图
        result_screenshot = (
            evidence_dir /
            "submission_success.png"
        )

        page.screenshot(
            path=str(result_screenshot),
            full_page=True
        )

        # 组装RPA输出
        rpa_result = {
            "application_id":
                result_application_id,

            "feishu_record_id":
                result_feishu_id,

            "execution_status":
                "success",

            "operation":
                "created",

            "target_record_id":
                target_record_id,

            "submission_status":
                "submitted",

            "submitted_amount_cny":
                rpa_request[
                    "reimbursement"
                ][
                    "approved_amount_cny"
                ],

            "employee":
                result_employee,

            "project":
                result_project,

            "attachment_results": [
                {
                    **uploaded_file,
                    "upload_status":
                        "success"
                }
                for uploaded_file
                in uploaded_files
            ],

            "attachment_count": 5,

            "attempt_count": 1,

            "target_submitted_at":
                result_time,

            "evidence": {
                "confirmation_screenshot":
                    str(confirmation_path),

                "success_screenshot":
                    str(result_screenshot)
            },

            "error": None,

            "message":
                "报销单提交成功"
        }

        # 创建结果文件夹
        results_dir = (
            project_dir /
            "results"
        )

        results_dir.mkdir(
            exist_ok=True
        )

        result_json_path = (
            results_dir /
            "rpa_result.json"
        )

        result_json_path.write_text(
            json.dumps(
                rpa_result,
                ensure_ascii=False,
                indent=2
            ),
            encoding="utf-8"
        )

        print(
            "10. 已读取报销结果"
        )

        print(
            "报销单号：",
            target_record_id
        )

        print(
            "结果JSON：",
            result_json_path
        )

        print("")
        print(
            json.dumps(
                rpa_result,
                ensure_ascii=False,
                indent=2
            )
        )

        if pause_before_close:
            input(
                "请检查提交成功页面，"
                "然后按回车关闭浏览器："
            )

        browser.close()

        return rpa_result

def main():

    project_dir = Path(
        __file__
    ).resolve().parent

    rpa_request = load_rpa_request(
        project_dir
    )

    return run_rpa(
        rpa_request,
        pause_before_close=True
    )


if __name__ == "__main__":

    try:
        main()

    except Exception as error:

        print("")
        print("==============================")
        print("RPA执行失败")
        print(
            "错误类型：",
            type(error).__name__
        )
        print(
            "错误内容：",
            error
        )
        print("==============================")

        input(
            "复制错误信息后，"
            "按回车结束："
        )
	
