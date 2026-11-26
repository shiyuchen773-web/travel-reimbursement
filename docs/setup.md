# 配置与联调

| 配置 | 需要补齐的内容 |
| --- | --- |
| 模型 | 导出声明 SiliconFlow 插件。主流程使用 DeepSeek 模型，材料识别子流程使用 Kimi 多模态模型。按自己的可用模型配置凭证，并检查结构化输出和附件输入。 |
| 制度知识库 | 可从 [模拟制度](../examples/travel-policy.txt) 建立测试知识库。绑定主流程的交通、住宿与补助、申请审批、职位职级、付款与报销凭证五个检索节点。样本文档覆盖范围有限，如需复现原制度匹配结果，需要补齐对应制度条款。 |
| 材料校验工具 | 核对主流程两个工具节点均指向本空间发布的 `validate_travel_reimbursement`，检查 `reimbursement_data` 与 `evidence_files` 映射。 |
| 飞书 | 在测试应用中配置 App ID、App Secret、表格 App Token 和 Table ID。按节点标题恢复令牌获取、查询、创建记录、更新记录、上传与下载附件的地址与鉴权。两个附件上传节点的 `parent_node` 要填写自己的表格 App Token。业务字段名需要与请求中使用的列名对应。 |
| 人工审批 | 配置三个人工节点的收件人和投递方式。公开包已清空原收件人并关闭邮件投递。 |
| 原 rules Workflow | 导出中保留了旧 Dify HTTP 调用节点。检查该节点在目标分支是否启用，按需绑定对应外部 Workflow。主流程中也保留了五个制度检索节点，可直接查阅其编排。 |
| RPA | 将两处 RPA HTTP 调用指向测试环境可访问的 `POST /rpa/tasks`，并单独配置两个模拟网页。 |

## RPA 参考源码

`rpa/` 包含双任务服务和两套 Runner。模拟差旅页与模拟报销页分别使用本机端口 3001 和 3000。需要具有对应表单与 DOM 元素的模拟网页，以及用于报销的合成凭证。Runner 使用本机 Microsoft Edge。服务监听本机端口 5000，只应在能控制调用方的测试环境中使用。

```bash
cd rpa
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python rpa_service.py
```

调用 `GET /health` 可检查服务进程。执行浏览器任务前，按模拟网页的测试账户设置环境变量 `CASE4_DEMO_USERNAME` 和 `CASE4_DEMO_PASSWORD`，调用报销 Runner 前创建本地 `test_files/`。事前任务为 `travel_application_entry`，事后任务为 `travel_reimbursement_entry`。运行生成的请求、结果、凭证和截图留在测试机。
