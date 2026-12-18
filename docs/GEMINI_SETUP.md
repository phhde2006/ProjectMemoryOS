# Google Gemini 官方 API 接入与配置指南（GEMINI_SETUP）

`Project Memory OS` 通过统一 `AI Provider Gateway`（`app/ai_gateway/gemini_provider.py`）接入 **Google Gemini 官方 REST API**，特别适用于多模态视觉资产理解（PNG / SVG / 海报 / 立绘 / 3D 渲染图）、长文档分析与视频关键帧总结等任务。

> **重要声明**：
> 1. **不假设订阅包含 API 额度**：Google AI Pro / Gemini Advanced 网页端订阅与 Gemini Developer API 计费通道彼此独立；本系统**绝不**尝试读取浏览器 Cookie 或非官方网页接口。
> 2. **按需增量启用**：不配置 Gemini API Key 不影响任何本地资产索引、中文检索、桌面预览或加密备份功能。

---

## 1. 当前模块状态说明

- **适配器、结构化输出校验、重试与预算控费**：`Verified`（已通过独立 Mock 单元测试、畸形 JSON 拒绝测试与断网/5xx 有界退避重试验证）。
- **Gemini 云端线上实连**：`Not yet configured` / `Blocked by external authorization`（待你显式录入本人 Google AI Studio API Key 后启用）。

---

## 2. 获取 Gemini 官方 API Key

1. 访问 [Google AI Studio](https://aistudio.google.com/apikey)。
2. 选择或创建一个 Google Cloud 项目，点击 **Create API key**。
3. 复制生成的 `AIza...` 密钥，并在 Google Cloud Billing 中设置你期望的预算提醒。

---

## 3. 安全录入 API Key（Windows DPAPI）

严禁将 `AIza...` 写入 YAML、数据库或 Git 仓库。

### 方式 A：通过桌面客户端录入（推荐）
1. 启动桌面端：`.\scripts\start.ps1 -Mode desktop`
2. 打开 **「AI 模型与预算」** 视图。
3. 在 Gemini 卡片点击 **「配置 / 更新 API Key」**，录入密钥并保存（Windows DPAPI 加密落盘，界面仅显示 `AIz***xxxx` 掩码）。

### 方式 B：通过命令行交互加密写入 DPAPI
```powershell
.\.venv\Scripts\python.exe -c "
import getpass
from app.core.container import MemoryOSRuntime
key = getpass.getpass('请输入 Gemini API Key: ')
with MemoryOSRuntime.from_root('.') as rt:
    rt.credentials.set_credential('gemini', key)
    print('Gemini 凭据状态:', rt.credentials.get_status('gemini'))
"
```

### 方式 C：临时环境变量（仅当前终端会话有效）
```powershell
$env:GEMINI_API_KEY = "AIza你的Gemini密钥"
```

---

## 4. 默认模型路由与预算共享策略（`config/ai_routing.yaml`）

- **默认多模态/长文本模型**：`gemini-2.5-flash`（兼顾速度、长上下文与低单价）
- **默认嵌入模型**：`text-embedding-004`
- **默认优先路由给 Gemini 的任务类型**：
  - `multimodal_vision`（图片、海报、立绘、3D 渲染图视觉打标与中文描述生成）
  - `long_document_analysis`（长篇 PPT / Markdown / 技术规格文档总结）
  - `video_summary`（关键帧/字幕辅助摘要）
- **跨 Provider 统一预算池**：
  - OpenAI 与 Gemini 共享全局日预算（默认 `$2.00`）与月预算（默认 `$10.00`），同时在 `ai_usage_logs` 中按 Provider 分项统计真实/估算消耗；
  - 达到任一上限时自动触发 `BudgetExceededError` 暂停后续 AI 任务，绝不自动提额或静默切换收费回退通道。

---

## 5. 网络代理与常见错误排查

- **连接超时 / 无法访问 `generativelanguage.googleapis.com`**：在中国大陆网络环境下，请确认终端已正确配置系统代理（如 `HTTPS_PROXY`），`httpx` 会自动遵循标准环境变量；重试管理器会对短暂超时/503 执行有界指数退避并记录失败明细，绝不会导致主程序崩溃。
- **400 / 403 错误**：确认该 API Key 已启用 `Generative Language API` 且未受地区/项目限制。
- **确认当前配置状态**：执行 `.\scripts\start.ps1 -Mode doctor`，核对 `gemini` 槽位是否显示为已配置掩码。
