# 更新日志（CHANGELOG）

本项目遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 与 [语义化版本（SemVer）](https://semver.org/lang/zh-CN/) 规范。

---

## [3.0.1] - 2026-12-27

### 新增

- 灯箱支持拖入本机技能文件夹和公开的 GitHub、skills.sh 链接。部署 Agent 和简介工具独立选择。通用技能默认部署到三个工具，专用技能按声明和已登记标签限制范围。
- 顶栏和命令面板可启动独立 CMD 或 Windows PowerShell 终端，支持普通权限和经 Windows 确认的管理员权限。
- 「关于我」新增加密个人资料。应用内查看、修改、恢复都需当前 Windows 账户验证。另行授权的本机客户端可以按字段读取。
- 人脉支持本机加密的微信名册，核对和修改保留在本机。名册不进入共享检索和云端备份。

### 优化与修复

- 终端清屏后从左上角显示当前目录提示符，保留尚未提交的输入，清掉旧输出和滚动记录。修复再次输入时光标跳回原位置的问题。
- 灯箱部署弹窗采用可拖动的深色标题区，统一预览页签和下拉框的圆角。打开即可选择来源、执行 Agent 和简介工具，切换技能时保留两项工具选择。
- 星仪采用更宽的环带绘制范围，星点、引线和文字随轨道同步移动。人脉以行星和卫星显示关系，交互时暂停自动运动。
- 知识页优先显示笔记目录。星轨支持滚轮缩放、拖动平移和旋转，可追溯项目与笔记间的关系。
- 灯箱把详情移到左侧，技能卡片直接展示用途。统一适用范围勾选框、首页选中状态和键盘焦点的深色圆角样式。
- 离线打包得意黑和 Space Grotesk。标题、中文控件、阅读正文与终端分别排版，诊断页按实际加载和渲染情况显示字体、GPU 状态。
- 修复把 rclone 的配额提示误判为 Google 云端硬盘限流的问题。备份确认、任务执行和回执均核对加密个人资料的范围，范围不一致时停止上传。核验或补传仍使用原来的密文。
- MCP 服务显示名称统一为 Project Memory OS。只读工具说明补充了灯箱素材和技能的检索方法。

### 升级与恢复

- 个人资料随加密归档保存，支持单独恢复。密钥和 AI 读取授权保存在本机。更换设备前需另存恢复密钥，微信名册和以引用方式使用的原件需要单独保留。

[查看安装与升级说明](docs/releases/v3.0.1.md)

## [3.0.0] - 2026-12-26

### 新增

- Windows 桌面改用深色「记忆工坊」。九个工作区覆盖星仪、项目、记忆、灯箱、知识、人脉、跨 AI 共享、备份和设置。将智能检索、素材管理、关系分析、协作工具、任务详情、数据源管理嵌入工作台。
- 新增 Windows 启动器、独立桌面宿主、星空启动页和应用图标。按资料库识别已有窗口，等到首帧就绪再收起启动页。支持启动自检和跳过启动页。
- 项目册支持团队项目、独立竞赛及按本机或客户端来源查看归档。读取已关联的 Codex、Antigravity、Claude Desktop 会话归档标记，按项目去重，不回写外部客户端，也不覆盖原项目状态。
- 备份页默认展示 Google 云端硬盘。支持组件安装与校验、独立授权、定时和手动备份、云端回执核对，以及同一授权下的一次原归档核验与补传。
- 在「设置 → 备份方式」中按需添加本地加密备份、Obsidian 与 Notion。每种方式独立启用和调整周期。移除时停止该项计划，保留历史与文件。

### 体验与性能优化

- 星仪只展示最近打开的至多四个项目，按数量分配轨道位置。拖动时节点沿轨道移动，名称完整换行，引线随位置与避让空间调整。「精简动效」关闭时，星环缓慢旋转并有明暗变化。
- 星仪优先使用 WebGL 2，依据实际渲染环境显示设备信息。不可用时降级到低帧率 CPU 绘制或静态图，窗口转入后台时暂停自动动效。
- 工作台适配宽屏与窗口缩放。侧栏支持拖动、记忆宽度和双击复位。统一原生确认弹窗、选择器、快捷命令和草稿保护，移除重复的锁定入口与界面切换按钮。
- 跨 AI 共享按 ChatGPT、Antigravity 和 Claude 汇总客户端活动。检测到匹配本库的 MCP 配置时收起 API 表单，仍可随时展开。分别展示历史活动和配置状态。

### 修复与数据保护

- 修正无边框窗口中下拉控件无法操作、窗口缩放后大面积留白、环带整体上下摆动、名称截断等问题。
- 修正安装版与便携版 MCP 识别，核对同一套程序及资料库。旧偏好或旧配置不再固定运行版本。桌面、CLI、API 与 Windows 文件版本统一为 3.0.0。
- 区分本机校验与云端上传结果。上传失败时保留恢复点。在同名文件存在时只核验，内容不一致时停止。收件箱原稿默认排除，单次范围与长期计划分开确认。
- 发布脚本限定配置模板，拒绝包含本机运行数据、凭据和未知配置的目录，逐文件检查便携包，再生成 SHA-256 清单。安装版与便携版使用独立的可写根目录。

### 升级提示

- 升级前先校验加密归档，单独保管恢复密钥和引用文件。由源码版切到安装版时，请特别核对原资料根目录。首次使用或更换客户端后，用只读 MCP 调用验证接入。
- 本次发布还包含 2.1.0 之后主分支已合入的搜索分页、记忆提议去重、知识来源核验、素材分类与评分、镜像分歧处理及迁移 016、017。既有数据库按迁移记录补齐更新。

[查看安装与升级说明](docs/releases/v3.0.0.md)

### 2.1.0 之后的开发记录

以下条目保留当时的实现与阶段性测试结果。日常入口、默认行为及发布版本以上面的 3.0.1 说明为准。

#### 安全与架构加固（深度审查、`0ce30fe` 回归复测 & `0d1f611` 更新复审全部 7 大项组合与升级边界修复）

- **迁移 `017` 与 P0-01 旧库空基线/过期裁决防护**：新增非破坏性迁移 `migrations/017_post_016_integrity_hardening.sql`（历史迁移 `001`–`016` 零改动），为 `notion_comparisons` 持久化远端完整可编辑投影 `remote_projection_json`、为 `asset_versions` 持久化创建者 `created_by` 并精确修正 015→016 升级后历史未升格自评的 `promotion_eligible=0`；`NotionSyncEngine._sync_single_entity` 统一保护直推/定时/中断任务恢复三条路径（旧映射缺基线时仅双方完全相等才只读建立基线，任何差异一律进 `conflict` 保留远端）；`resolve_conflict` 核对完整远端字段投影，裁决前同时间戳再改写使 `keep_local`/`accept_remote` 两种裁决均作废。
- **P0-02 验证统一结论、独立验证者、修订与过期边界**：`ValidationManager` 与 MCP 统一以最终结论 `verified` 且独立合格才标 `version_verified=True`（同版先 `passed` 后 `failed` 三端均不再宣称 `verified`）；REST 默认/匿名占位身份禁止直接将 `agent_submission` 升格 `verified`；`find_reusable_components(verified_only=True)` 在 SQL 层排除 `curated_untested`；`MemoryManager.is_source_resolvable` 按 `pmos:` 实体与精确修订号核查（`rev/999` 不得进 B 级/底色/简报），`search_memories` 统一排除已过期记忆；知识与记忆新增 `get_revision(id, rev)` 直查突破 50 条窗口（第 51 版可精确读回 `rev/1`）。
- **P0-03 全链路出站终检与字节级预算硬上界**：`list_recent_assets`/`get_related_assets` 接入资产出站拦截，`get_asset`/`get_asset_usage_guide`/`pmos_read` 阻止受限版本说明回流，`memory_read` 过滤受限 `related_memories`；`egress.py` 新增 `redact_embedded_local_paths` 与 `sanitize_egress_value` 彻底脱敏独立路径、行内引文、修订快照与 Notion `Details` 等自由文本；`cost_control.py` 无 `tiktoken` 回退采用字节级 BPE 严格上界 `len(text.encode('utf-8')) + 128` 并优先校核日/月上限，中文表格与纯数字矩阵三组样本发前 100% 拦截不越 `$2.00`。
- **P0-04 备份副本逐份强核验与受损高星告警**：`BackupManager.audit_recovery_coverage` 复核每份本地副本的真实字节大小与 SHA-256（损坏或 1 字节副本一律判 3-2-1 不达标）；损坏的高星 CAS 同步出现在 `cas_corrupted_asset_ids` 与 `high_rated_unprotected_ids`。
- **P1-05/06/07 精简引导、简报保知识、稳态分页、提交后镜像与原子删标**：`readonly`/`core` 档搜索 `hint` 与 `guide` 仅推荐当前可见工具；`pmos_brief` 在 2 KiB 字节裁剪时先缩长标题/移除多余普通资产始终保全精确命中知识；`pmos_search` 非资产三类取消 500 截断实现任意页恒定总数真分页；`pmos_propose` 改为提交后按同 ID 幂等同步 Vault 镜像（主页失败重试仅留 1 实体/1 回执/1 笔记）；`update_asset_metadata` 单一事务原子更新元数据与标签（歧义删标报错连带摘要一起回滚）并新增 `remove_tag_ids` 入参；`SearchEngine` 新增强编号硬约束与文本证据簇封顶（封存原 24 题 `top1=24/24`、改写 24 题 `top1=23/24, top3=24/24, zeros=0`、硬编号反例 `0`；全量 **151/151 pytest** 与 `workbench/smoke.py` PASS；真机 GPU、真实云端与本机外部客户端切换 `core` 仍待后续实测）。
- **前置 `0ce30fe` / `0d1f611` 加固记录（保留）**：新增非破坏性迁移 `migrations/016_audit_hardening_persistence.sql`（`synced_projection_json`、`actor`/`promotion_eligible`、`mcp_proposal_receipts`）；Notion 超 1,900 字防截断三方合并、分页拉取与路径脱敏；Obsidian 改写高信度记录背书隔离；`scripts/run_mcp.py` 委托 `app.cli.mcp_main` 支持 `--profile readonly|core|full`；4 核心工具接入 `agent_activity` 与外部 MCP 禁改星级/评语。

#### 新增（先 AI，再我 · 资产分级分类与 AI 精简调用）

- 新增统一业务分类与精简投影底座 `app/core/facets.py`：定义 3 大作用域（`curated` 核心精选 / `ppt_library` PPT 模板索引库 / `all`）与 9 大互斥中文业务分类（独立拆分 `paper_chart` 科研与论文图例，自动纠偏历史错标为 `image` 的 `.svg` 文件）。
- 升级 `SearchEngine` 与 FastMCP `search_assets`（保持 39 工具零破坏）：新增 `scope`、`facet`、`any_tags`/`exclude_tags`、`offset`、`sort_by`、轻量分页仅水合当前页，以及 `view="counts"|"index"|"full"` 三级省 Token 投影与 `ppt_library` 智能提示；新增 4 个只读 MCP Resources（`pmos://guide`、`pmos://taxonomy`、`pmos://profile/brief`、`pmos://projects/active`）。
- 升级桌面端经典资产库视图 `app/desktop/views/assets.py`：默认聚焦核心精选并隔离大宗 PPT 索引库，新增左侧 9 大业务分类栏、动态二级细分标签条、智能集合、每页 60 条真分页（彻底修复 400 条硬截断）及「复制给 AI」一键引用按钮。
- 新增 `docs/FIRST_PRINCIPLES_AND_PLAN.md`（第一性原则与演进计划）与 `docs/AI_AGENT_PLAYBOOK.md`（面向 AI Agent 的操作说明，明确入库须尽量填写来源文件地址），同步对齐 `docs/MCP_DESIGN.md`（39 工具 + 4 Resources），新增 `tests/test_facets_and_ai_calling.py`。
- 新增 **资产 1~5 星主观权重评分与态度评语全链路**：新增无损迁移 `migrations/015_asset_user_rating.sql`（`user_rating` / `user_attitude_note` / `rated_at`）、`AssetManager.rate_asset` 与 `asset.rate` 审计；检索引擎支持 5★/4★ 显著提权、1★（避雷弃用）强降权但保留可见性并附 `attitude_warning`、态度评语纳入 FTS5/子串搜索、支持 `min_user_rating`/`only_rated`/`sort_by="rating"`；MCP（`search_assets`/`get_asset`/`get_asset_usage_guide`/`find_reusable_components`/`register_asset`/`update_asset_metadata`，保持 39 工具）、REST API（`POST /api/v1/assets/{id}/rating`）、PySide6 桌面端右侧内联打分卡与「4★+ 优选」「已评分」快捷集合、以及 Web 工作台灯箱双端同步支持；新增 `tests/test_asset_user_rating.py`（全量 132 项测试通过）。
- 新增 **资产多维分类标签体系（手工+AI 协同）与 PMOS 服务端内置 Skill Hub**：基于既有 `asset_tags(tag, category)` 表零迁移激活 6 大标准标签维度（`项目`/`类型`/`问题/Bug`/`解决方法`/`主题/技术`/`通用`），支持中英文前缀写法（如 `项目:<项目名>`、`类型:bug`、`问题:<Bug名>`、`解法:<解决方法>`）、增量增删防覆盖与分类精准检索；新增 `app/mcp/builtin_skills.py` 将 4 套 PMOS 专属操作技能（`tagging-and-writing` / `asset-retrieval` / `inbox-curator` / `memory-steward`）原生内置于 MCP 服务端（通过 `instructions`、`pmos://skills`、`pmos://skills/{skill_name}` 与 3 个 MCP Prompts 下发，任意 Agent 接入 PMOS 即用无需逐端安装）；桌面端右侧新增彩色流式标签分类编辑卡（联想补全、逗号多贴、一键快捷贴标、点击筛选与点 × 删除），Web 工作台与 REST API（`/api/v1/assets/{id}/tags`、`/api/v1/tags/catalog`）同步补齐；新增 `tests/test_asset_tagging_and_builtin_skills.py`（全量 135 项测试通过）。

#### 仓库许可

- 为原创内容增加 MITNC-1.0 许可，保留第三方条款与署名。

#### 使用与安全修复

- 项目表单仅提交改动的字段。遮罩和隐藏字段无法清空原文，过期的界面版本不能覆盖新数据。
- 受管的记忆与知识笔记分别记录本机修订、正文指纹和镜像文件指纹。双方都有修改时暂停覆盖，可并排核对、逐条选择，在「镜像分歧」回看当时的两份原文。已确认记忆仍需单条审批。
- 修正知识笔记的历史读取与恢复参数。表单保存期间阻止重复提交，成功后退出编辑，回执丢失可按原操作编号重试。未保存离开前提示，草稿只在当前会话里。
- 收件箱原稿可选加入加密备份。默认关闭，支持外部副本、逐文件校验和空目录恢复。包外清单隐藏原稿文件名与散列值。
- 文本和向量请求按每次尝试单独预留和结算，错误回执保留用量，无回执的可能支出单列，重试前再次核验预算。
- 首屏可切换最近项目、续写进展和计划。待核实记忆与修改审批分别计数。罗盘按可用空间聚合，数字可展开。优化小窗口标签和中文快速搜索回车。
- 新增迁移 `012`–`014`。不回填无法核实的旧同步基线或历史重试费用。旧库升级前请先核验近期备份。

#### 新增

- 源码版默认启动记忆工坊，包含可拨动的星仪、项目档案、单条记忆盖印、版本灯箱、知识与 Wiki、人脉名片、工具足迹、同步和检修。保留 `--classic` 经典入口。
- 新增 Qt 离线资源、前端源码与锁文件、进程内工作台接口、媒体预览进程、隔离交互验收脚本。详见`workbench/README.md`。
- 增量迁移 `008`–`011` 记录界面事件、操作回执、审批基准、互动时间线、Wiki 步骤、工具活动及 Notion 对照。接入已有数据库前请确认加密备份可恢复。

#### 变更

- 独立 HTTP API 收紧主机、端口与来源检查。记忆升格须经过本人确认，外部客户端不能以请求字段代替授权。
- 资产预览绑定归档或已登记版本。Vault 检测到手动编辑时保留差异，Notion 对有单页对照的项目与知识支持人工裁决。
- 工作台验证包含三档窗口、单条授权、缩略图、锁屏、名片逐组核对和双端编辑。生产恢复及联网同步仍待实测。

---

## [2.1.0] - 2026-12-20

### 新增（Added）
- **Windows 独立发行安装包与绿色便携版（免装 Python）**：
  - 新增 `packaging/` 打包体系（`entry_desktop.py`、`entry_cli.py`、`pmos.spec`、`pmos_installer.iss`）与一键打包脚本 `scripts/build_release.ps1`。
  - 通过单目录共享依赖多入口方案生成 `ProjectMemoryOS.exe`（无黑框 D1 星盘图标桌面端）与 `pmos.exe`（统一多命令 CLI：`desktop` / `init` / `doctor` / `api` / `mcp` / `search` / `backup` / `--version`）。
  - 发行 **Windows 图形化安装向导**（`ProjectMemoryOS-v2.1.0-win64-setup.exe`，用户级免 UAC 安装，数据隔离于 `%LOCALAPPDATA%\ProjectMemoryOS`，覆盖升级/卸载不丢数据）、**绿色免安装便携版**（`ProjectMemoryOS-v2.1.0-win64-portable.zip`，内置 `PORTABLE_MODE` 标记随目录便携运行）及 `SHA256SUMS.txt` 完整性校验清单。
  - 在 `app/core/config.py`、`app/desktop/icons.py` 与 `app/cli.py` 实现冻结运行路径解析、首次启动默认 YAML 自动初始化与只读内置 `migrations/` 无损升级回退，新增 `tests/test_packaging_runtime.py`（3 项专项测试）。
- **三端自动同步与灾备组件（Obsidian + Notion + D 盘加密备份）**：
  - 升级 `app/automation/scheduler.py`、`app/core/container.py` 与 `app/desktop/service_bridge.py`，支持三端守护规则的启用开关与周期持久化、后台队列并发防重入、任务完成回调回写及桌面端 60 秒低频温和巡检；修复 `rule-vault-sync` 为完整双向同步（先拉后推）。
  - 新增 `app/desktop/widgets_autosync.py`（`AutoSyncBackupWidget`），嵌入总览仪表盘右侧，集中呈现三端状态珠、相对时间、独立开关、周期选择、单项立即执行与一键全同步；新增 `tests/test_auto_sync_suite.py`（2 项端到端及离屏测试）。
- **人际关系表（Personal CRM）与互动时间线**：
  - 新增非破坏性迁移 `migrations/007_people_crm_and_interactions.sql`，扩展 `people_entities` 并新增 `people_fts` 中文全文索引与 `person_interactions` 互动记录表。
  - 新增 `app/memory/people_manager.py`（中英文圈子解析、组合检索、互动自动刷新最近联系、明文密钥拦截与软归档）。
  - 新增 5 个跨 AI FastMCP 工具（`people_search` / `people_read` / `people_create` / `people_update` / `people_add_interaction`，总工具数 `34 → 39`）。
  - 新增 PySide6 桌面端第 15 个视图「人际关系表」（`app/desktop/views/people.py` + `people_dialogs.py`），并支持 Obsidian `04-People/` 单向导出与 `07-Relations/星团-人际关系网.md` 索引；新增 `tests/test_people_crm.py`（3 项测试）。
- **Obsidian 3D 星空图谱（Galaxy View）跨实体串联**：
  - 升级 `app/vault/vault_manager.py`，自动为知识/记忆/项目/人物笔记生成 `aliases` 消除 Obsidian 幽灵节点，将跨实体关联渲染为真实 `[[双向链接]]` 并自动维护主题星团索引页。

### 变更与视觉精修（Changed）
- **PySide6 桌面端视觉重构 Phase A + Phase B1「暖灰纸感工作站」**：
  - 引入设计 Token 体系 `app/desktop/tokens.py`（`PALETTE_WARM_PAPER`：暖底 `#F5F3EF`、实色暖灰侧栏 `#EDEAE4`、纸白卡片 `#FFFDF9`、墨蓝主操作 `#2F4A8A`）与 `app/desktop/icons.py` 高 DPI SVG 渲染缓存，全面消除硬编码散落样式与彩虹 KPI 噪音。
  - 新增 17 枚 20px 线性 SVG 图标与 `app/desktop/nav_delegate.py`：15 个视图重组为 5 大语义分组（日常 / 知识沉淀 / 项目与资产 / 数据接入 / 系统运维），智能检索提至第 2 位，支持运维组独立折叠与待审批/冲突实时角标。
  - 新增 `app/desktop/rich_text.py`（适配 Qt `QTextBrowser` 的 4px 语义色边卡片与时间线）及通用组件升级（`Avatar`、`ClosenessDots`、`SegmentedControl`、`DistributionBar`、`Toast` + `notify()`、16:10 动态 DPI 资产预览）。
  - 全面精修总览仪表盘、人际关系表、个人记忆中心与资产中心四大高频视图，补齐 `Ctrl+K` / `Ctrl+R` 全局快捷键。
- **专属应用图标升级（D1「瓷白四色流光星盘」）**：
  - 新增 `scripts/generate_desktop_icon.py`，输出矢量母版 `pmos.svg`、256px 预览图 `pmos_256.png` 及 7 档光学调优多分辨率 `pmos.ico`；增强桌面快捷方式脚本支持即时刷新图标缓存。
- **全仓库脱敏与通用化**：
  - 强化 `.gitignore`（全面拦截 `*.db*`、`*.pmosbak.enc`、`*.manifest.json`、`release/` 及本地个人脚本草稿），全面脱敏示例配置、文档与测试用例中的个人路径与模拟凭据字面量。
  - 重写根目录 `README.md` 与 `CHANGELOG.md`，更新 `PROJECT_REPORT.md` 与测试矩阵（**22 个测试模块、81 项用例 100% 通过**）。

### 修复（Fixed）
- **修复 Notion 假性冲突误判 Bug**：在 `app/notion/sync_engine.py` 新增 `_parse_iso_utc()` 与 `_is_remote_edited_after_baseline()`，采用 UTC `datetime` 解析与 60 秒整分钟截断容差替代原有字符串 `!=` 比对，彻底根治 Notion 整分钟截断时间戳与本地微秒同步基准误判冲突的问题（新增回归单测）。
- **修复 `app.storage.cas` 独立导入循环依赖**：将 `app/core/__init__.py` 重构为 PEP 562 `__getattr__` 延迟导出并调整 `app/storage/cas.py` 常量定义顺序，消除跨模块循环导入。
- **修复 Windows 微软雅黑字体符号兼容与渲染细节**：替换离屏环境下会渲染成方块字符的特殊箭头符号，修复卡片内 `QTabBar` 透明底继承与表格角落白块问题。

---

## [2.0.0] - 2026-12-16

### 重大升级：从数字资产管理系统升级为个人记忆与认知操作系统（Personal Memory OS 2.0）
- **六层架构演进与无损迁移（`migrations/006_personal_memory_os_v2.sql`）**：
  - 完全保留 `001`–`005` 历史结构与生产数据零丢失，增量新增 `source_materials`、`personal_memories`、`personal_memories_fts`、`memory_revisions`、`knowledge_revisions`、`knowledge_conflicts`、`people_entities`、`review_reports`、`vault_sync_state`、`pending_approvals`、`automation_rules`，并兼容扩展 `projects`、`knowledge`、`knowledge_relations`。
- **L1 多源数据采集解析层（`app/ingestion/`）**：
  - 新增 `DocumentParser`（严格只读解析 `.docx` / `.pptx` / `.xlsx` / `.pdf` / `.html` / `.md` / `.txt` / `.json`）、`WebClipper`（URL 抓取与正文提取）、`ChatImporter`（ChatGPT `conversations.json` / 通用 JSON / Markdown 聊天导入）、`HistoricalProjectImporter`（历史项目只读建档）。
- **L3 AI 理解层 2.0 升级（`app/ai_gateway/`）**：
  - 新增 `WIKI_EXTRACT`、`RELATION_IDENTIFY`、`CONFLICT_DETECT`、`MEMORY_EXTRACT`、`PERIODIC_REVIEW` 五类版本化 `v2.0` Schema 与防注入 Prompt；支持运行时动态切换模型及未配 Key 时的透明离线确定性提取。
- **L4 Obsidian Vault、LLM Wiki、知识图谱与 Personal Knowledge Model（`app/vault/`、`app/wiki/`、`app/graph/`、`app/memory/`）**：
  - 实现 Obsidian 标准 9 目录 Vault（`00-Inbox/` ~ `99-System/`）、`Homepage.md`、`07-Relations/Knowledge-Map.md` 及 YAML Frontmatter 受控双向同步与冲突保护。
  - 实现完整 9 步 `LLMWikiEngine` 知识提炼流水线（强制来源引用、区分源事实与 AI 推断、7 类有据关系识别与矛盾检测）。
  - 实现 `KnowledgeGraphEngine` 多实体关系图谱、`MemoryManager`（5 大子模块、A/B/C/D 四级可信度与防自动升格红线、合并/回滚/溯源/高敏审批队列）与 `ReviewService`（日报/周报复盘）。
- **L5 跨 AI 记忆共享（`app/mcp/`、`app/api/`）**：
  - FastMCP Server 2.0 扩展至 **34 工具**（零破坏性删除工具）；REST API `/api/v1` 新增 25+ 统一 Memory / Knowledge / Graph / Conflicts / Wiki / Vault / Reviews / Approvals / Automation 端点。
- **L6 桌面端、Notion 双向同步与自动化（`app/desktop/`、`app/notion/`、`app/automation/`）**：
  - PySide6 桌面端扩展至 14 视图（新增个人记忆中心、交互式矢量图谱画布、Agent/MCP/Vault/复盘/自动化面板与脱敏日志面板）；Notion 同步升级支持受控双向拉取与冲突裁决；默认主备份路径调整至 D 盘（`D:\ProjectMemoryOSBackups`）并支持自定义位置。
- **交付与验收**：全量 72 项自动化测试通过，完成生产库无损升级、Obsidian Vault 落地与隔离灾难恢复演练，补齐 2.0 全套架构、迁移、API、MCP、部署与灾备文档。

---

## [1.0.0] - 2026-12-16

### 新增与加固（Milestone 8: Hardening & Release）
- **可观测性与首次运行体验**：新增 `app/core/diagnostics.py`（健康诊断、12 步首次运行就绪清单与二次脱敏 JSON 诊断包导出），并接入 REST API 与桌面端。
- **日志脱敏安全加固**：增强 `app/core/logging_config.py`，覆盖 `pmos_*`、`Bearer`、PEM 私钥头与 `authorization` 脱敏，消除计数元数据误伤。
- **CLI 与 Windows 运维脚本**：新增统一命令行入口 `app/cli.py`（`pmos-init/doctor/api/mcp/desktop/search/backup`）、`scripts/doctor.py`、`scripts/install.ps1`、`scripts/start.ps1` 与无黑框桌面启动脚本 `scripts/launch_desktop.vbs`。
- **加固测试与文档**：新增 `tests/test_integration_security_perf_m8.py`（10 阶段端到端集成、全介质零泄露扫描、500 资产检索基准与新装测试），交付 `SECURITY.md`、`TROUBLESHOOTING.md` 及各外部接入指南。

---

## [0.7.0-m7] - 2026-12-16

### 新增
- 完成 **Milestone 7（Notion 云端镜像同步 & 3-2-1 加密备份恢复）**：迁移 `005`、`app/notion/*`（6 库幂等增量、敏感拦截、冲突保护、重试队列）、`app/backup/*`（SQLite 在线热备 + CAS 打包 + AES-256-GCM 密钥分离加密 + 3-2-1 副本与防篡改隔离恢复）及专项测试。

---

## [0.6.0-m6] - 2026-12-16

### 新增
- 完成 **Milestone 6（PySide6 Windows 桌面客户端）**：引入精简版 `PySide6-Essentials`，实现 `DesktopServiceBridge` 零直连 SQL 边界、11 大中文视图、位图/SVG/GIF/安全文本预览及离屏渲染验收。

---

## [0.5.0-m5] - 2026-12-16

### 新增
- 完成 **Milestone 5（MCP Server、本地 REST API 与持久化后台任务系统）**：迁移 `004`、`BackgroundJobManager`、FastAPI `/api/v1` 回环鉴权接口、FastMCP 19 工具与 4 级权限矩阵，以及 SQLite 跨进程锁重试保护。

---

## [0.4.0-m3-m4] - 2026-12-16

### 新增
- 完成 **Milestone 3（AI Gateway）** 与 **Milestone 4（Automatic Archiving）**：迁移 `003`、Windows DPAPI 凭据隔离、OpenAI/Gemini 网关、预算硬限与重试队列、双层敏感内容拦截、6 维价值评估、版本级验证、防伪知识库与 7 阶段准入流水线。

---

## [0.2.0-m2] - 2026-12-16

### 新增
- 完成 **Milestone 2（Discovery 资产发现）**：迁移 `002`、排除规则引擎、受控目录只读扫描与 Watchdog 实时监控、GitHub Level 1–3 只读分析、中文无空格组合词检索增强与视觉资产中文策展引擎。

---

## [0.1.0-m1] - 2026-12-16

### 新增
- 初始化 `ProjectMemoryOS` 独立仓库与 Python 3.12 隔离虚拟环境，完成 Milestone 1（SQLite WAL 核心底座、防篡改迁移、SHA-256 CAS、不可变版本与 Phase 1 检索引擎）。
