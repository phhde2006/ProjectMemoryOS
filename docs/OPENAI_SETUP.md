# OpenAI 官方 API 接入与预算配置指南（OPENAI_SETUP）

`Project Memory OS` 通过统一 `AI Provider Gateway`（`app/ai_gateway/openai_provider.py`）调用 **OpenAI 官方 API**，用于结构化资产分类、技术摘要、知识抽取与向量嵌入等可选增强任务。

> **重要声明**：
> 1. **不假设订阅包含 API 额度**：ChatGPT Plus / Pro / Team 网页订阅与 OpenAI Platform API 计费体系完全独立；本系统**绝不**尝试复用或读取浏览器 Cookie / 登录态。
> 2. **未配置密钥不影响本地核心功能**：在未录入 OpenAI API Key 时，本地资产发现、SHA-256 去重、CAS 托管、中文全文检索、MCP 共享、桌面端管理与 3-2-1 加密备份均可正常离线运行。
> 3. **严禁本地 LLM 替代**：本系统按工程规范严格禁止部署或回退到本地 Ollama / llama.cpp 推理。

---

## 1. 当前模块状态说明

- **适配器、路由、Schema 校验与成本护栏**：`Verified`（已通过独立 Mock 单元测试、超时/限流重试测试与预算超限阻断测试）。
- **OpenAI 云端线上实连**：`Not yet configured` / `Blocked by external authorization`（待你显式录入本人 API Key 并授权小额 API 预算后生效）。

---

## 2. 获取 OpenAI 官方 API Key

1. 访问 [OpenAI Platform](https://platform.openai.com/) 并确认已在 **Billing** 中配置独立的 API 充值余额与硬消费上限。
2. 进入 **API Keys** 页面，点击 **Create new secret key**（建议命名为 `ProjectMemoryOS` 并限制至专用 Project）。
3. 复制生成的 `sk-...` 密钥（仅显示一次）。

---

## 3. 安全录入 API Key（Windows DPAPI）

**禁止**将 `sk-...` 写入 `config/ai_routing.yaml`、`config/settings.yaml` 或任何提交到 Git 的文件。

### 方式 A：通过桌面客户端录入（推荐）
1. 运行 `.\scripts\start.ps1 -Mode desktop`。
2. 在左侧菜单进入 **「AI 模型与预算」**。
3. 在 OpenAI 卡片中点击 **「配置 / 更新 API Key」**，输入密钥并确认；界面随后仅展示脱敏预览（如 `sk-***90ab`）。

### 方式 B：通过命令行交互加密写入 DPAPI
```powershell
.\.venv\Scripts\python.exe -c "
import getpass
from app.core.container import MemoryOSRuntime
key = getpass.getpass('请输入 OpenAI API Key: ')
with MemoryOSRuntime.from_root('.') as rt:
    rt.credentials.set_credential('openai', key)
    print('OpenAI 凭据状态:', rt.credentials.get_status('openai'))
"
```

### 方式 C：临时环境变量（仅当前终端会话有效）
```powershell
$env:OPENAI_API_KEY = "sk-你的OpenAI密钥"
```

---

## 4. 默认模型路由与预算保护（`config/ai_routing.yaml`）

默认保守配置如下（可根据需要在 `config/ai_routing.yaml` 中调整模型名称，但不写密钥）：

- **默认对话/分析模型**：`gpt-4.1-mini`（低成本、结构化 JSON 输出稳定）
- **默认向量模型**：`text-embedding-3-small`
- **默认适合路由给 OpenAI 的任务**：
  - `code_analysis`（代码结构与复用性分析）
  - `classification`（资产分类与标签归档）
  - `summarization`（技术资产摘要生成）
  - `knowledge_extraction`（跨项目经验与排障知识抽取）
  - `embedding`（文本语义嵌入）
- **强制成本安全护栏**：
  - **日支出上限**：`$2.00`
  - **月支出上限**：`$10.00`
  - **单任务 Token 上限**：`16,000 tokens`
  - **静默付费回退**：`allow_silent_paid_fallback: false`（一个 Provider 失败绝不悄悄切到更贵模型扣费）
  - **自动提高预算**：`allow_automatic_budget_increase: false`（仅允许你本人在桌面端或代码中显式调整）
  - **费用透明区分**：所有调用日志均明确区分 Provider 实报费用（`actual`）与本地单价估算费用（`estimated`）。

---

## 5. 数据脱敏与外发前检查

所有提交给 OpenAI 的文本在发出前均强制经过 `SensitiveContentScreener` 检查：
- 若命中私钥、API 密钥、凭据文件或被标记为 `sensitive_excluded` 的资产，系统会**直接拦截外发**并记录安全审计事件，绝不上传至云端 API。

---

## 6. 排查与状态确认

```powershell
# 查看脱敏后的凭据就绪状态与预算余额
.\scripts\start.ps1 -Mode doctor
```

若接口调用返回 401（密钥无效）、429（配额/限流）或预算超限错误，完整脱敏错误记录均可在桌面端 **「AI 模型与预算」→ 近期失败分析记录** 与 `logs/project_memory_os.jsonl` 中排查。
