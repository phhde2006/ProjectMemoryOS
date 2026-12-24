# Project Memory OS — AI Agent 应用说明（AI_AGENT_PLAYBOOK）

> **读者**：接入 `project-memory-os` MCP Server（或本机受控 REST API）的所有 AI Agent（Antigravity、Codex、Claude、Gemini、OpenCode 等）。  
> **定位**：用户本人的 Local-First 跨项目资产库、个人长期记忆、结构化知识图谱、项目档案与人际关系中枢。  
> **唯一权威源**：本地 SQLite 数据库 + SHA-256 CAS 存储。Obsidian Vault 与 Notion 仅作镜像，不可替代备份。

---

## 1. 第一要义与资产库真实结构

**核心原则：「先 AI 效率，再人类直觉；先核心精选，再大宗索引；先精简摸底，再按 ID 深读。」**

资产库分为两大**作用域（`scope`）**，防止海量低级模板淹没高价值自建成果：
- **`curated`（核心精选，默认检索范围）**：用户自建 Skills、脚本、科研论文图例、SVG 矢量图、3D 模型与渲染、海报立绘与核心文档（约 500+ 条，占全库 ~16%）。
- **`ppt_library`（PPT 模板索引库）**：外部大宗归档（如「百度网盘PPT素材」等 2,800+ 条模板/预览图/配套表），**仅在用户找 PPT 模板或 AI 需要固定复用大宗项目资产时按 `scope="ppt_library"` 显式调用**。
- **`all`（全库）**：合并检索全部作用域；当你传入 `exact_id`、`content_hash`、`exact_name`、`project_id` 或 `project_name` 时系统会自动穿透到 `all`。

统一 **9 大中文业务分类（`facet`）**：
| `facet` 值 | 中文名称 | 包含内容 |
| :--- | :--- | :--- |
| `skill_code` | AI 技能与脚本 | 自建 `SKILL.md`、Agent 工作流、Python/JS 脚本、可复用组件与源码包 |
| `paper_chart` | 科研与论文图例 | `论文图例库`、`按数据选图` 相关科研配图参考（独立分类） |
| `svg` | 矢量图 SVG | 全部 `.svg` 矢量图（后端已自动找回历史错标为 `image` 的 SVG） |
| `model_3d` | 三维模型与渲染 | `.blend` / `.glb` / `.stl` 模型与渲染成图 |
| `image` | 图像海报与立绘 | 非论文图例类的海报、插画、角色立绘、三视图等位图 |
| `design_pack` | 字体与设计配套 | `.ttf` / `.otf` 字体、`.zip` 素材包、`.html` 交互原型 |
| `slides` | 演示文稿 PPT | `.pptx` / `.ppt` / `.potx` 演示文稿 |
| `data_doc` | 数据表与参考文档 | `.csv` / `.xlsx` / `.docx` / `.pdf` / `.md` 等文档数据 |
| `video` | 视觉短片 | `.mp4` / `.webm` 等成品视频 |

---

## 2. 开局先读的资源与服务端内置技能（无需客户端单独装 Skill）

PMOS MCP 服务端已原生内置专属操作技能与只读资源，**任意接入本 MCP 的 Agent 无需再在客户端重复安装 PMOS Skill**，按需直接读取：
1. `pmos://guide` — 本总操作说明（Markdown）。
2. `pmos://skills` — PMOS 服务端内置技能目录（JSON），以及按名直读：
   - `pmos://skills/tagging-and-writing` — **写入格式与多维结构化标签规范**（含 Bug/排障标准 4 维标签模板）。
   - `pmos://skills/asset-retrieval` — 资产三步漏斗与 1~5 星主观权重规则。
   - `pmos://skills/inbox-curator` — `00-Inbox/` 收件箱剪藏整理与入库流程。
   - `pmos://skills/memory-steward` — 长期记忆治理、周报复盘与巡检流程。
3. `pmos://taxonomy` — 实时资产总数、各 `scope` 与 9 大 `facet` 计数、高频子标签与**全库已有标签分类词典（`tag_catalog`）**（JSON）。
4. `pmos://profile/brief` — 已通过敏感过滤的 `user_stated` / `source_backed` 用户底色与偏好摘要（JSON）。
5. `pmos://projects/active` — 全部 `active` 活跃项目清单及资产计数、是否大宗模板库（JSON）。

> 同时服务端注册了 3 个原生 MCP Prompts：`pmos_log_bug_fix`、`pmos_curate_inbox`、`pmos_memory_review`，支持在 Claude Code / Codex 等客户端直接触发。

---

## 3. 黄金调用漏斗（省 80%+ Token）

1. **禁止一上来宽泛 `search_assets(..., view="full", limit=20)`**：单条完整记录约 1,550 字符，20 条会瞬间吞掉 12,000+ Tokens。
2. **三步漏斗**：
   - **Step 1（摸底计数）**：`search_assets(query=..., scope="curated", view="counts")` —— 仅 ~600 字符，拿到精确 `total_count`、`facet_counts` 与 `top_tags`（高频二级细分标签）。
   - **Step 2（扫精简索引）**：`search_assets(query=..., facet=..., tags=[...], view="index", limit=15, offset=0)` —— 默认已启用 `view="index"`，每条仅 ~220 字符，含 `asset_id`、`asset_name`、`facet`、`validation_status`、`reusability_score`、`tags`、`description_brief`，以及（若用户已表态）`user_rating`、`user_rating_label`、`user_attitude_note` 与低分 `attitude_warning`。
   - **Step 3（按 ID 深读）**：仅对选中的 1~3 条调用 `get_asset(asset_id)` 或 `get_asset_usage_guide(asset_id)` 获取完整路径、历史版本、`user_attitude` 完整态度与依赖说明。
3. **尊重用户 1~5 星主观权重与态度评语**：
   - 评分刻度：`5★ 主力首选`（强烈加权，优先推荐） / `4★ 推荐复用`（加权） / `3★ 普通可用`（中性） / `2★ 慎用参考`（降权，复用前须先说明局限） / `1★ 避雷弃用`（强降权并带 `attitude_warning`，**严禁直接复用或作为默认推荐**，仍保留检索可见性以便查证）。
   - 仅当用户**明确口头表态**（如“把这个文件打 5 星主力”“这个模板太土标 1 星避雷”）时，才允许通过 `update_asset_metadata(..., user_rating=..., user_attitude_note=...)` 代记并留审计日志；**严禁 AI 擅自替用户打分**。
   - 需要筛出用户自己看好的资产时，可传 `min_user_rating=4, only_rated=True, sort_by="rating"`；用户的态度评语也会参与全文/关键词搜索。
4. **看到提示再切 `ppt_library`**：当 `scope="curated"` 命中为 0 时，检查返回的 `hint` 字段——如果大宗 PPT 库有命中，`hint` 会直接告诉你数量，此时再带 `scope="ppt_library"` 重试即可。
5. **用户贴来引用串时**：如果用户在对话中粘贴 `[PMOS资产: <asset_id> | ...]`，直接取 `<asset_id>` 调用 `get_asset(asset_id)` 或 `get_asset_usage_guide(asset_id)`，无需再搜索。

---

## 4. 按用户意图的工具路由表

| 用户意图 | 推荐调用路径 | 关键参数与注意 |
| :--- | :--- | :--- |
| 开工前查用户偏好、背景、原则 | `pmos://profile/brief` 或 `memory_search(category="preferences"\|"identity"\|"goals"\|"experiences"\|"decisions")` | 优先采信 `user_stated`（A 级）；过滤 `expired`/`revoked` |
| 找自建 Skill 或复用脚本 | `search_assets(facet="skill_code", view="index")` 或 `find_reusable_components(verified_only=True)` | 对命中 `asset_id` 调 `get_asset_usage_guide` 看触发词与说明 |
| 找科研/论文图例参考 | `search_assets(facet="paper_chart", tags=[...], view="index")` | 可结合 `any_tags`（如 `多指标比较`/`散点与回归`）二次细分 |
| 找 SVG / 3D / 海报立绘 | `search_assets(facet="svg"\|"model_3d"\|"image", query=...)` | 区分 `.blend`（可编辑工程）与 `.stl`/`.glb`（交换/打印） |
| 找 PPT 模板或固定项目素材 | `search_assets(query=..., scope="ppt_library", facet="slides", tags=[...])` | 结合风格标签（`国潮`/`莫兰迪`/`毕业答辩`/`医疗`/`会议`）缩小范围 |
| 查技术方案、排错经验 | `knowledge_search` → `knowledge_read` | **必须核对 `applicable_conditions` 与 `limitations`** |
| 查联系人喜好、雷区与互动 | `people_search` → `people_read` | 记录新见面用 `people_create` / `people_add_interaction` |
| 查历史项目列表与细节 | `project_search` → `project_read` | **优先使用 `project_*` / `knowledge_*`**，避免旧别名 `search_projects` / `get_project_context` / `search_knowledge` |
| 追踪异步扫描或 Notion 同步 | `scan_source` / `sync_notion` → `get_job_status(job_id)` | 耗时任务均异步返回 `job_id`，不可假定立即完成 |

---

## 5. 不可逾越的安全与真实性红线

1. **只读保护原文件**：绝不尝试或假定 PMOS 会修改、移动、删除用户原始磁盘文件。
2. **禁止伪造用户授权与可信度**：
   - 调用 `memory_create` 时，AI 自行推断的内容**一律**使用 `verification_status="ai_inferred"`、`user_authorized=False`（C/D 级）。
   - **未经用户在当前对话中明确当面确认，严禁传入 `user_stated` 或 `user_authorized=True`**。
   - 若修改/归档核心记忆触发审批拦截（进入 `pending_approvals`），请明确告知用户去桌面端审批，切勿反复重试。
3. **知识必溯源、资产不自封、尽量填写来源文件地址**：
   - `register_asset`、`knowledge_create`、`memory_create` 在入库或沉淀时，**凡有对应的本地文件、文档或原始来源，务必填写来源文件地址（`source_location` / `source_citations` / `source_id`）**，方便后续人机溯源与原件核对。
   - `knowledge_create` 必须附 `source_citations`（或 `source_asset_ids`），将客观事实与 AI 推断分开，默认 `unverified`。
   - `knowledge_link` 仅限 7 类标准关系（`RELATED_TO`/`DEPENDS_ON`/`PART_OF`/`CONTRADICTS`/`SUPPORTS`/`DERIVED_FROM`/`APPLIED_IN`），**`evidence` 必填且须有实质依据**。
   - `register_asset` 默认仅可标记为 `candidate`/`unverified`，严禁在无实测证据时伪造 `record_validation(..., result="passed")`。
4. **敏感信息零入库**：严禁写入明文 API Key、Token、私钥或密码；触发 `SecurityPolicyError` 时立即停止并说明原因。
5. **诚实汇报空结果**：检索不到就明确说“库中未检索到”，严禁编造 `asset_id`、路径、记忆或数字。

---

## 6. 多维结构化标签写入规范与收尾习惯

写入资产（`register_asset` / `update_asset_metadata`）、知识（`knowledge_create`）或记忆（`memory_create`）时，**必须主动编写结构化多维标签**（支持 `分类:标签` 中英文前缀，兼容自由标签；写入前可先看 `pmos://taxonomy` 的 `tag_catalog` 复用已有命名）：
- **6 大标准标签分类**：`项目:`（`project`）、`类型:`（`type`）、`问题:`/`bug:`（`issue`）、`解法:`/`修复:`（`solution`）、`主题:`/`技术:`（`topic`）、无前缀自由标签（`general`）。
- **项目 Bug 排障标准 4 维标签**：`["项目:<项目名>", "类型:bug", "问题:<Bug名>", "解法:<解决方法名>"]`（可补 1~2 个 `主题:<技术栈>`）。
- **防误删铁律**：为已有资产补打标签时务必使用 `add_tags` / `remove_tags`，**切勿用 `replace_tags` 覆盖清空用户手动贴好的标签**。

每次完成关键任务后，简短询问用户是否沉淀以下内容，获同意后再写入：
- 确认的新偏好或架构决策 → `memory_create`（先标 `ai_inferred`，用户确认后方可升为 `user_stated`；附标签与 `source_id`）
- 可复用经验与 Bug 排障总结 → `knowledge_create`（必填 `source_citations` 与多维 `tags`）+ `knowledge_link`
- 项目阶段进展更新 → `project_update`
- 新产出脚本/组件/素材 → `register_asset`（必填来源文件地址与多维 `tags`）+ 实测证据 `record_validation`
