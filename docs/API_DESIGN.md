# Project Memory OS 2.0 统一 Memory & Cognitive REST API 设计（API_DESIGN.md）

> 接口基址：`http://127.0.0.1:8765/api/v1`（仅绑定本机回环，严禁暴露公网）  
> 鉴权机制：除 `GET /api/v1/health` 外，全部端点强制校验 `Authorization: Bearer <token>` 或 `X-API-Key: <token>`（凭据存于 Windows DPAPI `local_api`）。

---

## 1. 向后兼容性声明

所有 v1.0.0 `/api/v1` 路由（`/health`、`/projects`、`/assets`、`/search`、`/sources/scan`、`/jobs`、`/sync/notion`、`/sync/status`、`/system/status`、`/system/usage`、`/system/diagnostics`）保持请求/响应格式 **100% 向后兼容**。

---

## 2. 2.0 新增统一 API 端点总览

### 2.1 Personal Memory API（个人长期记忆）

| 方法与路径 | 说明 | 安全与回滚保护 |
| :--- | :--- | :--- |
| `GET /api/v1/memories` | 多维检索与列出个人记忆（支持 `query`、`category`、`verification_status`、`expiration_status`、`min_confidence`、`include_inactive`、`limit`） | 只读脱敏 |
| `POST /api/v1/memories` | 创建个人记忆（校验 5 大分类、四级可信度与敏感筛查；非用户显式确认时 `ai_inferred` 不可升级为 `user_stated`） | 自动记录 Revision #1 与审计日志 |
| `GET /api/v1/memories/{memory_id}` | 读取完整记忆详情、来源材料追溯、关联记忆与修改历史（revisions） | 只读 |
| `PATCH /api/v1/memories/{memory_id}` | 更新记忆内容/分类/过期状态/可信度；支持 `explicit_user_confirmation` 标记；纠正事实时自动返回受影响的旧知识清单（`impacted_knowledge`） | 生成新 Revision；修改 `user_stated` 高敏记忆需确认标记 |
| `POST /api/v1/memories/{memory_id}/archive` | 归档或标记过期/撤销记忆（支持 `reason` 与 `mode`: `archived`/`expired`/`revoked`） | 可回滚，不物理删除 |
| `POST /api/v1/memories/{memory_id}/rollback` | 将指定记忆回滚至历史 `revision_number` | 写入新回滚 Revision 与审计 |
| `POST /api/v1/memories/merge` | 合并两条或多条重复记忆（保留全部来源追溯与关联 ID，被合并项置为 `merged`） | 生成 Revision，支持恢复 |

### 2.2 Knowledge & Graph API（知识库、冲突与图谱）

| 方法与路径 | 说明 |
| :--- | :--- |
| `GET /api/v1/knowledge` | 检索与列出知识笔记（支持 `query`、`source_project_id`、`knowledge_type`、`validation_status`、`limit`） |
| `POST /api/v1/knowledge` | 创建结构化知识笔记（含来源引用、核心概念、适用场景、局限性与同步 Obsidian Vault） |
| `GET /api/v1/knowledge/{knowledge_id}` | 读取知识笔记详情、来源材料、全部关系边、冲突告警与修改历史 |
| `PATCH /api/v1/knowledge/{knowledge_id}` | 更新知识笔记并生成可撤销 Revision，同步更新 FTS5 与 Vault Markdown |
| `POST /api/v1/knowledge/{knowledge_id}/rollback` | 回滚知识笔记到指定历史修订版 |
| `POST /api/v1/knowledge/links` | 建立强类型有依据知识关系（7 类：`RELATED_TO` / `DEPENDS_ON` / `PART_OF` / `CONTRADICTS` / `SUPPORTS` / `DERIVED_FROM` / `APPLIED_IN`，**强制要求非空 `evidence`**） |
| `GET /api/v1/graph` | 获取知识关系图谱快照（节点 + 边 + 统计 + 孤立节点 + 冲突节点，支持 `center_id`、`depth`、`relation_types` 过滤） |
| `GET /api/v1/conflicts` | 列出检测到的知识/记忆冲突列表（按 `status` 过滤） |
| `POST /api/v1/conflicts/{conflict_id}/resolve` | 记录用户对冲突的裁决方案并更新状态 |

### 2.3 LLM Wiki & Ingestion API（多源采集与自动知识整理）

| 方法与路径 | 说明 |
| :--- | :--- |
| `POST /api/v1/wiki/ingest` | 执行完整 9 步 LLM Wiki 整理流水线（支持 `text`、`file_path`、`url`、`chat_export_path`、`project_dir`，支持 `preferred_provider`、`use_ai`、`extract_memories`） |
| `POST /api/v1/wiki/process-inbox` | 扫描并批量整理 Obsidian `00-Inbox/` 中尚未处理的全部材料 |
| `GET /api/v1/sources/materials` | 列出已归档原始输入材料（含 SHA-256、类型、来源 URI 与 `01-Sources/` 路径） |

### 2.4 Projects 2.0, Vault, Reviews, Agents & Approvals

| 方法与路径 | 说明 |
| :--- | :--- |
| `PATCH /api/v1/projects/{project_id}` | 更新项目状态、目标、计划、进展、技术方案与复盘总结，并同步 `03-Projects/` |
| `GET /api/v1/vault/status` | 查看 Obsidian Vault 目录路径、9 目录完整度、笔记统计与待处理 Inbox 数量 |
| `POST /api/v1/vault/sync` | 触发 SQLite ↔ Obsidian Vault 双向同步并刷新 `Homepage.md` 与 `07-Relations/Knowledge-Map.md` |
| `POST /api/v1/reviews/daily` | 生成并持久化指定日期的每日总结（同步写入 Vault） |
| `POST /api/v1/reviews/weekly` | 生成并持久化每周复盘报告（同步写入 Vault） |
| `GET /api/v1/reviews` | 查询历史每日总结与每周复盘列表 |
| `GET /api/v1/agents/sessions` | 查看近期跨 AI Agent 会话、调用统计与 MCP 状态 |
| `GET /api/v1/approvals` | 查看待用户确认的高风险操作审批队列 |
| `POST /api/v1/approvals/{approval_id}/decide` | 批准或拒绝高风险操作（`approve` / `reject`） |
| `POST /api/v1/sync/notion/pull` | 执行 Notion 双向同步：拉取远端变更并检测/列出冲突（绝不静默覆盖本地权威） |

---

## 3. 统一错误响应规范

所有领域异常统一映射为结构化 JSON：`{"error": "<error_code>", "detail": "<中文说明>"}`：

- `401 unauthorized`：缺失或无效本地 API Token。
- `403 security_policy_blocked`：触发敏感内容拦截（私钥/API Key/敏感文件）。
- `403 permission_denied`：缺少必需权限或未通过高风险操作授权门禁。
- `404 not_found`：实体（记忆/知识/项目/冲突/任务）不存在。
- `409 duplicate_entity`：唯一约束冲突。
- `422 validation_error`：参数越界、枚举非法、无依据建边、试图将 AI 推断自动升格为用户事实。
