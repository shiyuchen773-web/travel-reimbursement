import json
import os
from datetime import datetime
from pathlib import Path

from playwright.sync_api import (
    TimeoutError as PlaywrightTimeoutError,
    expect,
    sync_playwright,
)


MOCK_SYSTEM_URL = "http://127.0.0.1:3001/"
RUNNER_VERSION = "1.2"
RUNNER_MODE = "playwright_field_by_field"


# 日期和数字控件使用fill保证格式稳定；
# 普通文本控件使用键盘逐字输入，方便观察RPA过程。
DIRECT_FILL_SELECTORS = {
    "#approved-amount",
    "#outbound-date",
    "#return-date",
    "#duration-days",
}


TEXT_FIELD_MAPPING = [
    ("application_id", "#application-id"),
    ("feishu_record_id", "#feishu-record-id"),
    ("approval.approved_amount_cny", "#approved-amount"),
    ("approval.approval_note", "#approval-note"),
    ("employee.employee_id", "#employee-id"),
    ("employee.traveler_role", "#traveler-role"),
    ("project.project_name", "#project-name"),
    ("project.trip_purpose", "#trip-purpose"),
    ("trip.departure", "#departure"),
    ("trip.destination", "#destination"),
    ("trip.outbound_date", "#outbound-date"),
    ("trip.return_date", "#return-date"),
    ("trip.duration_days", "#duration-days"),
    ("selected_plan", "#selected-plan"),
]


SELECT_FIELD_MAPPING = [
    ("task_type", "#task-type"),
    ("approval.currency", "#currency"),
    ("approval.payment_method", "#payment-method"),
    ("trip.trip_type", "#trip-type"),
]


def get_nested_value(data, field_path):
    value = data

    for field_name in field_path.split("."):
        if not isinstance(value, dict) or field_name not in value:
            raise ValueError(f"RPA请求缺少字段：{field_path}")

        value = value[field_name]

    return value


def set_readonly_value(page, selector, value):
    page.locator(selector).evaluate(
        """
        (element, newValue) => {
            element.value = newValue ?? "";
            element.dispatchEvent(
                new Event("input", {bubbles: true})
            );
            element.dispatchEvent(
                new Event("change", {bubbles: true})
            );
        }
        """,
        value,
    )


def format_policy_result(value):
    if isinstance(value, (dict, list)):
        return json.dumps(
            value,
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )

    return str(value or "").strip()


def validate_rpa_request(rpa_request):
    if not isinstance(rpa_request, dict):
        raise ValueError("RPA请求必须是JSON对象")

    required_objects = (
        "approval",
        "employee",
        "project",
        "trip",
        "execution",
    )

    for field_name in required_objects:
        if not isinstance(rpa_request.get(field_name), dict):
            raise ValueError(f"{field_name}必须是JSON对象")

    if rpa_request.get("task_type") != "travel_application_entry":
        raise ValueError(
            "事前差旅Runner只接受"
            "task_type=travel_application_entry"
        )

    if (
        rpa_request["approval"].get("approval_status")
        != "approved"
    ):
        raise ValueError("事前差旅申请尚未获得人工批准")

    required_text_fields = (
        "application_id",
        "feishu_record_id",
        "employee.employee_id",
        "employee.traveler_role",
        "project.project_name",
        "project.trip_purpose",
        "trip.departure",
        "trip.destination",
        "trip.outbound_date",
        "selected_plan",
    )

    for field_path in required_text_fields:
        value = get_nested_value(rpa_request, field_path)

        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"字段不能为空：{field_path}")

    if not format_policy_result(rpa_request.get("policy_result")):
        raise ValueError("policy_result不能为空")

    trip_type = get_nested_value(rpa_request, "trip.trip_type")
    return_date = rpa_request["trip"].get("return_date")

    if trip_type == "round_trip" and not return_date:
        raise ValueError("往返行程必须提供return_date")

    duration_days = get_nested_value(
        rpa_request,
        "trip.duration_days",
    )

    if (
        isinstance(duration_days, bool)
        or not isinstance(duration_days, int)
        or duration_days <= 0
    ):
        raise ValueError("trip.duration_days必须是正整数")

    approved_amount = get_nested_value(
        rpa_request,
        "approval.approved_amount_cny",
    )

    if (
        isinstance(approved_amount, bool)
        or not isinstance(approved_amount, (int, float))
        or approved_amount <= 0
    ):
        raise ValueError(
            "approval.approved_amount_cny必须大于0"
        )


def load_test_request(project_dir):
    request_path = (
        project_dir
        / "travel_application_request_test.json"
    )

    if not request_path.exists():
        raise FileNotFoundError(
            "没有找到事前差旅测试请求文件："
            f"{request_path}"
        )

    try:
        return json.loads(
            request_path.read_text(encoding="utf-8")
        )
    except json.JSONDecodeError as error:
        raise ValueError(
            "travel_application_request_test.json"
            "不是有效JSON："
            f"第{error.lineno}行，第{error.colno}列"
        ) from error


def run_travel_application_rpa(
    rpa_request,
    pause_before_close=True,
    evidence_dir=None,
):
    validate_rpa_request(rpa_request)

    project_dir = Path(__file__).resolve().parent

    if evidence_dir is None:
        evidence_path = (
            project_dir
            / "evidence"
            / "travel_application"
        )
    else:
        evidence_path = Path(evidence_dir)

    evidence_path.mkdir(parents=True, exist_ok=True)

    browser = None

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(
                channel="msedge",
                headless=False,
                slow_mo=250,
                args=["--no-proxy-server"],
            )

            page = browser.new_page()

            page.goto(
                MOCK_SYSTEM_URL,
                wait_until="commit",
                timeout=30000,
            )

            page.locator("#login-username").wait_for(
                state="visible",
                timeout=15000,
            )

            page.wait_for_function(
                "typeof window.case4TravelMock === 'object'",
                timeout=15000,
            )

            print("1. Microsoft Edge启动成功")

            page.locator("#login-username").fill(os.environ["CASE4_DEMO_USERNAME"])
            page.locator("#login-password").fill(os.environ["CASE4_DEMO_PASSWORD"])
            page.locator("#login-submit").click()

            try:
                page.get_by_role(
                    "heading",
                    name="事前差旅申请录入",
                ).wait_for(
                    state="visible",
                    timeout=10000,
                )
            except PlaywrightTimeoutError as error:
                raise RuntimeError(
                    "登录失败：没有进入事前差旅申请录入页面"
                ) from error

            print("2. 自动登录成功")

            print(
                "录入模式：Playwright逐字段填写，"
                "未使用网页数据注入"
            )

            # 先展示空白表单，再开始自动录入，
            # 方便人工确认数据确实由RPA填写。
            page.wait_for_timeout(1500)

            # 不调用网页内部的loadRequest注入整包数据。
            # 以下字段必须由Playwright逐项操作，
            # 才能真实展示RPA在目标系统中的录入过程。
            for field_path, selector in TEXT_FIELD_MAPPING:
                value = get_nested_value(
                    rpa_request,
                    field_path,
                )
                field = page.locator(selector)
                field.scroll_into_view_if_needed()

                text_value = str(value or "")

                if selector in DIRECT_FILL_SELECTORS:
                    field.fill(text_value)
                else:
                    field.fill("")

                    if text_value:
                        field.type(
                            text_value,
                            delay=12,
                        )

            for field_path, selector in SELECT_FIELD_MAPPING:
                value = get_nested_value(
                    rpa_request,
                    field_path,
                )
                page.locator(selector).select_option(str(value))

            set_readonly_value(
                page,
                "#approval-status",
                rpa_request["approval"]["approval_status"],
            )

            policy_result_text = format_policy_result(
                rpa_request.get("policy_result")
            )
            policy_result_field = page.locator(
                "#policy-result"
            )
            policy_result_field.scroll_into_view_if_needed()
            policy_result_field.fill("")
            policy_result_field.type(
                policy_result_text,
                delay=8,
            )

            page.locator("#employee-id").dispatch_event("change")

            expect(page.locator("#employee-feedback")).to_contain_text(
                "员工档案已匹配",
                timeout=5000,
            )

            print("3. 事前差旅申请字段填写完成")
            print("4. 员工档案匹配通过")

            page.locator("#continue-button").click()

            try:
                page.get_by_role(
                    "heading",
                    name="提交前确认",
                ).wait_for(
                    state="visible",
                    timeout=10000,
                )
            except PlaywrightTimeoutError as error:
                error_box = page.locator("#entry-errors")
                error_text = (
                    error_box.inner_text().strip()
                    if error_box.is_visible()
                    else "网页未显示具体原因"
                )

                failure_screenshot = (
                    evidence_path
                    / "travel_confirmation_failed.png"
                )
                page.screenshot(
                    path=str(failure_screenshot),
                    full_page=True,
                )

                raise RuntimeError(
                    "事前差旅提交前校验失败："
                    f"{error_text}"
                ) from error

            expect(
                page.locator("#confirm-application-id")
            ).to_have_text(rpa_request["application_id"])

            expected_amount_text = (
                "¥"
                f"{rpa_request['approval']['approved_amount_cny']:,.2f}"
            )

            expect(
                page.locator("#confirm-approved-amount")
            ).to_have_text(expected_amount_text)

            expect(
                page.locator("#confirm-selected-plan")
            ).to_have_text(rpa_request["selected_plan"])

            confirmation_screenshot = (
                evidence_path
                / "travel_confirmation_ready.png"
            )
            page.screenshot(
                path=str(confirmation_screenshot),
                full_page=True,
            )

            print("5. 提交前确认页核对通过")

            page.locator("#submit-application").click()

            try:
                page.get_by_role(
                    "heading",
                    name="差旅申请提交成功",
                ).wait_for(
                    state="visible",
                    timeout=10000,
                )
            except PlaywrightTimeoutError as error:
                failure_screenshot = (
                    evidence_path
                    / "travel_submission_failed.png"
                )
                page.screenshot(
                    path=str(failure_screenshot),
                    full_page=True,
                )

                raise RuntimeError(
                    "点击确认提交后，没有进入成功页面"
                ) from error

            travel_application_no = (
                page.locator(
                    "#result-travel-application-no"
                ).inner_text().strip()
            )
            result_application_id = (
                page.locator(
                    "#result-application-id"
                ).inner_text().strip()
            )
            result_feishu_record_id = (
                page.locator(
                    "#result-feishu-record-id"
                ).inner_text().strip()
            )
            submission_status = (
                page.locator(
                    "#result-status"
                ).inner_text().strip()
            )
            displayed_submitted_at = (
                page.locator(
                    "#result-submitted-at"
                ).inner_text().strip()
            )

            latest_submission = page.evaluate(
                "window.case4TravelMock.getLatestSubmission()"
            )

            if result_application_id != rpa_request["application_id"]:
                raise ValueError(
                    "结果页业务编号与RPA请求不一致"
                )

            if (
                result_feishu_record_id
                != rpa_request["feishu_record_id"]
            ):
                raise ValueError(
                    "结果页飞书记录ID与RPA请求不一致"
                )

            if submission_status != "submitted":
                raise ValueError(
                    "结果页提交状态不是submitted"
                )

            if not travel_application_no.startswith("TRIP-"):
                raise ValueError(
                    "目标系统未返回有效差旅申请单号"
                )

            if not isinstance(latest_submission, dict):
                raise ValueError(
                    "目标系统没有保存有效提交结果"
                )

            target_submitted_at = (
                latest_submission.get("target_submitted_at")
                or displayed_submitted_at
            )

            success_screenshot = (
                evidence_path
                / "travel_submission_success.png"
            )
            page.screenshot(
                path=str(success_screenshot),
                full_page=True,
            )

            rpa_result = {
                "application_id": result_application_id,
                "feishu_record_id": result_feishu_record_id,
                "execution_status": "success",
                "operation": "created",
                "travel_application_no": travel_application_no,
                "target_record_id": travel_application_no,
                "submission_status": submission_status,
                "approved_amount_cny": rpa_request[
                    "approval"
                ]["approved_amount_cny"],
                "attempt_count": 1,
                "runner_version": RUNNER_VERSION,
                "runner_mode": RUNNER_MODE,
                "target_submitted_at": target_submitted_at,
                "evidence": {
                    "confirmation_screenshot": str(
                        confirmation_screenshot
                    ),
                    "success_screenshot": str(
                        success_screenshot
                    ),
                },
                "error": None,
                "message": "差旅申请提交成功",
            }

            results_dir = project_dir / "results"
            results_dir.mkdir(exist_ok=True)

            result_json_path = (
                results_dir
                / "travel_application_rpa_result.json"
            )
            result_json_path.write_text(
                json.dumps(
                    rpa_result,
                    ensure_ascii=False,
                    indent=2,
                    allow_nan=False,
                ),
                encoding="utf-8",
            )

            print("6. 事前差旅申请提交成功")
            print("差旅申请单号：", travel_application_no)
            print("结果JSON：", result_json_path)
            print(
                json.dumps(
                    rpa_result,
                    ensure_ascii=False,
                    indent=2,
                )
            )

            if pause_before_close:
                input(
                    "请检查提交成功页面，"
                    "然后按回车关闭浏览器："
                )

            return rpa_result

        finally:
            if browser is not None:
                browser.close()


def run_rpa(
    rpa_request,
    pause_before_close=True,
    evidence_dir=None,
):
    """兼容统一RPA服务的调用入口。"""

    return run_travel_application_rpa(
        rpa_request=rpa_request,
        pause_before_close=pause_before_close,
        evidence_dir=evidence_dir,
    )


def main():
    project_dir = Path(__file__).resolve().parent
    rpa_request = load_test_request(project_dir)

    return run_travel_application_rpa(
        rpa_request=rpa_request,
        pause_before_close=True,
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("")
        print("==============================")
        print("事前差旅RPA执行失败")
        print("错误类型：", type(error).__name__)
        print("错误内容：", error)
        print("发生时间：", datetime.now().isoformat())
        print("==============================")
        input("复制错误信息后，按回车结束：")
