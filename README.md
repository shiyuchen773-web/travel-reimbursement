# Case4 · 项目差旅与报账助手

面向剧组等项目制团队的差旅报销概念验证（PoC）。员工用对话提交出差需求或报销材料，系统检索制度、追问缺项、交由人工审批，再通过 Playwright 将已批准的信息录入模拟业务系统，并回写飞书。

**原项目验收版本为 V1.0（Frozen）**。验收报告记录了事前差旅和事后报销两条独立的端到端成功路径。本仓库用后续 **2.0 脱敏导出**展示实现，配套 RPA 源码供查阅和本地联调。验收报告标记的正式 Dify 基线为 `9.0-最终1.0`，其原始导出、模拟网页和原始运行截图需要从验收归档补齐。公开包完成了静态检查，导入和端到端运行待在配置齐备的环境中验证。

## 两条业务流程

| 场景 | 处理流程 | 成功结果 |
| --- | --- | --- |
| 事前差旅 | Chatflow 多轮补齐目的地、日期、事由和角色 → 检索制度并生成方案 → 员工确认 → 人工审批 → RPA 录入 | 模拟系统返回申请单号及 `submitted`，飞书完成回写 |
| 事后报销 | 按申请编号查飞书原记录 → 子工作流识别与校验凭证 → 暂存、补件并全量复检 → 人工审核 → RPA 按索引上传 | 模拟系统返回报销单号及 `submitted`，飞书完成回写 |

```mermaid
flowchart TD
    U["员工提交需求或凭证"] --> D["Dify Chatflow"]
    K["差旅制度知识库"] --> D
    D <-->|报销材料校验| W["Dify 子工作流"]
    D <-->|申请、附件与状态| F["飞书多维表格"]
    D --> H["人工审批"]
    H -->|批准且满足执行条件| R["RPA Service 与 Playwright"]
    R --> M["模拟差旅或报销系统"]
    R -->|提交状态与目标单号| D
```

## 关键设计

- **制度检索放在主 Chatflow。** 早期同步调用独立规则 Workflow 出现 504。项目把五个制度检索节点、结果合并、LLM 分析与 Code 校验移入主流程。
- **补件后全量复检。** 按申请编号读取飞书历史附件，与当轮材料合并后重新核验。附件的 `file_index` 从识别结果传到 RPA，再映射到网页上传框。
- **人工审核与业务成功分开校验。** 报销任务需同时满足 `material_status=complete`、`next_state=ready_for_rpa` 和 `reimbursement_status=approved_for_rpa`。成功回写还需核对目标单号与 `submission_status=submitted`，草稿状态应阻断成功回写。

个人负责业务拆解、流程与数据设计、Dify 编排、RPA 联调、异常排查和验收。

## 仓库内容

| 文件 | 用途 |
| --- | --- |
| [Dify 应用包](workflows/case4-travel-reimbursement-public.ifpkg) | 主 Chatflow 与报销材料校验子工作流，保留导出包结构 |
| [Chatflow YAML](workflows/case4-chatflow.yml) · [材料校验 YAML](workflows/validate-travel-reimbursement.yml) | 在 GitHub 查看节点和字段，也可用于分别尝试导入 |
| [RPA 服务](rpa/rpa_service.py) · [事前 Runner](rpa/travel_application_runner.py) · [事后 Runner](rpa/rpa_runner_http.py) | 本地 HTTP 服务按任务类型调用对应的浏览器自动化脚本 |
| [模拟制度](examples/travel-policy.txt) · [测试样例](examples/test-cases.md) | 制度样本文本与预期行为 |
| [配置与联调](docs/setup.md) · [V1.0 验收摘要](docs/acceptance.md) | 如何恢复外部依赖及原项目验收依据 |

## 查看和配置

1. 使用支持 `.ifpkg` 的 Dify 环境尝试导入应用包。需要单独处理 YAML 时，先导入材料校验 Workflow，发布为 `validate_travel_reimbursement` 工具，再导入主 Chatflow，重绑首轮材料检查和补件复检两个工具节点。
2. 按[配置与联调](docs/setup.md)补齐模型、制度知识库、飞书、人工审批及 RPA。公开文件里的接口占位地址不能执行任务。
3. 用[测试样例](examples/test-cases.md)先验证追问、审批和阻断条件，再核对目标提交与飞书回写。

V1.0 验收使用了两个不同的申请编号。同一申请贯穿事前和事后、并发、幂等与未知提交结果恢复仍待验证。
