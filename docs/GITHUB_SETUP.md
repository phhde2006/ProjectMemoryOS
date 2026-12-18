# GitHub 只读集成配置指南（GITHUB_SETUP）

`Project Memory OS` 支持通过官方 GitHub REST API 对你的代码仓库进行**只读、分层选择性分析**，将高价值可复用工程沉淀到统一检索库中。

> **安全红线**：系统绝不克隆并自动执行未知仓库代码；外部拉取的参考仓库会被显式标记为 `external_reference`，与你本人原创项目清晰隔离。

---

## 1. 当前模块状态说明

- **实现与测试状态**：`Verified`（已通过 Mock GitHub REST API 完整验证分层元数据拉取、README/关键目录分析与增量同步）。
- **线上实连状态**：`Not yet configured` / `Blocked by external authorization`（需你本人创建并录入最小只读权限 Token 后启用真实同步）。

---

## 2. 创建最小权限只读 Token（Fine-grained PAT）

1. 登录 GitHub → 点击右上角头像 → **Settings** → 左侧最下方 **Developer settings**。
2. 进入 **Personal access tokens** → **Fine-grained tokens** → **Generate new token**。
3. 填写名称（如 `ProjectMemoryOS-ReadOnly`），设置合理的有效期（建议 90 天）。
4. **Repository access**：按需选择 `Only select repositories`（推荐，仅勾选你希望索引的仓库）或 `All repositories`。
5. **Repository permissions（严格最小只读权限）**：
   - **Metadata**：`Read-only`（必选）
   - **Contents**：`Read-only`（必选，用于读取 README、项目清单与核心结构）
   - 其余所有写权限（Actions / Administration / Commit statuses / Pull requests / Workflows 等）均保持 **No access**。
6. 生成后复制 `github_pat_...` 开头的 Token（页面关闭后不可再次查看）。

---

## 3. 安全录入凭据（Windows DPAPI）

严禁将 Token 写入 `config/sources.yaml`、`settings.yaml` 或任何 Git 跟踪文件。请通过以下任一方式加密录入：

### 方式 A：通过桌面客户端录入（推荐）
1. 启动桌面端：`.\scripts\start.ps1 -Mode desktop`
2. 切换到左侧导航 **「AI 模型与预算」** 或 **「数据源与 GitHub」** 视图；
3. 在凭据配置区选择 `github`，粘贴 Token 并保存（后台自动经 Windows DPAPI 加密写入 `<data_dir>/security/credentials.dpapi.json`）。

### 方式 B：通过安全临时环境变量（仅当前终端会话有效）
```powershell
$env:PMOS_GITHUB_TOKEN = "github_pat_你的只读Token"
```

### 方式 C：通过 Python DPAPI 接口一次性加密写入
```powershell
.\.venv\Scripts\python.exe -c "
import getpass
from app.core.container import MemoryOSRuntime
token = getpass.getpass('请输入 GitHub 只读 Token: ')
with MemoryOSRuntime.from_root('.') as rt:
    rt.credentials.set_credential('github', token)
    print('已加密保存:', rt.credentials.get_status('github'))
"
```

---

## 4. 三层选择性仓库分析策略

为节省 API 配额与本地磁盘空间，`app/github/client.py` 采用分级按需分析，避免盲目整仓下载：

| 分析层级 | 拉取内容 | 默认行为 |
| :--- | :--- | :--- |
| **Level 1（元数据层）** | 仓库名称、描述、主语言、Topic 标签、默认分支、最近更新时间、Star/Fork 统计 | 所有已登记仓库默认执行 |
| **Level 2（文档与结构层）** | `README.md`、顶层目录树、`pyproject.toml` / `package.json` 等清单文件 | 命中活跃或指定仓库时执行 |
| **Level 3（精选源码层）** | 仅针对筛选出的高复用子目录/文件执行只读抓取与排除规则过滤 | 显式触发，受敏感筛查与单文件大小上限保护 |

---

## 5. 注册仓库并触发同步

1. 在桌面端进入 **「数据源与 GitHub」**，点击 **「登记 GitHub 仓库」**，输入 `owner/repo`（例如 `yourname/awesome-utils`）。
2. 点击 **「触发增量扫描/同步」**，可在 **「任务中心」** 实时查看同步进度与状态。
3. 同步完成后，相关项目会自动进入 **「项目库」** 并纳入中文/英文统一检索。

---

## 6. 常见问题排查

- **返回 401 / 403**：检查 Token 是否过期或是否缺少对应仓库的 `Contents: Read-only` 权限。
- **触发 GitHub Rate Limit（403 / 429）**：未认证请求仅 60 次/小时，配置只读 PAT 后提升至 5,000 次/小时；建议按需仅登记核心仓库并开启增量同步。
- **无法拉取某些 `.env` / 密钥文件**：此为系统安全策略主动拦截，禁止绕过。
