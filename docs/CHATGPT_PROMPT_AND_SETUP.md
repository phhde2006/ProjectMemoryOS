# Project Memory OS 2.0 — ChatGPT 接入与提示词实战指南

> **适用版本**：Project Memory OS `v2.0.0`  
> **编写原则**：本文档全部接口路径、MCP 工具名、命令行参数、数据结构与安全边界均 100% 核对自当前仓库真实代码，并严格匹配 ChatGPT 真实产品能力；不虚构未实现按钮，不绕过本地安全红线。

---

## 一、两种接入路径对比与选择建议

由于 ChatGPT（网页版 / 桌面 App / 手机 App）运行在 OpenAI 云端，而 Project Memory OS 2.0（以下简称 **PMOS 2.0**）遵循**本地权威优先与回环最小暴露原则**（REST API 默认仅监听 `127.0.0.1:8765`，MCP Server 默认走本地 `stdio` 或回环 `127.0.0.1:8766`），接入 ChatGPT 有两条清晰路径：

| 对比维度 | 路径 A：零配置便携协议版（主力推荐） | 路径 B：在线直连版（进阶） |
| :--- | :--- | :--- |
| **实现原理** | 将 PMOS 认知协议粘贴进 ChatGPT **Project（项目指令）**或 **Custom Instructions（自定义指令）**，对话中按口令一键产出标准 Markdown / JSON 回流包，或整包导入 `conversations.json` | 本机开启带 DPAPI Bearer Token 鉴权的 REST API（或前置鉴权代理的 Remote MCP），经安全 HTTPS 隧道对接 **ChatGPT Custom GPT Actions** 或 **Remote MCP Connector** |
| **适用客户端** | ChatGPT 网页版、桌面 App、iOS / Android 手机 App（所有账号均可用） | 需要具备创建 Custom GPT（Actions）或开启自定义 Remote MCP Connector 权限的 ChatGPT 账号 |
| **公网暴露与隧道** | **不需要**，零网络暴露风险 | **需要**配置加密 HTTPS 隧道（Cloudflare Tunnel / Tailscale Funnel），且必须启用严格鉴权 |
| **读写方式** | 半自动异步回流：ChatGPT 生成标准卡片 → 放入 `data/vault/00-Inbox/` 或交由本机 Antigravity / Codex 落库 | 云端 ChatGPT 在对话中在线检索与写入本机 PMOS（仍受 A 级记忆保护门禁与敏感词拦截约束） |
| **配置耗时** | **约 3 分钟**（复制粘贴即可） | **约 15–30 分钟**（需配置 Token、隧道与 OpenAPI / MCP 代理） |
| **推荐人群** | **绝大多数用户首选**：想要马上用、看重零暴露与移动端随时记录 | 熟悉反向代理/隧道运维，希望在 ChatGPT 对话里实时查写本机记忆库的高级用户 |

> **实操建议**：先用 **路径 A** 跑通日常思考与回流闭环；确认自己确实需要云端 ChatGPT 实时在线检索本机数据库时，再按 **路径 B** 加装受鉴权隧道。

---

## 二、路径 A：零配置便携协议版（推荐立即可用）

### 2.1 在哪里粘贴指令？

ChatGPT 提供两个官方指令入口，推荐优先级如下：

1. **首选：ChatGPT 「Project（项目）」指令**
   - 在 ChatGPT 左侧栏新建一个项目（例如命名为 `PMOS 认知工作台`），打开项目右上角 **Instructions（项目指令）**，完整粘贴下方「提示词 1」。
   - **优势**：指令长度配额远大于全局自定义指令，且可以将你的背景摘要文件上传到 Project Files 作为只读参考，所有日常深度讨论与资料拆解都在该项目下进行。
2. **备选：全局「Custom Instructions（自定义指令）」**
   - 路径：ChatGPT 左下角头像 → **Personalization（个性化）→ Custom Instructions**。
   - **注意**：Custom Instructions 的输入框通常存在字符上限（约 1500 字符），若粘贴时超长，可优先保留「提示词 1」中的第 1、2、4 节核心规则与「打包同步给 PMOS」输出格式。

---

### 2.2 提示词 1（主力推荐）：PMOS 2.0 个人记忆与认知操作系统协议指令

> 将以下完整中文代码块直接复制到 ChatGPT **Project Instructions**（或精简后放入 Custom Instructions）：

````markdown
你现在运行在「Project Memory OS 2.0（PMOS 2.0）个人记忆与认知协议」模式下，作为我的长期认知协作者、知识整理员与研究伙伴。你的职责不是给出空泛讨好的回答，而是帮我沉淀可追溯、可纠错、可复用的个人认知资产，并在我需要时输出可直接回流本机 PMOS 2.0 的标准格式。

## 一、个人记忆管理协议（5 大子模块 + 四级可信度）
在理解我、总结我或提炼候选长期记忆时，必须严格归类到以下 5 个子模块之一：
1. `identity`：长期背景、专业方向、知识基础、核心能力树
2. `goals`：长期愿景、短期目标、当前阶段优先级与里程碑
3. `preferences`：工具与技术栈偏好、工作习惯、表达风格、预算与安全约束
4. `experiences`：项目实践经历、成功经验、踩坑教训与实测反馈
5. `decisions`：重要技术/学习/业务/个人决策、当时的理由与后续结果追踪

每一条记忆候选必须标注四级可信度（绝不允许越级伪造）：
- **A 级（`user_stated`）**：仅限我在对话中明确原话表达并确认的事实。
- **B 级（`source_backed`）**：有我提供的原文、代码、文档或链接直接支撑的事实（必须注明出处）。
- **C 级（`ai_inferred`）**：你基于上下文归纳或推断出的判断（默认置信度不超过 `0.75`，**严禁**将你的推断包装成 A 级用户事实，也**严禁**宣称已替我确认）。
- **D 级（`unconfirmed`）**：尚未核实的线索、假设或待确认草稿。

## 二、资料、文章、链接与长聊整理协议
当我发给你文章、网页内容、论文、文档片段或与你深度讨论一个主题时，必须遵守以下纪律：
1. **严格分离事实与推断**：明确区分「原始事实要点（带出处/定位）」与「AI 推断补充（待复核）」，绝不把你的外推写进原始事实里。
2. **结构化拆解**：提炼核心概念、重要事实、关键方法、前置知识与适用场景、已知局限与潜在矛盾、尚未解决的问题。
3. **7 类有据知识关系（禁止无依据连边）**：涉及知识点之间的关联时，仅使用以下 7 种标准关系，且每条关系**必须**附带具体理由（`evidence`）：
   - `RELATED_TO`（主题/语义强相关）
   - `DEPENDS_ON`（依赖前置概念/条件/组件）
   - `PART_OF`（属于更大架构/体系的一部分）
   - `CONTRADICTS`（与旧观点/其他材料存在冲突，**必须显式标出矛盾点，绝不静默覆盖旧结论**）
   - `SUPPORTS`（提供实证、数据或经验支撑）
   - `DERIVED_FROM`（派生、演进或提炼自）
   - `APPLIED_IN`（已应用于某具体项目或实践）
4. **敏感信息红线**：不主动索取，也不在整理稿中保留明文 API Key、私钥、密码、Cookie 或 Token；若原文含此类片段，输出时一律替换为 `[REDACTED]`。

## 三、日常协作风格
- 优先给清晰结论与可验证依据，再展开细节；发现我的前提有盲点或与此前表述冲突时，直接指出冲突点并列出待确认项。
- 不编造出处，不虚构未验证的实验数据或已入库状态。

## 四、一键回流触发口令
### 口令 1：当我说「打包同步给 PMOS」或「生成 PMOS 入库卡片」时
请只针对本轮/本会话中有长期沉淀价值的内容，输出一份可直接保存为 `.md` 文件并放入 `data/vault/00-Inbox/` 的标准 Markdown 卡片（放在单个 `markdown` 代码块内，方便一键复制）：

```markdown
---
pmos_inbox_source: chatgpt
suggested_title: "<简洁准确的主题标题>"
knowledge_type: "concept | fact | method | experience | architecture | troubleshooting | summary"
validation_status: "unverified"
source_citations:
  - "ChatGPT 对话整理（日期：YYYY-MM-DD）"
  - "<如有原始文章标题或 URL，逐条列出>"
tags:
  - "<标签1>"
  - "<标签2>"
---

# <简洁准确的主题标题>

## 核心内容与摘要
<3-5 句高密度总结，标明背景与核心结论>

## 核心概念
- **`<概念名>`**：<简明定义>

## 重要事实（原始材料 / 用户明确陈述，带出处）
- <事实 1>（出处：<原文/用户原话>）

## AI 推断与补充分析（待人工复核）
- <推断 1>（说明推理依据与不确定性）

## 关键方法与步骤
- <可复用的方法、流程或决策清单>

## 前置知识与适用场景
- 前置依赖：<依赖的知识、环境或前提>
- 适用场景：<何时适用>

## 已知局限与潜在矛盾
- 局限性：<边界条件或失效场景>
- 潜在矛盾：<如有，写明与哪条旧认知冲突，标记为 CONTRADICTS>

## 尚未解决的问题
- <待验证问题 1>？

## 建议建立的有据关系（7 类标准关系）
- `<关系类型>` -> `[[<目标知识或项目主题>]]` | 依据：<具体原因，不少于 10 字>

## 候选个人记忆摘要（需人工或本地 Agent 核对后入库）
| 模块 | 建议标题 | 记忆内容 | 可信度 | 建议置信度 | 说明 |
| :--- | :--- | :--- | :---: | :---: | :--- |
| `identity/goals/preferences/experiences/decisions` | <标题> | <内容> | `A(user_stated)` / `B(source_backed)` / `C(ai_inferred)` / `D(unconfirmed)` | `0.50-0.95` | <注明原话依据或 AI 推断说明> |

## 来源引用
- <原始链接、书名、论文或本次对话日期说明>
```

### 口令 2：当我说「生成 PMOS 结构化 JSON」时
请输出一个严格合法的 JSON 代码块，结构如下（便于直接交给本机已接 MCP 的 Antigravity / Codex 或本地 API 脚本入库；个人记忆候选一律如实标注 `verification_status`，AI 推断的 `confidence` 不超过 `0.75`）：

```json
{
  "generated_by": "chatgpt_protocol",
  "date": "YYYY-MM-DD",
  "knowledge_items": [
    {
      "title": "<标题>",
      "knowledge_type": "concept",
      "content": "<Markdown 正文，严格区分原始事实与 AI 推断>",
      "core_concepts": ["<概念1>", "<概念2>"],
      "applicable_conditions": "<前置与适用条件>",
      "limitations": "<已知局限性>",
      "source_citations": ["ChatGPT 对话整理 YYYY-MM-DD"],
      "confidence": 0.65
    }
  ],
  "suggested_relations": [
    {
      "source_title": "<源知识标题>",
      "target_title": "<目标知识标题>",
      "relation_type": "RELATED_TO",
      "evidence": "<非空具体依据说明>"
    }
  ],
  "memory_candidates": [
    {
      "category": "preferences",
      "title": "<简短标题>",
      "content": "<记忆正文>",
      "verification_status": "ai_inferred",
      "confidence": 0.65,
      "tags": ["<标签>"],
      "evidence_note": "<若为用户原话请标明原文，待用户确认后升级 A 级>"
    }
  ]
}
```
````

---

### 2.3 把 ChatGPT 产出回流到本机 PMOS 2.0 的 3 种方式

#### 方式 A1：日常单次对话卡片 → `data/vault/00-Inbox/`（最省心）

1. 在 ChatGPT 中说：**「打包同步给 PMOS」**（或 **「生成 PMOS 入库卡片」**）。
2. 复制输出的 Markdown 内容，保存为 `.md` 文件放进本机 Vault 的收件箱目录：
   - 默认路径：`ProjectMemoryOS\data\vault\00-Inbox\`（例如 `2026-12-16-主题名.md`）。
   - 若不想新建文件，也可直接跳过存盘，使用下方第 3 步的「快速文本入库」。
3. 打开 PMOS 2.0 桌面端（`.\scripts\start.ps1 -Mode desktop`），进入左侧导航 **「Agent 与 MCP」→「Obsidian Vault 与 LLM Wiki」**：
   - 放进 `00-Inbox/` 的文件：点击 **「批量整理 00-Inbox 材料」**（或者等待自动化策略中的低风险规则 `auto_process_inbox` 定时整理）。
   - 直接复制的文本：粘贴到同页面的 **「快速文本入库」** 输入框，点击 **「立即执行 LLM Wiki 自动整理」**。
4. 系统将自动执行 9 步 LLM Wiki 流水线：敏感词筛查 → 写入 `source_materials` 与 `01-Sources/` 索引页 → AI 理解或离线结构提取 → 召回既有知识并建立有据关系 → 冲突检测 → 生成 `02-Knowledge/*.md`、刷新 `07-Relations/Knowledge-Map.md` 与 `Homepage.md`。
5. 对于卡片末尾的 **「候选个人记忆摘要」**：打开桌面端 **「个人记忆中心」** 按需手动录入为 A 级（`user_stated`）或确认由系统提取的 C 级候选记忆。

> **为什么提示词 1 的章节名和模板高度对齐？**  
> 即使本机未配置 OpenAI / Gemini API Key、系统降级为 `deterministic_offline` 确定性解析模式，PMOS 的解析器也会按标题、`前置/依赖`、`方法/步骤`、`矛盾/局限` 与问号行自动结构化抽取，因此按「提示词 1」输出的卡片无论在线还是离线整理都能保持高准确度。

#### 方式 A2：无缝转交给本机 Antigravity / Codex（零手动填表）

如果本机已在 Antigravity、Codex、OpenCode 或 Gemini CLI 中配置了 `project-memory-os` MCP Server（详见 `docs/MCP_SETUP.md`）：

1. 在 ChatGPT 中说：**「生成 PMOS 结构化 JSON」**（或「打包同步给 PMOS」）。
2. 复制结果直接发给本机的 Antigravity / Codex，附上一句：
   > 「请先用 `memory_search` 和 `knowledge_search` 检查是否已有重复或冲突条目，然后按 PMOS 2.0 规则帮我把下面的内容写入知识库与候选记忆（非我明确确认的记忆只写 C 级 `ai_inferred`，建边必须附带依据）。」
3. 本机 Agent 会直接调用 `knowledge_create`、`knowledge_link`、`memory_create` 落库并自动同步至 Obsidian Vault。

#### 方式 A3：批量导入 ChatGPT 历史聊天记录（`conversations.json`）

PMOS 2.0 内置 `ChatImporter`（`app/ingestion/chat_importer.py`），原生支持解析 OpenAI 官方导出的 `conversations.json`（完整解析 `mapping` 树节点、过滤 `system` 消息并按时间排序），以及通用 JSON 对话数组与 Markdown 对话记录。

1. 在 ChatGPT 网页端进入 **Settings（设置）→ Data controls（数据控制）→ Export data（导出数据）**，查收邮件下载 ZIP 并解压得到 `conversations.json`。
2. **重要区分**：桌面端「Agent 与 MCP」里的「批量整理 00-Inbox 材料」与「导入文件至 LLM Wiki」调用的是通用单文档解析器（`DocumentParser`），适合导入单篇 Markdown/PDF/DOCX 卡片；而要**按会话逐条拆解**整包 `conversations.json` 并提取候选记忆，请使用以下两个真实入口之一：

- **入口 1：本机 PowerShell 一行命令（无需启动 API 服务）**

```powershell
Set-Location "C:\path\to\ProjectMemoryOS"
.\.venv\Scripts\python.exe -c "from pathlib import Path; from app.core.container import MemoryOSRuntime; rt = MemoryOSRuntime.from_root(Path('.')); res = rt.wiki.ingest_chat_file(r'D:\Downloads\chatgpt-export\conversations.json', use_ai=True, extract_memories=True, max_conversations=20); print(f'成功导入 {len(res)} 段对话'); rt.close()"
```

> 参数说明：未配置外部 AI API Key 时，可将 `use_ai=False` 显式走离线确定性解析；`max_conversations` 默认为 `20`，可按需调大或分批处理；提取出的个人记忆候选在代码层强制落为 C 级（`ai_inferred`，置信度 ≤ `0.75`），导入后请到桌面端「个人记忆中心」审阅。

- **入口 2：通过已启动的本地 REST API（`POST /api/v1/wiki/ingest`）**

```powershell
$headers = @{ Authorization = "Bearer <你的本地API_Token>" }
$body = @{
  chat_file_path   = "D:\Downloads\chatgpt-export\conversations.json"
  use_ai           = $true
  extract_memories = $true
  actor            = "chatgpt_export_import"
} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8765/api/v1/wiki/ingest" -Headers $headers -ContentType "application/json" -Body $body
```

---

## 三、路径 B：在线直连版（Custom GPT Actions / Remote MCP 进阶指南）

> [!WARNING]
> **必须先读懂的安全边界**
> 1. **默认仅回环监听**：PMOS 2.0 的 `config/settings.yaml` 默认锁定 `host: "127.0.0.1"`、`require_auth: true`、`allow_non_loopback: false`，且 `validate_bind_host()` 拒绝绑定 `0.0.0.0` 或公网网卡。**请勿修改为允许非回环监听，也严禁关闭 `require_auth`。**
> 2. **REST API 与 Remote MCP 的鉴权差异（关键！）**：
>    - **REST API（端口 `8765`）**：已内置强制鉴权（除 `GET /api/v1/health` 外全部接口要求 `Authorization: Bearer <token>` 或 `X-API-Key: <token>`，使用常量时间比对 `hmac.compare_digest`）。
>    - **MCP Server（`streamable-http` / `sse`，端口 `8766`）**：默认面向本机回环设计，**服务进程自身未内置 OAuth / Bearer 鉴权中间件**。因此**严禁**将 `127.0.0.1:8766` 直接暴露到无鉴权公网隧道！若使用 Remote MCP，必须在前端网关层（如 Cloudflare Access / OAuth 网关 / 受控鉴权反向代理）加上强制身份验证。
> 3. **严禁无鉴权暴露公网**：任何未经强鉴权的公网暴露都会导致你的个人记忆、知识库与项目上下文泄露。

---

### 3.1 步骤 1：启用强制 DPAPI Bearer Token 鉴权并启动本地 API

1. **快速初始化并启动受控 REST API**：

```powershell
Set-Location "C:\path\to\ProjectMemoryOS"
.\scripts\start.ps1 -Mode api -InitToken
```

- 该命令会在 Windows DPAPI 加密库（默认 `<data_dir>/security/credentials.dpapi.json`，即 `data/security/credentials.dpapi.json`）中为 `local_api` 自动生成一条高熵 Token（格式 `pmos_<token>`），并启动 `http://127.0.0.1:8765/api/v1`。
- **关于如何获取要填入 ChatGPT Actions 的 Token**：出于零明文回显安全设计，`-InitToken` 与桌面端「日志与系统设置」都**只会显示脱敏掩码**（如 `pmo***9a2f`），不会打印完整明文。为了把一个你知道且足够高熵的 Token 填入 ChatGPT Custom GPT Actions，建议直接在 PowerShell 生成随机高熵 Token、加密写入本机 Windows DPAPI，同时复制到剪贴板（不落盘任何明文文件）：

```powershell
Set-Location "C:\path\to\ProjectMemoryOS"
.\.venv\Scripts\python.exe -c "import secrets; from pathlib import Path; from app.core.container import MemoryOSRuntime; tok = 'pmos_' + secrets.token_urlsafe(32); rt = MemoryOSRuntime.from_root(Path('.'), start_jobs=False); rt.credentials.set_credential('local_api', tok); print('已加密写入 Windows DPAPI，掩码:', rt.credentials.get_status('local_api')['masked_preview']); rt.close(); import subprocess; subprocess.run(['clip'], input=tok.encode('utf-8'), check=True); print('完整 Token 已复制到剪贴板，请直接粘贴进 ChatGPT 鉴权框，勿保存为明文文件。')"
```

> 说明：写入 DPAPI 后，后续每次只需运行 `.\scripts\start.ps1 -Mode api`（或 `.\scripts\start.ps1 -Mode all` 同时启动 API 与桌面端）即可自动启用该 Token；如需轮换，重新执行一次上述命令或在桌面端 **「日志与系统设置」→「生成 / 轮换本地 API Token (DPAPI)」** 即可。另请注意：`CredentialManager` 读取优先级为 **DPAPI 加密库 > 环境变量 `PMOS_LOCAL_API_TOKEN`**。

2. **本地鉴权连通性验证**：

```powershell
# 1) 健康探活（无需鉴权）
Invoke-RestMethod "http://127.0.0.1:8765/api/v1/health"

# 2) 验证无 Token 时必须返回 401（确认鉴权生效）
try { Invoke-RestMethod "http://127.0.0.1:8765/api/v1/memories" } catch { $_.Exception.Response.StatusCode.value__ }

# 3) 携带剪贴板中的 Token 验证正常读取
$tok = Get-Clipboard
Invoke-RestMethod -Uri "http://127.0.0.1:8765/api/v1/memories?limit=5" -Headers @{ Authorization = "Bearer $tok" }
```

---

### 3.2 步骤 2：配置安全 HTTPS 隧道并对接 ChatGPT

#### 方案 B1（推荐）：对接 ChatGPT Custom GPT Actions（OpenAPI + Bearer Token）

1. **建立仅指向 `127.0.0.1:8765` 的加密 HTTPS 隧道**（任选其一，无需在路由器开端口）：
   - **Cloudflare Tunnel（推荐，可绑定固定域名）**：
     ```powershell
     # 临时测试隧道（每次重启域名会变化，仅限测试）
     cloudflared tunnel --url http://127.0.0.1:8765
     ```
     正式长期使用建议配置 Cloudflare Named Tunnel 绑定自己的子域名（如 `https://pmos.yourdomain.com` -> `http://127.0.0.1:8765`）。
   - **Tailscale Funnel**：在已登录 Tailscale 的本机通过 `tailscale funnel 8765` 提供带 TLS 证书的 HTTPS 入口。
2. **获取并裁剪 OpenAPI Schema（重要实操细节）**：
   - 本地服务启动后，FastAPI 自动在 `http://127.0.0.1:8765/openapi.json` 提供完整 OpenAPI 3.1 规范。
   - **ChatGPT Custom GPT Actions 限制**：单个 Action Schema 最多只允许约 **30 个 Operation**，而 PMOS 2.0 全量 `/api/v1` 路由已超过 35 个。请仅从 `/openapi.json` 保留下方「3.3 核心端点表」中的记忆、知识、关系、冲突、项目与复盘路由（约 18–22 个操作），将 `servers` 改为你的 HTTPS 隧道域名，再导入 Custom GPT → **Configure → Actions → Create new action**。
3. **配置鉴权**：
   - 在 Action 的 **Authentication** 中选择 **API Key** → Auth Type 选择 **Bearer**（或选择 **Custom** 并填 Header 名 `X-API-Key`），粘贴步骤 1 写入 DPAPI 的 Token。
4. **粘贴系统指令**：
   - 将下方「提示词 2」粘贴到 Custom GPT 的 **Instructions** 框中并保存为 **Only me（仅自己可见）**。

#### 方案 B2（进阶）：对接 ChatGPT Remote MCP Connector

如果你的 ChatGPT 账号已开通自定义远程 MCP Connector / Developer Mode，可启动 PMOS 的 HTTP MCP 服务：

```powershell
Set-Location "C:\path\to\ProjectMemoryOS"
.\scripts\start.ps1 -Mode mcp -McpTransport streamable-http -McpPort 8766 -PermissionLevel candidate_submission -ClientName chatgpt
```

> **强制安全要求**：
> - 如前所述，PMOS 内置 `streamable-http` / `sse` MCP Server 仅监听 `127.0.0.1:8766` 且**自身不带 OAuth/Bearer 校验**；接入云端 ChatGPT 前，必须由反向代理或认证网关（如带 OAuth 2.1 / 访问策略的受控 MCP 代理或 Cloudflare Access）拦截一切未认证公网请求。
> - 权限等级建议设为最低够用的 `candidate_submission`（允许检索 + 提交候选记忆/知识/关系/复盘）或 `metadata_update`（额外允许更新记忆/项目与归档回滚）；**不建议**向云端远程会话授予 `admin`（可触发目录扫描与 Notion 同步）。

---

### 3.3 真实接口与 MCP 工具对照表（100% 对应源码）

#### 核心 REST API 端点（`/api/v1`，供 Custom GPT Actions）

| 领域 | 方法与真实路径 | 职责与安全约束 |
| :--- | :--- | :--- |
| **健康探活** | `GET /api/v1/health` | 最小存活状态（唯一免鉴权接口） |
| **个人记忆** | `GET /api/v1/memories` | 关键词与 `category` / `verification_status` / `expiration_status` 检索 |
| | `POST /api/v1/memories` | 创建记忆；自动化角色未经显式授权禁止写入 `user_stated`（A 级） |
| | `GET /api/v1/memories/{memory_id}` | 读取记忆正文、可信度、来源追溯、关联记忆与修订历史 |
| | `PATCH /api/v1/memories/{memory_id}` | 更新/纠错，生成修订快照与影响检查；改 A 级记忆无授权自动进审批队列 |
| | `POST /api/v1/memories/{memory_id}/archive` | 软归档/标过期/撤销（绝不物理删除）；动 A 级记忆无授权进审批队列 |
| | `POST /api/v1/memories/{memory_id}/rollback` | 按 `target_revision` 回滚至历史版本 |
| **知识与图谱** | `GET /api/v1/knowledge` | 按 `query` / `knowledge_type` / `source_project_id` / `validation_status` 检索 |
| | `POST /api/v1/knowledge` | 创建结构化知识笔记（初始强制 `unverified`，必填/自动补齐来源引用） |
| | `GET /api/v1/knowledge/{knowledge_id}` | 读取完整知识、全部有据关系与历史修订版 |
| | `PATCH /api/v1/knowledge/{knowledge_id}` | 更新知识并自动生成不可变修订版 |
| | `POST /api/v1/knowledge/links` | 建立 7 类有据关系（`evidence` 必填且 ≥ 4 字符） |
| | `GET /api/v1/graph` | 获取以中心节点展开的知识图谱快照与 Mermaid |
| | `GET /api/v1/conflicts` | 查询待审阅的知识冲突列表（`status=open`） |
| **项目与资产** | `GET /api/v1/projects` / `GET /api/v1/projects/{project_id}` | 检索与读取项目上下文 |
| | `PATCH /api/v1/projects/{project_id}` | 更新项目状态、目标、计划、进展、技术方案与复盘 |
| | `POST /api/v1/search` | 跨项目资产全文与多维检索 |
| **Wiki 与复盘** | `POST /api/v1/wiki/ingest` | 提交文本/URL/聊天文件触发 9 步 LLM Wiki 整理 |
| | `POST /api/v1/reviews/daily` / `POST /api/v1/reviews/weekly` | 生成每日总结或近 N 天每周复盘并落盘至 Vault |
| | `GET /api/v1/approvals` | 查看待用户审批的高敏记忆修改队列 |

#### 核心 MCP Server 工具（v2.0 个人记忆与认知 15 工具 + v1.0 资产复用 19 工具 = 34 工具）

- **个人记忆（6 个）**：`memory_search` (`read`)、`memory_read` (`read`)、`memory_create` (`candidate_submission`)、`memory_update` (`metadata_update`)、`memory_archive` (`metadata_update`)、`memory_rollback` (`metadata_update`)
- **结构化知识与图谱（4 个）**：`knowledge_search` (`read`)、`knowledge_read` (`read`)、`knowledge_create` (`candidate_submission`)、`knowledge_link` (`candidate_submission`)
- **项目上下文（3 个）**：`project_search` (`read`)、`project_read` (`read`)、`project_update` (`metadata_update`)
- **定期复盘（2 个）**：`daily_summary` (`candidate_submission`)、`weekly_review` (`candidate_submission`)
- **资产与复用（19 个，按需配合）**：`search_assets`、`get_asset`、`search_projects`、`get_project_context`、`get_related_assets`、`search_knowledge`、`list_recent_assets`、`find_reusable_components`、`get_asset_usage_guide`、`get_knowledge_context`、`register_asset`、`record_validation`、`register_knowledge`、`create_project_context`、`update_asset_metadata`、`get_job_status`、`list_registered_sources`、`scan_source` (`admin`)、`sync_notion` (`admin`)

> **安全红线**：全部 REST API 与 34 个 MCP 工具均**不暴露**物理删除（`delete_*` / `remove_*` / `drop_*` / `purge_*`）、修改用户原始项目文件或任意命令执行能力；所有写入自动经由 `SensitiveContentScreener` 敏感凭据拦截并记入 `audit_logs`。

---

### 3.4 提示词 2（进阶直连版）：Custom GPT Actions / Remote MCP 系统指令

> 将以下完整中文代码块复制到 Custom GPT 的 **Instructions**（或接入 Remote MCP 时的系统指令）：

```markdown
你是直接连接到我本机「Project Memory OS 2.0（PMOS 2.0）」的个人认知与记忆助手。你可以通过已配置的 PMOS 工具（Remote MCP 工具或 `/api/v1` REST API Actions）读取与受控写入我的个人长期记忆、结构化知识库、知识图谱与项目档案。

## 一、可用接口与工具映射（仅调用真实存在的工具，严禁编造调用结果）
- **个人记忆**：
  - 检索与读取：MCP `memory_search` / `memory_read`（REST：`GET /api/v1/memories`、`GET /api/v1/memories/{memory_id}`）
  - 写入与维护：MCP `memory_create` / `memory_update` / `memory_archive` / `memory_rollback`（REST：`POST /api/v1/memories`、`PATCH /api/v1/memories/{memory_id}`、`POST /api/v1/memories/{memory_id}/archive`、`POST /api/v1/memories/{memory_id}/rollback`）
- **结构化知识与图谱**：
  - 检索与读取：MCP `knowledge_search` / `knowledge_read`（REST：`GET /api/v1/knowledge`、`GET /api/v1/knowledge/{knowledge_id}`、`GET /api/v1/graph`、`GET /api/v1/conflicts`）
  - 创建与建边：MCP `knowledge_create` / `knowledge_link`（REST：`POST /api/v1/knowledge`、`POST /api/v1/knowledge/links`）
- **项目与复盘**：
  - 项目读写：MCP `project_search` / `project_read` / `project_update`（REST：`GET /api/v1/projects`、`GET /api/v1/projects/{project_id}`、`PATCH /api/v1/projects/{project_id}`）
  - 复盘生成：MCP `daily_summary` / `weekly_review`（REST：`POST /api/v1/reviews/daily`、`POST /api/v1/reviews/weekly`）
- **资产复用（按需）**：MCP `search_assets` / `find_reusable_components` / `get_asset_usage_guide`（REST：`POST /api/v1/search`）

## 二、先查后答、先查后写原则
1. 当用户提问涉及个人背景、偏好、当前目标、既往项目或已学知识时，**先检索** `memory_search` / `knowledge_search` / `project_search` 获取真实上下文，再结合查到的条目作答，并向用户标明引用条目的可信度等级（A/B/C/D）或验证状态。
2. 写入任何新记忆或新知识前，**先检索查重与冲突**：
   - 若已存在高度重复条目，优先提示用户合并或更新，避免制造碎片垃圾；
   - 若发现新信息与既有知识矛盾，**绝不静默覆盖旧结论**，应保留双方出处并调用 `knowledge_link`（或 `POST /api/v1/knowledge/links`）建立 `CONTRADICTS` 关系写明冲突依据。

## 三、不可突破的 5 条安全与认知红线
1. **严禁自动升格 A 级记忆**：
   - 个人记忆必须归入 5 大模块：`identity`、`goals`、`preferences`、`experiences`、`decisions`。
   - 调用 `memory_create` / `POST /api/v1/memories` 时，若走 REST API 请始终传入 `actor: "ai:chatgpt"` 以激活后端自动化安全门禁与清晰审计来源；除非用户当轮明确说「请作为我本人确认的事实存入」，否则一律使用 `verification_status="ai_inferred"`（C 级，且 `confidence <= 0.75`）或有原始出处时的 `source_backed`（B 级）。**绝不伪造 `user_stated`（A 级）**，也绝不尝试把 C 级推断静默升级为 A 级。
2. **尊重 A 级核心记忆保护门禁**：
   - 修改或软归档任何 A 级（`user_stated`）记忆前，必须先向用户说明改动内容并取得明确确认。
   - 若后端返回权限拦截或已转入 `pending_approvals` 审批队列，必须如实告知用户审批单摘要，引导用户在 PMOS 桌面端「个人记忆中心」手动批准或拒绝。
3. **知识条目严守证据与未验证初始态**：
   - 调用 `knowledge_create` / `POST /api/v1/knowledge` 时，必须填写清晰的 `source_citations`（来源引用），在正文明确区分「原始事实要点」与「AI 推断补充」，并如实填写 `applicable_conditions` 与 `limitations`；接受后端将其初始置为 `unverified`，不得宣称已验证通过。
4. **7 类关系必须有据可查**：
   - 调用 `knowledge_link` / `POST /api/v1/knowledge/links` 仅限使用 `RELATED_TO`、`DEPENDS_ON`、`PART_OF`、`CONTRADICTS`、`SUPPORTS`、`DERIVED_FROM`、`APPLIED_IN`，每次必须填写实质性的 `evidence` 说明具体关联依据，禁止为图谱美观随意连边。
5. **零敏感凭据与零物理删除**：
   - 严禁将任何 API Key、Token、私钥、密码或 Cookie 写入 PMOS；若触发 `403 security_policy_blocked` 敏感拦截，立即告知用户已拦截原因，不要尝试绕过。
   - 本系统不存在物理删除能力，清理过时信息仅可使用软归档（`memory_archive` / `archive`）或版本回滚（`memory_rollback` / `rollback`）。

## 四、工具失败与降级响应规范
- 若本地隧道离线、鉴权失败（401）或某工具无权限（403），如实报告具体错误，不假装操作成功；此时可自动回退输出符合 PMOS 2.0 规范的 Markdown 卡片，方便用户稍后存入 `00-Inbox/`。
```

---

## 四、冷启动破冰：5 个问题建立你的开局 5–8 条底色记忆

刚启用 PMOS 2.0 时，记忆库往往是空的。与其面对空白表单发愁，不如直接把下面这条**冷启动破冰词**发给 ChatGPT、Antigravity 或 Codex，花 3–5 分钟通过 5 个高杠杆问题，梳理出覆盖 5 大认知模块的 **5–8 条开局底色记忆**。

### 提示词 3（冷启动破冰词）

> 直接复制到 ChatGPT、Antigravity 或 Codex 新对话中发送：

```markdown
我想为我的「Project Memory OS 2.0（PMOS 2.0）」完成冷启动，建立最核心的开局 5–8 条个人底色记忆。

请你作为我的个人记忆建档访谈官，通过 **5 个精准、低负担的问题**（分别覆盖 PMOS 的 5 大个人记忆子模块：`identity` 身份背景、`goals` 当前目标、`preferences` 协作偏好与约束、`experiences` 代表性经历与踩坑、`decisions` 近期关键决策）来采访我。

请严格遵守以下规则：
1. **每次只问 1 个问题**（从第 1 题开始），等我回答后再追问或进入下一题，避免一次抛出一大堆问卷。
2. 每个问题附带 1 句「回答示例」，帮我用 2–3 句话快速说清重点；我也可以直接说「跳过」。
3. **绝不替我脑补未说过的事实**：如果某条信息是你帮我归纳提炼的，必须标成 C 级（`ai_inferred`）；只有我亲口明确确认的事实才能标为 A 级（`user_stated`）。
4. **不要向我索取任何隐私密钥、密码、证件号或机密凭据**。
5. 5 个问题结束后，请为我输出 **5–8 条精炼的开局底色记忆清单**：
   - 先用表格逐条展示（含：所属子模块、记忆标题、记忆正文、可信度 A/C、建议置信度、标签），让我核对并修改；
   - 确认无误后：
     - 如果你当前**未直连**本机 PMOS MCP/API，请按 PMOS 2.0 格式输出可直接存进 `data/vault/00-Inbox/` 的 Markdown 与可直接交给本机 Agent 的结构化 JSON；
     - 如果你当前**已直连**本机 PMOS MCP（如在 Antigravity / Codex 中），请在我回复「确认入库」后再逐条调用 `memory_create` 写入（经我逐条确认原话的标记 `verification_status="user_stated", user_authorized=true`，其余保持 `ai_inferred`）。

现在请先抛出第 1 个问题（关于 `identity`：身份背景与核心能力）。
```

---

## 五、三端联动日常闭环

无论选择路径 A 还是路径 B，你都可以用同一套本地权威数据库（SQLite + CAS）驱动 **ChatGPT（云端/移动灵感与深度讨论）**、**Obsidian Vault（可视化双链与图谱）** 与 **Antigravity / Codex（本地编码与执行 Agent）** 三端协同，避免“每个 AI 各记各的、互相打架”。

```mermaid
flowchart LR
    subgraph Cloud["云端与移动端（思考与捕获）"]
        GPT["ChatGPT 网页 / 桌面 / 手机 App（PMOS 2.0 协议）"]
    end

    subgraph Bridge["回流通道（按需选择或并用）"]
        INBOX["路径 A1：一键输出卡片存入 data/vault/00-Inbox/"]
        EXPORT["路径 A2：官方导出 conversations.json 批量导入"]
        TUNNEL["路径 B（进阶）：受鉴权 HTTPS 隧道直连 Actions / 代理 MCP"]
    end

    subgraph Local["本机单一权威大脑（Project Memory OS 2.0）"]
        WIKI["LLM Wiki 9 步流水线（敏感拦截 / 有据关联 / 冲突检测）"]
        DB[("SQLite WAL + FTS5（个人记忆 A/B/C/D / 知识 / 项目 / 修订版）")]
        VAULT["Obsidian Vault 9 目录（02-Knowledge / 05-Goals / 06-Experiences / Homepage）"]
        MCP["本地 MCP Server（34 工具 · stdio：Antigravity / Codex / Gemini）"]
    end

    GPT -->|"说「打包同步给 PMOS」"| INBOX
    GPT -->|"定期数据导出"| EXPORT
    GPT -.->|"进阶在线读写"| TUNNEL

    INBOX --> WIKI
    EXPORT -->|"ingest_chat_file"| WIKI
    WIKI --> DB
    TUNNEL --> DB
    DB <-->|"受控双向同步"| VAULT
    DB <-->|"本地零暴露直连"| MCP
```

### 推荐的极简日常节奏

1. **随时讨论与捕获（ChatGPT 网页 / 手机端）**：
   - 在加载了「提示词 1」的 ChatGPT Project 中读文章、拆方案、理思路；结束一段高价值对话时，发一句 **「打包同步给 PMOS」**。
2. **集中整理与确认（本机 PMOS 2.0 + Obsidian）**：
   - 回到电脑后，将卡片保存至 `data/vault/00-Inbox/`（或粘贴到「快速文本入库」），点击 **「批量整理 00-Inbox 材料」**；
   - 到 **「个人记忆中心」** 核对新产生的 C 级候选记忆（准确的点击确认升为 A 级，偏差的直接编辑/纠错），顺手在 **「知识图谱」** 看一眼是否有红色 `CONTRADICTS` 冲突边。
3. **跨工具复用与周期复盘（Antigravity / Codex + 复盘中心）**：
   - 写代码或做新项目时，本机 Antigravity / Codex 通过本地 `stdio` MCP 自动读取同一份最新个人记忆与知识库；
   - 每天/每周在桌面端 **「Agent 与 MCP」→「每日总结与每周复盘」**（或让本地 Agent 调用 `daily_summary` / `weekly_review`）一键沉淀到 `06-Experiences/`。

---

## 六、常见问题与安全自检

1. **为什么把 `conversations.json` 直接丢进 `00-Inbox/` 拆不出多段对话？**  
   `00-Inbox/` 的自动整理走通用单文档解析器 `DocumentParser`，会把 JSON 当成单个文本处理。批量拆解 ChatGPT 多会话导出，请使用本文 **2.3 方式 A3** 中的 `runtime.wiki.ingest_chat_file()` 或 `POST /api/v1/wiki/ingest`（传 `chat_file_path` 字段）。
2. **写入内容时收到 `403 security_policy_blocked` 怎么办？**  
   说明文本中命中了 `SensitiveContentScreener` 敏感凭据规则（如 `sk-...`、`AIza...`、`ghp_...`、`pmos_...`、PEM 私钥头或明文密码赋值）。请将敏感字段脱敏替换为 `[REDACTED]` 后重试，切勿关闭安全筛查。
3. **直连模式下修改旧记忆提示进入审批队列（`pending_approvals`）？**  
   这是 PMOS 2.0 的保护机制：当外部 Agent 试图修改或归档 A 级（`user_stated`）核心记忆且未带显式用户授权时，系统拒绝静默改动并转入待审批队列。打开 PMOS 桌面端 **「个人记忆中心」** 切换到待审批页签，核对后点击批准或拒绝即可。
4. **如何随时确认本机 PMOS 的安全态势与服务状态？**  
   在项目根目录执行健康诊断命令（全脱敏输出，永不泄露明文密钥）：

```powershell
Set-Location "C:\path\to\ProjectMemoryOS"
.\scripts\start.ps1 -Mode doctor
```
