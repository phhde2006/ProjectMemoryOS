# Project Memory OS 2.0 知识模型、Vault 规范与个人记忆 Schema（KNOWLEDGE_SCHEMA.md）

---

## 1. Obsidian Vault 标准 9 目录映射

默认 Vault 路径为 `<data_dir>/vault/`（可通过环境变量 `PMOS_VAULT_DIR` 或 `config/settings.yaml` 中 `obsidian.vault_dir` 映射至任意用户指定目录），**不破坏现有 `data/assets/`、`data/database/` 或任何原始项目目录**。

| 目录 | 职责 | 对应 SQLite 权威表 |
| :--- | :--- | :--- |
| `00-Inbox/` | 新进入但尚未完成整理的材料（网页剪藏、文档拷贝、临时笔记） | `source_materials` (`status='inbox'`) |
| `01-Sources/` | 原始资料索引页，保留来源类型、采集时间、SHA-256、原始文件只读位置 | `source_materials` |
| `02-Knowledge/` | LLM Wiki 提炼后的结构化知识笔记（概念、事实、方法、场景、局限、矛盾、未决问题） | `knowledge` + `knowledge_relations` |
| `03-Projects/` | 每个项目的目标、计划、进展、技术方案、关键资产与复盘文档 | `projects` |
| `04-People/` | 与学习、科研和项目相关的人物与组织档案 | `people_entities` |
| `05-Goals/` | 长期目标、短期目标、优先级与进度追踪 | `personal_memories` (`category='goals'`) |
| `06-Experiences/` | 成功经验、失败教训、实践反馈、重要决策与每日/每周复盘 | `personal_memories` (`experiences`/`decisions`) + `review_reports` |
| `07-Relations/` | 主题索引、知识总地图（`Knowledge-Map.md`）、跨领域关系与冲突看板 | `knowledge_relations` + `knowledge_conflicts` |
| `99-System/` | 笔记模板（Knowledge/Memory/Project/Daily/Weekly）、系统规则与个人认知画像总览（`Identity-and-Preferences.md`） | `personal_memories` (`identity`/`preferences`) + 系统配置 |
| `Homepage.md` | 个人知识与目标主页（直接兼容 Obsidian Homepage 插件） | 聚合只读视图 |

---

## 2. Markdown YAML Frontmatter 标准 Schema

所有由系统生成并受控双向同步的 Markdown 文件均携带标准 YAML Frontmatter：

### 2.1 知识笔记（`02-Knowledge/<slug>.md`）

```yaml
---
pmos_entity: knowledge
pmos_id: "<uuid>"
title: "知识标题"
knowledge_type: "concept | fact | method | experience | architecture | troubleshooting | summary"
validation_status: "unverified | partially_verified | verified | deprecated"
extraction_mode: "manual | ai_openai | ai_gemini | deterministic_offline | mcp_agent"
is_ai_inferred: false
confidence: 0.75
source_material_id: "<uuid-or-empty>"
source_project_id: "<uuid-or-empty>"
source_citations:
  - "[[01-Sources/source-slug]] — 原文摘录或页码位置"
tags:
  - "knowledge"
  - "topic-tag"
created_at: "2026-12-16T10:00:00+00:00"
updated_at: "2026-12-16T10:00:00+00:00"
revision: 1
pmos_checksum: "<sha256-of-normalized-body>"
---
```

正文标准结构：
1. `## 核心内容与摘要`
2. `## 核心概念` / `## 重要事实` / `## 关键方法`
3. `## 前置知识与适用场景`
4. `## 已知局限与潜在矛盾`
5. `## 尚未解决的问题`
6. `## 关联知识（有依据关系）`（使用标准 Obsidian `[[双向链接]]` 并注明关系类型与依据）
7. `## 来源引用`（强制保留原始证据引用，绝不将 AI 推测伪装成原始事实）

### 2.2 个人记忆笔记（`05-Goals/`、`06-Experiences/`、`99-System/`）

```yaml
---
pmos_entity: memory
pmos_id: "<memory_id>"
category: "identity | goals | preferences | experiences | decisions"
verification_status: "user_stated | source_backed | ai_inferred | unconfirmed"
verification_grade: "A | B | C | D"
expiration_status: "active | expiring_soon | expired | archived | merged | revoked"
confidence: 0.9
source_id: "<source_material_id-or-session-id>"
related_memory_ids:
  - "<uuid>"
created_at: "2026-12-16T10:00:00+00:00"
updated_at: "2026-12-16T10:00:00+00:00"
revision: 1
---
```

---

## 3. 7 类强类型有依据的知识关系 Schema

| 关系类型 | 语义说明 | 必须具备的依据要求 |
| :--- | :--- | :--- |
| `RELATED_TO` | 主题或语义强相关 | 必须说明共同概念、交叉场景或共享来源 |
| `DEPENDS_ON` | A 依赖前置知识/组件 B | 必须指明所需前置概念、API 或条件 |
| `PART_OF` | A 属于整体架构/体系 B 的一部分 | 必须说明层次归属关系 |
| `CONTRADICTS` | A 与 B 存在观点、结论或版本事实冲突 | 必须说明具体矛盾点并同步生成冲突告警 |
| `SUPPORTS` | A 为 B 提供实证、数据或成功经验支撑 | 必须指明支撑证据或实验结论 |
| `DERIVED_FROM` | A 派生、演进或提炼自 B | 必须说明派生路径或原始出处 |
| `APPLIED_IN` | 知识 A 已应用于具体项目/实践 B | 必须指明应用上下文或项目名称 |

> **强制约束**：调用 `link_knowledge` 或 LLM Wiki 自动关联时，若 `evidence` 为空或少于最小解释长度，系统拒绝建边，防止为图谱美观而制造虚假关系。

---

## 4. Personal Knowledge Model 可信度与纠错规则

### 4.1 五大子模块

- **`identity`**：长期背景、专业方向、学习基础、核心技能树。
- **`goals`**：长期愿景、短期目标、当前优先级与阶段进度。
- **`preferences`**：工具与编程语言偏好、工作习惯、预算与安全约束。
- **`experiences`**：项目经历、实践反馈、成功经验与踩坑教训。
- **`decisions`**：关键技术/学习/人生决策、决策原因与后续结果追踪。

### 4.2 四级可信度与严禁自动升级规则

| 等级 | 枚举值 | 含义 | 默认置信度上限 | 升级规则 |
| :---: | :--- | :--- | :---: | :--- |
| **A** | `user_stated` | 用户明确表达的事实 | `1.0` | **仅允许用户显式创建或显式确认升级** |
| **B** | `source_backed` | 有原始材料/代码/文档直接支持的事实 | `0.95` | 必须绑定可追溯 `source_id` |
| **C** | `ai_inferred` | AI 基于历史内容推断的结论 | `0.75` | **严禁系统或 Agent 自动升级为 A 级** |
| **D** | `unconfirmed` | 尚未确认的草稿或待核实信息 | `0.50` | 待人工核对或补充证据后升级 |

### 4.3 记忆纠错联动机制

当用户修改、撤销或合并某条记忆时：
1. 在 `memory_revisions` 写入不可变版本快照（保存旧内容、旧状态、修改原因与操作者）。
2. 自动通过关键词与 `related_memory_ids` 扫描关联的 `knowledge` 条目与相关 `personal_memories`。
3. 返回 `impacted_items` 清单，并在需要时于 `knowledge_conflicts` 中记录待复核条目，提醒用户同步核查旧知识是否仍有效。
