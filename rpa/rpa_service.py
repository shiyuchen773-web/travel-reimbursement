import json
import shutil
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from threading import Lock
from urllib import error as urllib_error
from urllib import request as urllib_request
from uuid import uuid4

from flask import (
    Flask,
    jsonify,
    request
)

from rpa_runner_http import (
    run_rpa as run_reimbursement_rpa
)
from travel_application_runner import (
    run_rpa as run_travel_application_rpa
)


app = Flask(__name__)

# 同一时间只允许执行一个RPA任务，
# 避免多个Edge窗口同时操作测试系统。
rpa_lock = Lock()


def create_rpa_run_id():
    """
    为每次RPA运行生成唯一编号。
    """

    time_text = datetime.now().strftime(
        "%Y%m%d-%H%M%S"
    )

    random_text = (
        uuid4()
        .hex[:6]
        .upper()
    )

    return f"RPA-{time_text}-{random_text}"


def validate_request(data):
    """
    按task_type执行HTTP入口基础校验。
    """

    errors = []

    common_required_fields = [
        "task_type",
        "application_id",
        "feishu_record_id",
        "approval",
        "employee",
        "project",
        "trip",
        "execution"
    ]

    for field_name in common_required_fields:
        if field_name not in data:
            errors.append(
                f"缺少字段：{field_name}"
            )

    task_type = data.get("task_type")

    allowed_task_types = (
        "travel_reimbursement_entry",
        "travel_application_entry"
    )

    if task_type not in allowed_task_types:
        errors.append(
            "不支持的task_type："
            f"{task_type}"
        )

    approval = data.get("approval")

    if isinstance(approval, dict):
        if (
            approval.get("approval_status")
            != "approved"
        ):
            errors.append(
                "人工审批状态不是approved"
            )
    elif "approval" in data:
        errors.append(
            "approval必须是JSON对象"
        )

    if task_type == "travel_reimbursement_entry":
        reimbursement_required_fields = [
            "reimbursement",
            "materials",
            "validation"
        ]

        for field_name in reimbursement_required_fields:
            if field_name not in data:
                errors.append(
                    f"报销任务缺少字段：{field_name}"
                )

        materials = data.get("materials")

        if isinstance(materials, dict):
            if not isinstance(
                materials.get("material_summary"),
                list
            ):
                errors.append(
                    "material_summary必须是数组"
                )

            if not isinstance(
                materials.get("reimbursement_files"),
                list
            ):
                errors.append(
                    "reimbursement_files必须是数组"
                )
        elif "materials" in data:
            errors.append(
                "materials必须是JSON对象"
            )

    elif task_type == "travel_application_entry":
        travel_required_fields = [
            "selected_plan",
            "policy_result"
        ]

        for field_name in travel_required_fields:
            if field_name not in data:
                errors.append(
                    f"事前差旅任务缺少字段：{field_name}"
                )

        selected_plan = data.get("selected_plan")

        if (
            "selected_plan" in data
            and (
                not isinstance(selected_plan, str)
                or not selected_plan.strip()
            )
        ):
            errors.append(
                "selected_plan必须是非空字符串"
            )

        policy_result = data.get("policy_result")

        if (
            "policy_result" in data
            and not isinstance(
                policy_result,
                (dict, list, str)
            )
        ):
            errors.append(
                "policy_result必须是Object、Array或String"
            )

    execution = data.get("execution")

    if (
        "execution" in data
        and not isinstance(execution, dict)
    ):
        errors.append(
            "execution必须是JSON对象"
        )

    return errors


def write_json_file(file_path, data):
    """
    将任务快照或执行结果写入JSON文件。
    """

    file_path.write_text(
        json.dumps(
            data,
            ensure_ascii=False,
            indent=2
        ),
        encoding="utf-8"
    )


def download_rpa_files(
    rpa_request,
    run_dir
):
    """
    下载请求中的远程凭证，
    并将本地路径写回local_path。
    """

    materials = rpa_request.get(
        "materials"
    )

    if not isinstance(materials, dict):
        raise ValueError(
            "materials必须是JSON对象"
        )

    reimbursement_files = materials.get(
        "reimbursement_files"
    )

    if not isinstance(
        reimbursement_files,
        list
    ):
        raise ValueError(
            "reimbursement_files必须是数组"
        )

    if not reimbursement_files:
        raise ValueError(
            "reimbursement_files不能为空"
        )

    files_dir = run_dir / "files"
    files_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    allowed_extensions = {
        ".png",
        ".jpg",
        ".jpeg",
        ".pdf"
    }

    used_indexes = set()
    used_names = set()

    for file_record in reimbursement_files:
        if not isinstance(file_record, dict):
            raise ValueError(
                "每个凭证文件必须是JSON对象"
            )

        file_index = file_record.get(
            "file_index"
        )

        if (
            not isinstance(file_index, int)
            or file_index <= 0
        ):
            raise ValueError(
                "凭证file_index必须是正整数"
            )

        if file_index in used_indexes:
            raise ValueError(
                "发现重复的凭证file_index："
                f"{file_index}"
            )

        used_indexes.add(file_index)

        file_name = file_record.get(
            "file_name"
        )

        if (
            not isinstance(file_name, str)
            or not file_name.strip()
        ):
            raise ValueError(
                "凭证缺少file_name："
                f"file_index={file_index}"
            )

        # 只保留文件名，防止请求控制保存目录。
        safe_file_name = Path(
            file_name
        ).name

        if safe_file_name in used_names:
            raise ValueError(
                "发现重复的凭证文件名："
                f"{safe_file_name}"
            )

        used_names.add(safe_file_name)

        extension = Path(
            safe_file_name
        ).suffix.lower()

        if extension not in allowed_extensions:
            raise ValueError(
                "不支持的凭证文件类型："
                f"{extension}"
            )

        file_url = file_record.get(
            "file_url"
        )

        if (
            not isinstance(file_url, str)
            or not file_url.strip()
        ):
            raise ValueError(
                "凭证缺少file_url："
                f"file_index={file_index}"
            )

        local_file = (
            files_dir /
            safe_file_name
        )

        download_request = urllib_request.Request(
            file_url,
            headers={
                "User-Agent":
                    "Case4-RPA-Service/1.0"
            }
        )

        try:
            with urllib_request.urlopen(
                download_request,
                timeout=60
            ) as remote_file:

                with local_file.open("wb") as output_file:
                    shutil.copyfileobj(
                        remote_file,
                        output_file
                    )

        except (
            urllib_error.HTTPError,
            urllib_error.URLError,
            TimeoutError
        ) as error:
            local_file.unlink(
                missing_ok=True
            )

            raise RuntimeError(
                "凭证下载失败："
                f"file_index={file_index}，"
                f"原因={error}"
            ) from error

        if (
            not local_file.is_file()
            or local_file.stat().st_size == 0
        ):
            local_file.unlink(
                missing_ok=True
            )

            raise RuntimeError(
                "下载得到的凭证为空："
                f"file_index={file_index}"
            )

        file_record["local_path"] = str(
            local_file.resolve()
        )

        print(
            "凭证下载完成：",
            file_index,
            "→",
            local_file
        )


@app.get("/health")
def health():
    """
    健康检查接口。
    """

    return jsonify(
        {
            "success": True,
            "service": "case4-rpa-service",
            "status": "running"
        }
    )


@app.post("/rpa/tasks")
def create_rpa_task():
    """
    接收RPA任务，并按task_type调用对应Runner。
    """

    data = request.get_json(
        silent=True
    )

    if not isinstance(data, dict):
        return jsonify(
            {
                "success": False,
                "status": "rejected",
                "error": {
                    "type": "invalid_json",
                    "message":
                        "请求正文必须是JSON对象"
                }
            }
        ), 400

    validation_errors = validate_request(
        data
    )

    if validation_errors:
        return jsonify(
            {
                "success": False,
                "status": "rejected",
                "error": {
                    "type":
                        "request_validation_error",
                    "message":
                        "RPA请求校验未通过",
                    "details":
                        validation_errors
                }
            }
        ), 400

    lock_acquired = rpa_lock.acquire(
        blocking=False
    )

    if not lock_acquired:
        return jsonify(
            {
                "success": False,
                "status": "busy",
                "error": {
                    "type": "rpa_busy",
                    "message":
                        "当前已有RPA任务正在运行"
                }
            }
        ), 409

    rpa_run_id = create_rpa_run_id()

    project_dir = Path(
        __file__
    ).resolve().parent

    run_dir = (
        project_dir /
        "runs" /
        rpa_run_id
    )

    try:
        run_dir.mkdir(
            parents=True,
            exist_ok=False
        )

        rpa_request = deepcopy(data)

        rpa_request[
            "execution"
        ][
            "rpa_run_id"
        ] = rpa_run_id

        print("")
        print("==============================")
        print(
            "收到RPA任务：",
            rpa_run_id
        )
        print(
            "申请编号：",
            rpa_request["application_id"]
        )
        print(
            "任务类型：",
            rpa_request["task_type"]
        )
        print("==============================")

        task_type = rpa_request["task_type"]

        if task_type == "travel_reimbursement_entry":
            download_rpa_files(
                rpa_request,
                run_dir
            )

        request_snapshot_path = (
            run_dir /
            "request.json"
        )

        write_json_file(
            request_snapshot_path,
            rpa_request
        )

        if task_type == "travel_reimbursement_entry":
            rpa_result = run_reimbursement_rpa(
                rpa_request,
                pause_before_close=False
            )

        elif task_type == "travel_application_entry":
            rpa_result = run_travel_application_rpa(
                rpa_request,
                pause_before_close=False,
                evidence_dir=(
                    run_dir / "evidence"
                )
            )

        else:
            raise ValueError(
                "未找到task_type对应的Runner："
                f"{task_type}"
            )

        if not isinstance(rpa_result, dict):
            raise RuntimeError(
                "RPA没有返回有效结果"
            )

        rpa_result["rpa_run_id"] = (
            rpa_run_id
        )

        result_path = (
            run_dir /
            "result.json"
        )

        write_json_file(
            result_path,
            rpa_result
        )

        return jsonify(
            {
                "success": True,
                "status": "completed",
                "rpa_run_id": rpa_run_id,
                "result": rpa_result
            }
        ), 200

    except Exception as error:
        failure_result = {
            "success": False,
            "status": "failed",
            "rpa_run_id": rpa_run_id,
            "task_type": (
                data.get("task_type") or ""
            ),
            "application_id": (
                data.get("application_id") or ""
            ),
            "feishu_record_id": (
                data.get("feishu_record_id") or ""
            ),
            "error": {
                "type": type(error).__name__,
                "message": str(error)
            }
        }

        if run_dir.exists():
            write_json_file(
                run_dir / "result.json",
                failure_result
            )

        # HTTP请求本身已经完成，
        # RPA执行失败由success=false表示。
        return jsonify(
            failure_result
        ), 200

    finally:
        rpa_lock.release()


if __name__ == "__main__":
    print(
        "Case4 RPA本地HTTP服务启动中……"
    )

    app.run(
        host="127.0.0.1",
        port=5000,
        debug=False,
        threaded=True
    )

