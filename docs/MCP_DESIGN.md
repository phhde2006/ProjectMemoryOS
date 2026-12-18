# Project Memory OS 2.0 MCP Server 接口与权限设计（MCP_DESIGN.md）

> 协议实现：官方 `mcp` Python SDK (`FastMCP`)，支持 `stdio` / `streamable-http` / `sse`。  
> 共享目标：让 OpenAI GPT / Codex、Google Gemini、Claude、Antigravity 及其他 MCP Agent 在显式权限控制下安全访问同一套个人记忆、知识库与项目上下文。

---

## 1. 权限分级模型（4 级权限 + 高敏授权保护）

延续并扩展 v1.0.0 的 4 级权限矩阵，严禁暴露物理删除或任意代码执行工具：

1. **`read`**：只读检索与上下文读取（记忆、知识、项目、资产、任务状态）。
2. **`candidate_submission`**：创建候选资产/知识/验证证据、创建个人记忆（Agent 创建默认 `ai_inferred` 或 `source_backed`，绝不自动伪造 `user_stated`）、建立有依据的知识关联、生成每日/每周总结。
3. **`metadata_update`**：更新资产元数据、更新已有记忆与项目状态（自动生成可回滚版本快照）、归档非核心记忆。
4. **`admin`**：触发后台目录扫描、Notion 同步、归档/修改用户确认核心记忆（仍须显式携带 `user_authorized=True`）。

---

## 2. 工具总览（33 个工具 = 19 个 v1.0 兼容工具 + 14 个 v2.0 个人记忆与认知工具）

### 2.1 v2.0 新增 14 个标准工具

| 工具名 | 最低权限 | 核心参数 | 撤销 / 安全护栏 |
| :--- | :--- | :--- | :--- |
| `memory_search` | `read` | `query`, `category`, `verification_status`, `expiration_status`, `min_confidence`, `limit` | 只读；自动过滤已撤销记忆（可按需包含） |
| `memory_read` | `read` | `memory_id`, `include_revisions=True` | 返回完整内容、来源追溯、关联记忆与修订历史 |
| `memory_create` | `candidate_submission` | `content`, `category`, `source_id`, `confidence`, `verification_status`, `related_memory_ids` | 敏感内容拦截；**强制禁止 Agent 直接将 `ai_inferred` 伪装为 `user_stated`**（无用户授权最高为 `source_backed` 或 `ai_inferred`）；记录 Revision #1 |
| `memory_update` | `metadata_update` | `memory_id`, `content`, `category`, `confidence`, `expiration_status`, `related_memory_ids`, `reason`, `user_authorized=False` | 修改 `user_stated` 核心记忆需 `user_authorized=True`，否则进入 `pending_approvals` 审批队列并明确提示；写前自动存 Revision；返回受影响旧知识检查列表 |
| `memory_archive` | `metadata_update` | `memory_id`, `mode='archived'`, `reason`, `user_authorized=False` | 软归档/标过期/撤销（可恢复），禁止物理删除；归档 `user_stated` 核心记忆需 `user_authorized=True` |
| `knowledge_search` | `read` | `query`, `source_project_id`, `knowledge_type`, `validation_status`, `limit` | FTS5 + 中文词元检索 |
| `knowledge_read` | `read` | `knowledge_id`, `include_relations=True`, `include_revisions=True` | 返回结构化知识、来源引用、全部图谱边、冲突项与历史修订 |
| `knowledge_create` | `candidate_submission` | `title`, `content`, `knowledge_type`, `source_project_id`, `source_asset_ids`, `source_citations`, `core_concepts`, `applicable_conditions`, `limitations`, `confidence` | 敏感拦截；必须保留来源引用（或显式标注来源）；AI/Agent 创建绝不自动标 `verified`；同步生成 Obsidian Vault Markdown |
| `knowledge_link` | `candidate_submission` | `source_knowledge_id`, `target_knowledge_id`, `relation_type`, `evidence`, `confidence` | 仅允许 7 类标准关系；**强制要求 `evidence` 非空**，拒绝无依据连边；同步刷新图谱与 Vault 双向链接 |
| `project_search` | `read` | `query`, `status`, `limit` | 复用项目 FTS5 与状态筛选 |
| `project_read` | `read` | `project_id`, `max_assets=30` | 返回项目详情（含目标/计划/进展/复盘）、资产、知识与近期会话 |
| `project_update` | `metadata_update` | `project_id`, `status`, `description`, `goals`, `plan_summary`, `progress_summary`, `technical_notes`, `retrospective`, `tech_stack` | 参数校验 + 审计日志 + 同步 `03-Projects/` Markdown |
| `daily_summary` | `candidate_submission` | `target_date=None`, `save_to_vault=True` | 汇总当日新增材料、记忆、知识、项目进展与待处理冲突，落库 `review_reports` 并写入 Vault |
| `weekly_review` | `candidate_submission` | `end_date=None`, `days=7`, `save_to_vault=True` | 汇总近 7 天学习成长、项目里程碑、记忆进化、矛盾收敛与下周建议，落库并写入 Vault |

### 2.2 v1.0 保留兼容工具（19 个，签名与行为零破坏）

- 检索只读（7）：`search_assets`, `get_asset`, `search_projects`, `get_project_context`, `get_related_assets`, `search_knowledge`, `list_recent_assets`
- 提交维护（4）：`register_asset`, `record_validation`, `register_knowledge`, `update_asset_metadata`
- 自动化（4）：`scan_source`, `get_job_status`, `sync_notion`, `list_registered_sources`
- 复用上下文（4）：`find_reusable_components`, `get_asset_usage_guide`, `get_knowledge_context`, `create_project_context`

---

## 3. 安全、参数校验与可追溯规范

1. **参数校验**：所有字符串长度、置信度 `[0.0, 1.0]`、分页 `limit [1, 200]`、枚举值（5 类记忆、7 类关系、4 级可信度）均做强校验。
2. **操作日志**：每一次写操作、越权拒绝、敏感拦截、高敏审批挂起均记录至 `audit_logs`（`actor="mcp:<client_name>"`）和脱敏 JSONL 运行日志。
3. **撤销与恢复**：`memory_create`/`memory_update`/`memory_archive` 与 `knowledge_create` 均自动保存修订快照，用户可在桌面端「个人记忆中心」/「知识库」或通过 REST `rollback` 接口一键撤销恢复。
4. **跨 AI 客户端接入**：同步更新 `config/mcp_examples/` 中 Codex、Gemini、OpenCode、Antigravity 配置模板，并说明如何在 ChatGPT / Gemini Agent 环境中通过本机受控 HTTP/MCP 接入同一记忆底座。
