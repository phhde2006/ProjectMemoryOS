# Project Memory OS · 第一性原则与演进计划（FIRST_PRINCIPLES_AND_PLAN）

> **核心定位**：只服务于一位使用者本人的 Local-First 个人跨项目 AI 资产、长期记忆、知识图谱与人际关系认知操作系统。  
> **最高指导思想**：「**先 AI，再我**」——一切分类、索引、返回结构与界面设计，优先让 AI 以最低 Token、零歧义、最高召回率稳定调用，其次让人一眼看懂、秒级找到。

---

## 1. 我们实际的目的（第一要义）

Project Memory OS 不是网盘，也不是传统意义上的“文件管理器”。它的实际目的是：

1. **成为所有 AI Agent 的外挂长期大脑与复用中枢**  
   无论你在 Antigravity、Codex、Claude Code、Gemini 还是 OpenCode 中开启新对话，AI 都不必从零猜你的偏好、历史项目、自建 Skills、3D/SVG/科研图例资产与踩坑经验，而是通过低成本标准接口一次摸清大盘、精准召回、按需深读。
2. **把“高价值核心自建资产”与“低级大宗模板素材”物理分层**  
   真实资产库存在典型的二八偏斜：单个「百度网盘PPT素材」项目占全库 **84.3%（2,872 / 3,406 条）**，而真正高频复用的自建 Skills、科研论文图例、SVG 矢量图、3D 模型与海报立绘仅占 **15.7%（534 条）**。  
   - **低级大宗素材（`ppt_library`）**：不进入日常前端默认视野，不污染通用搜索；专供 AI 在需要固定复用模板/配图时按 `scope="ppt_library"` 精准索引。
   - **核心精选资产（`curated`）**：前端默认首屏与 AI 默认检索焦点，确保高信噪比。
3. **让人类使用者作为“最终裁决者”一目了然**  
   桌面端不堆砌原始文件路径，而是按贴合直觉的 **9 大中文业务分类 + 二级动态细分标签** 展示，并提供一键「复制给 AI」引用能力，形成“人挑方向 → AI 深读执行 → 沉淀回库”的闭环。

---

## 2. 五大第一性原则

| 原则 | 核心约束 | 工程落地 |
| :--- | :--- | :--- |
| **原则 1：唯一口径与同源分类** | 桌面端、检索引擎与 AI 接口绝不能各算各的分类 | `app/core/facets.py` 统一定义 `AssetScope`（3 作用域）与 `AssetFacet`（9 大互斥中文分类），自动纠偏历史错标为 `image` 的 `.svg` 文件 |
| **原则 2：分层披露与 Token 预算** | AI 上下文是稀缺资源，禁止默认全量吐出大字段 | `search_assets` 提供 `view="counts"`（摸底 ~600 字符）→ `view="index"`（默认目录 ~220 字符/条，省 **80%+** Token）→ `get_asset`（单条深读） |
| **原则 3：大宗归档索引隔离** | 低级大宗模板只做固定复用索引，不得淹没核心资产 | 默认 `scope="curated"`；查 PPT 模板显式切 `scope="ppt_library"`；精确 ID/Hash/项目自动穿透 `all` 并在无结果时给智能 `hint` |
| **原则 4：细分优先、可追溯、防幻觉** | 宁缺毋滥，绝不伪造用户授权或编造引文 | `ai_inferred` 与 `user_stated` 严格隔离；知识必附出处；资源 `pmos://profile/brief` 强制经敏感筛查脱敏 |
| **原则 5：零破坏向后兼容** | 升级调用效率的同时不破坏已有脚本、MCP 契约与单测 | 严格保持 39 个 MCP 工具签名兼容；桌面端保留既有控件与桥接方法；零数据库 Schema 破坏性变更 |

---

## 3. 真实库分布实测基线（2026-12-23）

- **总规模**：`3,406` 条资产 / `27,074` 条标签 / `45` 个项目 / `22` 条个人记忆 / `45` 条知识笔记（`39` 条图谱边）。
- **作用域分布**：
  - `curated`（核心精选）：**534 条（15.7%）**
  - `ppt_library`（PPT 模板索引库）：**2,872 条（84.3%）**
- **9 大业务分类（全库 / 核心精选）**：
  1. `skill_code`（AI 技能与脚本）：全库 **20** / 核心 **20**
  2. `paper_chart`（科研与论文图例）：全库 **100** / 核心 **100**（独立拆分）
  3. `svg`（矢量图 SVG）：全库 **89** / 核心 **89**（含自动纠偏的 15 条 `.svg`）
  4. `model_3d`（三维模型与渲染）：全库 **63** / 核心 **63**
  5. `image`（图像海报与立绘）：全库 **520** / 核心 **176**
  6. `design_pack`（字体与设计配套）：全库 **129** / 核心 **55**
  7. `slides`（演示文稿 PPT）：全库 **2,314** / 核心 **14**
  8. `data_doc`（数据表与参考文档）：全库 **168** / 核心 **15**
  9. `video`（视觉短片）：全库 **3** / 核心 **2**

---

## 4. 分阶段实施计划

### Phase 1：统一分类底座 + 解决桌面端截断（已完成）
- **核心模块**：`app/core/facets.py`、`app/desktop/service_bridge.py`、`app/desktop/views/assets.py`。
- **交付标准**：
  - 9 大中文业务分类 + 3 大作用域分舱统一口径；
  - 桌面端默认聚焦 `curated` 核心精选，左侧显示 9 大分类实时计数，顶部支持动态二级子标签、智能集合、真分页（每页 60 条，彻底修复 `limit=400` 截断）与「复制给 AI」引用按钮。

### Phase 2：AI 友好调用层 + 只读资源 + AI 操作说明（已完成）
- **核心模块**：`app/core/models.py`、`app/retrieval/search_engine.py`、`app/mcp/tools.py`、`app/mcp/server.py`、`docs/AI_AGENT_PLAYBOOK.md`、`docs/MCP_DESIGN.md`。
- **交付标准**：
  - `search_assets` 支持 `scope` / `facet` / `any_tags` / `exclude_tags` / `offset` / `view="counts"|"index"|"full"` / `sort_by`；默认 `view="index"` 为 AI 节省 **80%+** Token；
  - 注册 4 个只读 MCP Resources：`pmos://guide`、`pmos://taxonomy`、`pmos://profile/brief`、`pmos://projects/active`；
  - 保持 39 个 MCP 工具 100% 向后兼容并对 4 个 v1.0 重叠工具标注推荐替代。

### Phase 3：场景级上下文聚合与精简暴露档位（已上线）
- **核心模块**：`app/mcp/permissions.py`、`app/mcp/tools.py`、`app/mcp/server.py`、`app/cli.py`、`scripts/run_mcp.py`。
- **已交付能力**：
  - 引入 `pmos_brief(goal, project_id?)` 一键任务上下文聚合包（≤ 5 条、≤ 2 KiB、预留高相关知识席位）与 `pmos_search` / `pmos_read` / 跨进程持久化幂等 `pmos_propose`；
  - 支持 `pmos mcp --profile readonly|core|full` 暴露档位开关与权限等级真实交集过滤（`scripts/run_mcp.py` 委托统一 CLI 入口）。
- **后续可选演进**：按需为经典桌面端补充缩略图网格画廊（默认星仪工坊已具备虚拟网格灯箱）。

### Phase 4（长期演进）：融合「白昼瓷釉星仪工坊」视觉规范
- **目标**：对照 `docs/FRONTEND_CREATIVE_DESIGN_SPEC.md` 逐步演进 L0 星仪总览、灯箱浮片与版本对光尺体验。
