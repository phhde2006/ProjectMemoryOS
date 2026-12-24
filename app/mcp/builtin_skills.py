"""PMOS 服务端内置技能中心（Builtin Skill Hub）。

设计目的：
- 将与 Project Memory OS 强相关的操作规程（写入格式与多维标签规范、资产检索漏斗、
  收件箱整理、记忆治理巡检）直接托管在 PMOS MCP 服务端内部。
- 任意 AI Agent（Claude Code、Codex、Antigravity、Cursor 等）只要接入 `project-memory-os`
  MCP Server，即通过 `instructions`、`pmos://skills`、`pmos://skills/{skill_name}` 与
  MCP Prompts 自动获得并调用这些技能，**无需在每个客户端重复安装本地 Skill 文件**。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class BuiltinSkill:
    name: str
    title: str
    summary: str
    triggers: tuple[str, ...]
    content: str


_TAGGING_AND_WRITING_MD = """# PMOS 写入格式与多维标签规范（`pmos://skills/tagging-and-writing`）

> 适用场景：向 Project Memory OS 写入任何 **资产（`register_asset` / `update_asset_metadata`）**、**知识（`knowledge_create`）** 或 **个人记忆（`memory_create`）** 时自动遵循本规范。

## 1. 为什么必须结构化打标？
统一的多维标签让人类在桌面端一键按维度筛选，也让 AI 跨项目秒级定位“哪个项目出过什么 Bug、怎么修的、哪个脚本能直接复用”。

## 2. 六大标准标签分类（支持中英文前缀）

PMOS 资产标签原生支持 `分类:标签` 格式（中英文冒号皆可，后端自动归一化入库到 `asset_tags(tag, category)`）：

| 分类键 | 中文前缀别名 | 含义 | 示例 |
| :--- | :--- | :--- | :--- |
| `project` | `项目:` / `项目名:` | 所属项目名称 | `项目:ProjectMemoryOS`、`项目:WebApp` |
| `type` | `类型:` / `场景:` | 记录类型/用途 | `类型:bug`、`类型:排障`、`类型:脚本`、`类型:模板`、`类型:决策` |
| `issue` | `问题:` / `bug:` / `故障:` | 具体 Bug 或问题名称 | `问题:SQLite锁表`、`问题:PyInstaller缺依赖` |
| `solution` | `解法:` / `修复:` / `方案:` | 对应解决方法名称 | `解法:WAL模式与重试`、`解法:补充hiddenimports` |
| `topic` | `主题:` / `技术:` / `领域:` | 技术栈/领域/视觉风格 | `主题:PySide6`、`主题:MCP`、`主题:科研绘图` |
| `general` | 不加前缀（默认） | 自由补充标签 | `主力复用`、`待整理`、`常用` |

> **命名去重原则**：先读取 `pmos://taxonomy` 的 `tag_catalog` 查看已有标签，优先复用已有项目名与高频词，避免同一项目被写成多个同义碎片。

## 3. 典型场景标准写入模板

### 场景 A：记录项目 Bug 与解决方法（高频必用）
当某个项目出现 Bug 并定位/解决后：
1. **必打 4 维标签**：
   `["项目:<项目名>", "类型:bug", "问题:<简洁Bug名>", "解法:<简洁解决方法名>"]`
   可按需补 1~2 个技术主题标签（如 `"主题:SQLite"`）。
2. **写入知识库（`knowledge_create`）**：
   - `knowledge_type`: `"troubleshooting"`（或 `"practice"`）
   - `title`: `"<项目名>：<Bug现象> 排查与 <解决方法>"`
   - `tags` / `core_concepts`: 填入上述多维标签列表
   - `content`: 必须分区写清「① 问题现象与复现条件」「② 根因定位（原始事实）」「③ 解决方法与验证结果」「④ AI 补充推断（如有）」
   - `applicable_conditions` / `limitations`: 明确触发环境与适用边界
   - `source_citations`: 必填来源文件地址、报错日志路径或提交哈希
3. **若有相关脚本/补丁/截图/文档资产（`register_asset` 或 `update_asset_metadata`）**：
   - 使用同样的多维 `tags`（修改已有资产时优先传 `add_tags`，**不要覆盖清空用户手动贴的标签**）。
   - 填写 `source_location` 或 `file_path` 来源文件地址。

### 场景 B：提交可复用脚本 / 技能 / 视觉素材资产
- `tags` 推荐：`["项目:<项目名或自建库>", "类型:<脚本/模板/图例/海报>", "主题:<技术或风格>"]`
- 同步填写 `description`（一句话说清用途）、`usage_instructions`（怎么用）、`source_location`（来源路径）。
- **严禁 AI 擅自打 `user_rating`（1~5 星）**；仅当用户明确口头表态时才代记。

### 场景 C：沉淀个人偏好与决策记忆（`memory_create`）
- 必须带 2~5 个简短标签（如 `["偏好", "文档格式", "Markdown"]`）。
- 凡 AI 自行推断一律传 `verification_status="ai_inferred", user_authorized=False`，严禁伪造 `user_stated`。
- 严禁写入明文 API Key、Token、私钥或密码。
"""


_ASSET_RETRIEVAL_MD = """# PMOS 资产检索与复用规范（`pmos://skills/asset-retrieval`）

> 第一要义：**先 AI 效率，再人类直觉；先核心精选，再大宗索引；先精简摸底，再按 ID 深读。**

## 1. 三步省 Token 检索漏斗
1. **摸底计数**：`search_assets(query=..., scope="curated", view="counts")`（返回总数、9 大大类分布与高频标签）。
2. **扫精简索引**：`search_assets(query=..., scope="curated", facet=..., tags=[...], view="index", limit=15)`（支持按 `项目:xxx` / `类型:bug` / `问题:xxx` / `解法:xxx` 或纯标签精准过滤）。
3. **按 ID 深读**：仅对选中的 1~3 条调 `get_asset(asset_id)` 或 `get_asset_usage_guide(asset_id)`。

## 2. 作用域分舱与 1~5 星主观权重
- 默认聚焦 `scope="curated"`；只有找大宗 PPT 模板时才显式切 `scope="ppt_library"`。
- 严格尊重用户 1~5 星主观权重：
  - `5★ 主力首选` / `4★ 推荐复用`：优先采用；
  - `2★ 慎用参考`：复用前先向用户说明短板；
  - `1★ 避雷弃用`（带 `attitude_warning`）：**严禁直接套用或默认推荐**，仅用于反面查证。
- 找用户自己看好的资产可传 `min_user_rating=4, only_rated=True, sort_by="rating"`。
"""


_INBOX_CURATOR_MD = """# PMOS 收件箱剪藏整理规范（`pmos://skills/inbox-curator`）

> 适用场景：用户要求“整理 00-Inbox”“看看新剪藏”“把收件箱笔记提炼进知识库与记忆”。

## 标准流程
1. **扫描与去重**：列出 `data/vault/00-Inbox/` 中未标记 `status: processed` 的文件（跳过 `_processed/` 与隐藏文件）；超过 5 篇时先给清单请用户确认本轮范围。
2. **敏感信息前置拦截**：发现明文 API Key / Token / 私钥 / Cookie 立即停止该篇入库并报告路径，不写 `status: processed`。
3. **四象限分拣**：Q1 高价值知识（`knowledge_create`）、Q2 关联既有项目（挂 `source_project_id`）、Q3 个人记忆候选（宁缺毋滥，强制 `ai_inferred`）、Q4 噪音（建议忽略，不擅自删原文件）。
4. **先查后写 + 结构化打标**：写入前先调 `knowledge_search` / `memory_search` / `project_search` 去重；冲突知识不覆盖旧条，改用 `knowledge_link(..., relation_type="CONTRADICTS", evidence=...)`；写入时按 `pmos://skills/tagging-and-writing` 补全多维标签与 `source_citations`。
5. **事实与推断分区**：正文必须将「原始材料事实要点」与「AI 补充推断」分区展示，知识默认 `unverified`。
6. **幂等回写 Frontmatter**：保留正文一字不改，仅回写 `status: processed`、`processed_at`、`pmos_knowledge_ids`、`pmos_memory_ids`，输出简洁战报。
"""


_MEMORY_STEWARD_MD = """# PMOS 长期记忆治理与复盘规范（`pmos://skills/memory-steward`）

> 适用场景：用户要求“维护记忆库”“做每日总结/每周复盘”“检查待审批队列、冗余记忆、备份与断链”。

## 核心治理流程
1. **全量盘点**：调 `memory_search(include_inactive=False, limit=100)` 与 `weekly_review` / `daily_summary`，检查重复记忆、过时目标、长期未转正的 C/D 级候选及 `pending_approvals` 队列。
2. **先给处置清单再动手**：对每条异常记忆给出明确建议（保留 / 建议升 A / 修订 / 合并 / 软归档），**严禁未经用户逐条确认修改或归档 A 级 `user_stated` 记忆，严禁物理删除**（统一走 `memory_archive` 软退出并支持 `memory_rollback` 恢复）。
3. **单一权威源巡检**：确认 SQLite + CAS 为唯一权威源，不引入冲突第三方记忆库，原资产文件保持绝对只读。
4. **复盘与冲突裁决**：汇总开放的知识冲突并请用户裁决，将本周已确认的新偏好/架构决策沉淀为规范记录（带出处与标签）。
"""


BUILTIN_SKILLS: dict[str, BuiltinSkill] = {
    "tagging-and-writing": BuiltinSkill(
        name="tagging-and-writing",
        title="PMOS 写入格式与多维标签规范",
        summary="向 PMOS 写入资产、Bug 排障知识或记忆时的标准多维标签格式（项目/类型/问题/解法/主题）与分区红线。",
        triggers=("记录bug", "写知识", "资产入库", "打标签", "写入PMOS", "沉淀经验"),
        content=_TAGGING_AND_WRITING_MD.strip(),
    ),
    "asset-retrieval": BuiltinSkill(
        name="asset-retrieval",
        title="PMOS 资产检索漏斗与评分规则",
        summary="三步省 Token 漏斗检索、curated/ppt_library 分舱隔离与 1~5 星主观权重避雷规范。",
        triggers=("找资产", "查模板", "搜脚本", "按标签筛选", "找PPT"),
        content=_ASSET_RETRIEVAL_MD.strip(),
    ),
    "inbox-curator": BuiltinSkill(
        name="inbox-curator",
        title="PMOS 收件箱剪藏提炼与入库",
        summary="消化 data/vault/00-Inbox/ 剪藏笔记的四象限分拣、敏感拦截、查重连线与幂等回写流程。",
        triggers=("整理收件箱", "00-Inbox", "消化剪藏", "提炼笔记"),
        content=_INBOX_CURATOR_MD.strip(),
    ),
    "memory-steward": BuiltinSkill(
        name="memory-steward",
        title="PMOS 记忆治理、复盘与防丢巡检",
        summary="个人长期记忆降噪治理、日报/周报复盘、知识冲突裁决与单一权威源巡检流程。",
        triggers=("维护记忆库", "每周复盘", "每日总结", "清理记忆", "待审批队列"),
        content=_MEMORY_STEWARD_MD.strip(),
    ),
}


def list_builtin_skills_payload() -> dict[str, Any]:
    """返回 PMOS 服务端内置全部技能的索引目录（供 `pmos://skills` 资源消费）。"""
    return {
        "architecture_note": (
            "以下技能由 Project Memory OS MCP Server 原生内置托管。"
            "任意接入本 MCP 的 AI Agent 无需在客户端单独安装 PMOS Skill，"
            "按场景直接读取 `pmos://skills/{skill_name}` 即可获得完整操作规程。"
        ),
        "total_skills": len(BUILTIN_SKILLS),
        "skills": [
            {
                "name": sk.name,
                "uri": f"pmos://skills/{sk.name}",
                "title": sk.title,
                "summary": sk.summary,
                "triggers": list(sk.triggers),
            }
            for sk in BUILTIN_SKILLS.values()
        ],
    }


def get_builtin_skill_markdown(skill_name: str) -> str:
    """按名称读取内置技能 Markdown；名称不存在时返回可用清单提示。"""
    key = (skill_name or "").strip().lower()
    alias_map = {
        "pmos-tagging-and-writing": "tagging-and-writing",
        "tagging": "tagging-and-writing",
        "writing": "tagging-and-writing",
        "pmos-asset-retrieval": "asset-retrieval",
        "retrieval": "asset-retrieval",
        "pmos-inbox-curator": "inbox-curator",
        "inbox": "inbox-curator",
        "pmos-memory-steward": "memory-steward",
        "steward": "memory-steward",
    }
    resolved = alias_map.get(key, key)
    skill = BUILTIN_SKILLS.get(resolved)
    if skill is not None:
        return skill.content
    available = "\n".join(f"- `pmos://skills/{k}`：{v.title}" for k, v in BUILTIN_SKILLS.items())
    return f"# 未找到内置技能：`{skill_name}`\n\n当前 PMOS 服务端内置技能如下：\n{available}\n"


def build_bug_fix_prompt(
    project_name: str,
    bug_name: str,
    solution_name: str = "",
) -> str:
    """生成用于记录项目 Bug 与解决方法的标准 MCP Prompt。"""
    sol = solution_name.strip() or "<请填写简洁解决方法名>"
    tags = [
        f"项目:{project_name.strip()}",
        "类型:bug",
        f"问题:{bug_name.strip()}",
        f"解法:{sol}",
    ]
    return (
        f"请将项目「{project_name.strip()}」的 Bug「{bug_name.strip()}」及其解决方法按 PMOS 写入规范沉淀到 Project Memory OS：\n"
        f"1. 先调用 `project_search(query='{project_name.strip()}')` 和 `knowledge_search(query='{bug_name.strip()}')` 查重并获取 `project_id`。\n"
        f"2. 调用 `knowledge_create` 记录排错经验（`knowledge_type='troubleshooting'`），务必填入：\n"
        f"   - `tags`: {tags}（可补充 1~2 个 `主题:<技术栈>` 标签）\n"
        f"   - `source_citations`: 相关源码/日志文件路径或提交哈希\n"
        f"   - `content`: 严格分为「问题现象与复现」「根因定位（事实）」「解决方法与验证」「适用边界/AI推断」四段。\n"
        f"3. 若产出或关联了修复脚本/截图/文档资产，调用 `register_asset` 或 `update_asset_metadata(add_tags=...)` 贴上同样的多维标签并填写来源文件地址。\n"
        f"4. 详细格式参见 `pmos://skills/tagging-and-writing`。"
    )
