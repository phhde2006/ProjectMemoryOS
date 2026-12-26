# Project Memory OS 2.0 用户使用指南（USER_GUIDE.md）

> **3.0 使用提示**　以下保留旧版资料。当前安装、工作台、MCP 与备份入口见[首页使用指南](../README.md)和[3.0.0 更新说明](releases/v3.0.0.md)。

欢迎使用 **Project Memory OS 2.0（Personal Memory & Cognitive OS）**。本系统在完整保留 v1.0 跨项目资产与视觉库管理能力的基础上，全面升级为可长期陪伴学习、科研、开发与复盘的个人认知操作系统。

---

## 1. 核心数据分工（四位一体，绝不冲突）

- **SQLite（权威业务源）**：保存结构化个人记忆、可信度、历史版本快照、知识图谱边、项目与资产元数据。
- **原始文件系统 & CAS（原始证据）**：您的原始 PDF / Office / 代码 / 视觉文件保持只读不动。
- **Obsidian Vault（知识表达层）**：标准 9 目录 Markdown 知识库，支持双链浏览、编辑与图谱可视化。
- **Notion（云端展示与受控双向同步层）**：方便多设备查阅与协作注释，但绝不替代加密备份。

---

## 2. Obsidian Vault 9 目录使用说明

Vault 默认位于 `data/vault/`（可在桌面端 **「Agent 与 MCP」→「Obsidian Vault 与 LLM Wiki」** 一键打开）：

- `00-Inbox/`：把新文章、网页剪藏、PDF、DOCX、PPTX、XLSX、聊天导出直接丢进此目录，点击 **「批量整理 00-Inbox 材料」**（或由低风险自动化规则定时整理）。
- `01-Sources/`：自动生成的原始材料索引页，保存来源路径、采集时间与 SHA-256。
- `02-Knowledge/`：LLM Wiki 提炼后的结构化知识笔记（含核心概念、重要事实、关键方法、前置知识、局限性、潜在矛盾、未决问题与 `[[双向链接]]`）。
- `03-Projects/`：全部项目档案（目标、计划、进展、技术方案与复盘）。
- `04-People/`：与学习、科研和项目相关的人物与组织笔记。
- `05-Goals/`：长期与短期个人目标记忆。
- `06-Experiences/`：成功经验、踩坑教训、关键决策以及自动生成的每日总结/每周复盘。
- `07-Relations/`：`Knowledge-Map.md` 全局关系地图与开放冲突看板。
- `99-System/`：笔记模板、协作规则与身份/偏好认知画像。
- `Homepage.md`：个人知识与目标主页。

> **双向编辑提示**：如果您在 Obsidian 中直接修改了某篇由系统生成的知识或目标笔记，只需在桌面端点击 **「执行 SQLite ↔ Vault 双向同步」** 即可将改动安全回写 SQLite 并自动保留版本快照；若两端同时改动，系统会标记冲突并保护双方内容。

---

## 3. 个人记忆中心（Personal Knowledge Model）

在桌面端进入 **「个人记忆中心」**：

1. **五大认知模块**：`Identity`（身份背景）、`Goals`（长短期目标）、`Preferences`（工具/预算偏好）、`Experiences`（项目实践经验）、`Decisions`（重要决策与结果）。
2. **四级可信度保护**：
   - **A (`user_stated`)**：您明确确认的事实。
   - **B (`source_backed`)**：有原始文档/代码证据支撑的事实。
   - **C (`ai_inferred`)**：AI 推断结论——**系统在代码层禁止 AI 将其自动升格为 A 级**，仅当您点击 **「用户确认为 A 级」** 后才升级。
   - **D (`unconfirmed`)**：待核实信息。
3. **纠错与回滚**：
   - 点击 **「编辑 / 纠错」** 修改事实时，系统自动检索并提示受影响的既有知识条目，方便同步核对。
   - 任何写入都会生成不可变修订版，可随时点击 **「撤销回上一版」** 恢复。
4. **高风险审批门禁**：当外部 Agent 尝试修改或归档您的 A 级核心记忆而未经授权时，请求会自动拦截并进入 **「高风险审批门禁」** 页签，由您决定批准或拒绝。

---

## 4. 知识图谱与矛盾管理

在桌面端进入 **「知识图谱」**：
- 支持按实体类型（项目/个人记忆/原始材料）及 7 类关系（`RELATED_TO`、`DEPENDS_ON`、`PART_OF`、`CONTRADICTS`、`SUPPORTS`、`DERIVED_FROM`、`APPLIED_IN`）动态过滤画布。
- 红色连边高亮提示 `CONTRADICTS` 矛盾关系；右侧明细表展示每一条连边的**具体依据说明**（系统拒绝无依据连边）。

---

## 5. 跨 AI 共享与每日/每周复盘

- 在 GPT / Codex / Gemini / Antigravity 中接入 PMOS MCP Server 后，所有 Agent 均可调用 `memory_search` / `memory_read` / `memory_create` / `knowledge_search` / `knowledge_link` / `project_read` / `daily_summary` / `weekly_review` 等 34 个工具共享同一套长期记忆。
- 在桌面端 **「Agent 与 MCP」→「每日总结与每周复盘」** 可随时一键生成今日总结或本周复盘，并自动落盘至 Obsidian `06-Experiences/`。
