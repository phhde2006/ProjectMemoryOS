<p align="center">
  <img src="app/desktop/resources/pmos_256.png" width="92" height="92" alt="记忆工坊的蓝色环形行星图标">
</p>

# 记忆工坊 · Project Memory OS

**Windows 11 x64 · v3.0.0 · 本地优先的项目工作台**

上次做到哪一步了？哪份文件是定稿？换一个 AI 客户端，怎样接着做？记忆工坊把项目进展、素材、知识和经你确认的记忆放进同一个本机资料库。打开星仪就能继续最近的项目。需要 AI 协助时，可以让它通过 MCP 按任务读取摘要。

[下载安装包](https://github.com/phhde2006/ProjectMemoryOS/releases/download/v3.0.0/ProjectMemoryOS-v3.0.0-win64-setup.exe)　·　[下载便携版](https://github.com/phhde2006/ProjectMemoryOS/releases/download/v3.0.0/ProjectMemoryOS-v3.0.0-win64-portable.zip)　·　[SHA-256 校验文件](https://github.com/phhde2006/ProjectMemoryOS/releases/download/v3.0.0/SHA256SUMS.txt)　·　[3.0 更新说明](docs/releases/v3.0.0.md)

![记忆工坊首页。左侧是潮汐观测手册的上次进展和下一步，右侧星环上有四个可选项目。](docs/images/workbench-v3.png)

*截图由独立测试库生成，四个项目均为虚构示例。新装后从空白资料库开始。*

[安装与升级](#安装与升级) · [第一次使用](#第一次使用) · [九个工作区](#九个工作区) · [跨 AI 共享](#跨-ai-共享) · [备份与恢复](#备份与恢复) · [常见问题](#常见问题) · [源码运行与构建](#源码运行与构建)

## 安装与升级

### 选一种方式

| 方式 | 如何启动 | 默认资料根目录 |
| --- | --- | --- |
| [安装版 EXE](https://github.com/phhde2006/ProjectMemoryOS/releases/download/v3.0.0/ProjectMemoryOS-v3.0.0-win64-setup.exe) | 运行安装向导，在开始菜单打开 **Project Memory OS**。桌面快捷方式和加入 PATH 可选 | `%LOCALAPPDATA%\ProjectMemoryOS` |
| [便携版 ZIP](https://github.com/phhde2006/ProjectMemoryOS/releases/download/v3.0.0/ProjectMemoryOS-v3.0.0-win64-portable.zip) | 完整解压到有写权限的独立目录，双击 `ProjectMemoryOS.exe`。不要直接在压缩包内运行 | 含 `PORTABLE_MODE` 的解压目录 |
| [源码](#源码运行与构建) | 安装依赖后运行 `scripts\run_desktop.py` | 仓库根目录 |

发行包已包含 Python、Qt 和离线界面。首次使用无须安装 Node.js、启动服务或填写模型密钥。保留 `ProjectMemoryOS.exe`、`ProjectMemoryOS.Desktop.exe`、`pmos.exe` 和 `_internal` 的相对位置。GitHub 自动生成的 **Source code** 压缩包面向开发者。

### 校验下载的文件

本版 Windows 程序未使用代码签名证书签名。建议从[本仓库的发布页](https://github.com/phhde2006/ProjectMemoryOS/releases/tag/v3.0.0)取得安装文件和 `SHA256SUMS.txt`，在下载目录打开 PowerShell。下例检查安装版，检查便携版时把文件名换成上表中的 ZIP。

```powershell
$file = 'ProjectMemoryOS-v3.0.0-win64-setup.exe'
$line = Get-Content -LiteralPath .\SHA256SUMS.txt | Where-Object { $_.EndsWith("  $file") }
if (@($line).Count -ne 1) { throw '校验文件缺少对应条目或条目重复' }
$actual = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash
if ($actual -ne ($line -split '\s+')[0]) { throw '校验不一致，请停止安装' }
'文件校验通过'
```

### 已有 2.x 资料

1. 在原版本创建一份加密备份并校验。更换 Windows 账户或设备前，先把恢复密钥导出到另一处安全介质。单独保留仍以引用方式使用的原文件。
2. 保存草稿，退出旧版桌面、API 和 MCP 进程。记下原资料根目录和自定义路径。安装版可沿用原安装目录。便携版应解压到新目录，保留原目录，先在空目录做恢复演练。
3. 首次打开时，程序按迁移记录补齐缺失的更新。旧设置里的版本字段不会锁住界面版本。到 **09 设置 → 本机状态** 核对资料库，查看侧栏底部是否为 `3.0.0`，再到 **诊断与导出** 检查数据库。
4. 切换安装方式时务必核对路径。若原本用源码版，新安装的程序默认会打开独立资料库。需要沿用指定根目录，可在启动前为这个进程设置 `PMOS_PROJECT_ROOT`，并让 MCP 客户端使用同样的路径。不要让两套程序同时对旧库做升级。

## 第一次使用

以一个「潮汐观测手册」项目为例，先在本机完成一次从建档到继续工作的流程。

1. **建项目。** 点右上角 **新建 → 新建项目**，填写名称，选择类型与状态，再点 **创建项目**。进入详情后可在 **编辑信息** 里补充目标，例如“为三处海岸做一本观测手册”。星仪会记住这次打开。
2. **写进展。** 在星仪点 **续写进展**。把“已整理三处观测记录”写入进展，再把“核对坐标，补天气和月相”写进下一步。保存后重新打开详情，核对内容。
3. **放素材。** 在 **04 灯箱** 或 **09 设置 → 本机状态 → 工作台工具 → 素材管理** 选择文件。原位置稳定的大文件适合引用，需要随库备份的定稿适合托管。引用只记录来源，移动原文件会影响后续打开。
4. **记下长期约定。** 把“潮位统一用米表示”写进记忆或项目说明，把可复用的观测方法写成知识。对 AI 提议的内容先检查来源，再决定是否确认。
5. **继续工作。** 下次打开星仪，单击环上的项目看摘要，双击、按 Enter 或点 **继续项目** 打开详情。也可以按 `Ctrl+K` 直接搜索项目名。

## 九个工作区

| 入口 | 适合做什么 |
| --- | --- |
| 01 星仪 | 查看最近项目、上次进展、下一步和待处理事项。星环最多展示最近打开的四项，首次使用时回退到最近工作 |
| 02 项目 | 按状态、类型和归档来源筛选项目，维护目标、计划、技术记录和复盘 |
| 03 记忆 | 整理事实和偏好，核对候选内容、证据与修订，处理更正带来的影响 |
| 04 灯箱 | 用缩略图、分类、标签、评分和范围筛选素材，在精选、模板索引和完整资料中查找文件 |
| 05 知识 | 查看知识条目、手稿、来源和关联网络，比较版本与处理分歧 |
| 06 人脉 | 维护联系人、关系、互动记录和相关项目 |
| 07 跨 AI 共享 | 查看客户端配置、活动与权限，追溯一次读取或提议的来源 |
| 08 备份 | 连接 Google 云端硬盘，查看备份回执、范围和恢复点，切换已添加的其他方式 |
| 09 设置 | 调整动效、GPU、API、备份方式、模型预算和来源，检查任务、日志与诊断结果 |

**窗口和星仪。** 拖动侧栏右侧边缘调整宽度，双击边缘复位。拖动顶部空白处移动窗口。拖动星环时项目沿轨道移动，完整名称和引线随位置调整。关闭「精简动效」可看到缓慢旋转和明暗变化。后台窗口会暂停自动动效。需要低占用时，可开启「精简动效」或在 **设置 → 本机状态** 调整 GPU 加速。硬件名称来自当前渲染环境，无法取得型号时只显示渲染状态。

**查找工具。** 按 `Ctrl+K` 搜索命令。需要锁定时可在命令面板输入“锁定”，先保存草稿。智能检索、来源管理、关系分析等原生工具已整合进工作台，集中入口在 **设置 → 本机状态 → 工作台工具**。

**「已归档」如何判断。** 项目页汇总本机手动归档和已关联的 Codex、Antigravity、Claude Desktop 会话归档标记。多个来源命中时只列一次，项目原来的进行中或已完成状态保持不变。「已归档」在前台约每 30 秒刷新，也可以点 **刷新归档**。它只读取能核实的本机关联，不会根据标题猜测项目、导入全部聊天或改变客户端的归档状态。具体关联字段见[项目册与归档](workbench/README.md#项目册与归档)。

## 跨 AI 共享

### 先用只读 MCP

MCP 允许客户端按需调用本机工具。**只需要让支持 MCP 的桌面客户端读取资料时，可以跳过模型 API 和 REST 服务。** 共享的内容取决于权限、工具参数和资料可见范围。把结果发给远端模型前，仍需检查该客户端的数据处理方式。

1. 在程序目录打开 PowerShell，运行 `.\pmos.exe --version` 和 `.\pmos.exe doctor --json`。核对版本以及 `paths.db_path` 所在资料库。使用 `(Resolve-Path .\pmos.exe).Path` 取得实际完整路径。
2. 将下方对应条目合并到客户端的现有 MCP 配置。**替换示例程序路径**，保留其他服务。使用普通 Windows 路径时，JSON 中每个反斜线需要写两次。
3. 重启客户端或重新载入 MCP。打开 **07 跨 AI 共享**，检查配置与最近活动。卡片将 Codex 活动归入 ChatGPT，将 Gemini 归入 Antigravity，将 Claude Desktop 归入 Claude。分组只影响展示，每个客户端仍需各自配置。
4. 在接入的客户端执行下面的读取示例。在工具列表和工作台回执中确认真正调用成功。界面显示“已配置”只说明找到了与本资料库匹配的配置。

**Codex** 的 TOML 示例，通常放入 `%USERPROFILE%\.codex\config.toml`。如指定了 `CODEX_HOME`，以那个目录为准。

```toml
[mcp_servers.project-memory-os]
command = 'D:\Apps\ProjectMemoryOS\pmos.exe'
args = ["mcp", "--transport", "stdio", "--profile", "readonly", "--permission-level", "read", "--client-name", "codex"]
startup_timeout_sec = 30
```

**Claude Desktop / Antigravity** 的 JSON 示例。打开客户端正在使用的 MCP 配置，合并 `mcpServers` 下的服务。给 Antigravity 使用时，把最后的 `claude` 改为 `antigravity`。

```json
{
  "mcpServers": {
    "project-memory-os": {
      "command": "D:\\Apps\\ProjectMemoryOS\\pmos.exe",
      "args": ["mcp", "--transport", "stdio", "--profile", "readonly", "--permission-level", "read", "--client-name", "claude"]
    }
  }
}
```

如果用源码版，`command` 改为仓库里的 `.venv\Scripts\python.exe` 完整路径，把参数数组第一项 `mcp` 替换为 `scripts\run_mcp.py` 的完整路径。其余参数保持不变。客户端环境中如指定了 `PMOS_PROJECT_ROOT`、`PMOS_DATA_DIR` 或 `PMOS_DB_PATH`，应与工作台一致。

**可以直接试的请求**

> 请调用 pmos_brief，目标是继续整理潮汐观测手册。再用 pmos_search 查询 kind 为 project、q 为潮汐的项目。若找到结果，用返回的 ref 调用 pmos_read。列出上次进展、下一步和缺失的信息。只读，不写入。

| 配置组合 | 能力 |
| --- | --- |
| `readonly` + `read` | 暴露 `pmos_brief`、`pmos_search`、`pmos_read`，适合先做连通性验证 |
| `core` + `candidate_submission` | 在三个读工具之外，可以用 `pmos_propose` 提议候选记忆或知识草稿，留待核实 |
| `full` + 指定权限级别 | 按权限过滤完整工具集。批量维护前先检查客户端配置、范围和权限 |

`--profile` 控制暴露哪些工具，`--permission-level` 限制允许的操作。不要为解决只读查询问题直接授予 `admin`。更多示例见 [MCP 配置](docs/MCP_SETUP.md) 和 [AI 协作说明](docs/AI_AGENT_PLAYBOOK.md)。

### 按需启用模型、GitHub 与本机 API

- 到 **09 设置 → 本机状态 → API 配置**。检测到本库的 MCP 配置时，这里收起为一个入口，点开即可管理。未检测到时直接展开。
- **OpenAI、Gemini** 用于按需调用模型。先在本机凭据窗口配置密钥，再到 **模型与预算** 核对额度与使用范围。**GitHub** 使用只读权限访问登记的仓库，可在 **工作台工具 → 数据源管理** 添加来源。Claude Desktop 在上面的 MCP 客户端入口接入。
- **本机 REST API** 供本机集成程序使用。首次使用可在界面生成令牌。更换令牌后，旧令牌立即失效。凭据保存在本机，切勿把真实值写进代码、YAML、README 或问题截图。

若需要 REST，在程序目录启动回环服务。`--no-worker` 让已打开的桌面端继续负责后台任务，`--init-token` 仅在缺少令牌时生成并在本机保存。

```powershell
.\pmos.exe api --host 127.0.0.1 --port 8765 --init-token --no-worker
```

在另一个 PowerShell 窗口检查健康状态。结束时回到服务窗口，按 `Ctrl+C`。

```powershell
Invoke-RestMethod -Uri 'http://127.0.0.1:8765/api/v1/health'
```

健康检查可直接访问。读取项目等受保护接口需要 `Authorization: Bearer <token>` 或 `X-API-Key`。避免把本机服务转发到公网。接口示例见 [REST API 说明](docs/API_DESIGN.md)。

## 备份与恢复

### 默认使用 Google 云端硬盘

1. 打开 **08 备份**。首次使用点 **安装网盘组件**。程序下载并校验指定版本的 rclone。源码用户也可运行 `.\scripts\install_google_drive.ps1`。
2. 点 **连接 Google 云端硬盘**，按浏览器提示授权。连接和备份是两个独立操作。需要定期执行时，再到 **备份计划** 开启。
3. 查看 **备份范围**。默认包含本机数据库和托管素材，`00-Inbox` 收件箱原稿默认关闭。临时改变范围可用 **本次包含收件箱原稿**。按 **立即备份** 后核对确认窗口。
4. 在 **备份回执** 查看结果。程序在本机加密和校验，通过后上传密文，再比对远端文件标识、大小和 SHA-256。**恢复点** 列出本机归档。只有本机校验成功时，仍须单独核实云端回执。

如果出现“上传未完成”，先检查授权、网络和云端空间。已有本机校验结果且连接未更换时，可用 **核验并补传原归档**。确认后先查同名文件，只有明确缺失才补传一次。如果已有文件内容不符，程序会停止，避免覆盖。

### 添加其他方式

到 **09 设置 → 备份方式** 分别添加。只有添加过的方式才会显示在备份页。添加后仍需单独配置和开启计划，移除会停止相应计划，并保留文件、凭据和历史。

| 方式 | 适合场景 | 需要注意 |
| --- | --- | --- |
| 本地加密备份 | 在本机或指定磁盘保留可校验的还原文件 | 与 Google 方式共用范围和本机恢复点，计划与回执独立 |
| Obsidian | 在 Markdown 笔记库中阅读与编辑已登记的知识和记忆 | 项目、人脉和来源笔记只导出。分歧需要核对 |
| Notion | 将选定记录同步到授权的镜像库 | 先将私有父页面连接到集成，登记镜像库。初始化、同步和读取远程变更分别确认 |

Obsidian、Notion 用于同步记录。为了能恢复完整资料库，请另外保留经校验的加密归档。被引用的外部文件、未纳入范围的原稿和本机凭据需要另行保管。

### 用空目录演练恢复

在程序目录运行下列命令。把 `$archive` 换成备份回执对应的实际归档，恢复目标使用新的空目录。Google 云端的文件需要先下载到本机。

```powershell
.\pmos.exe backup create
$archive = 'D:\ProjectMemoryOSBackups\实际备份文件名.pmosbak.enc'
.\pmos.exe backup verify --archive $archive
.\pmos.exe backup restore --archive $archive --target-data-dir 'D:\PMOS-Restore\data' --target-config-dir 'D:\PMOS-Restore\config'
```

**换电脑或重装系统前要单独导出恢复密钥。** 本机默认由 Windows DPAPI 保护密钥，复制 ZIP 或加密归档无法代替密钥。以下示例假设 `E:` 是独立离线介质，密钥文件不应和备份放在一起。异机校验与恢复时给命令追加 `--key-file` 和该文件路径。

```powershell
.\pmos.exe backup export-key --output 'E:\OfflineKeys\pmos-recovery.key'
```

核对恢复目录、项目数和托管文件后再决定是否切换。不要直接覆盖正在使用的数据库。详见[恢复操作指南](docs/RECOVERY_GUIDE.md)。

## 常见问题

| 现象 | 从这里排查 |
| --- | --- |
| 安装后项目为空 | 新库默认空白。对比旧版和新版 `doctor --json` 中的数据库路径，检查是否切换了安装方式或自定义环境变量 |
| 备份成功但找不到原图 | 确认素材是否已经托管、备份是否包含托管素材。仅引用的外部文件要由原位置提供 |
| 星环不转或 CPU 占用高 | 在本机状态检查精简动效与 GPU 状态。硬件加速不可用时会降级，可用静态模式减轻负载 |
| 看不到其他同步方式 | 在 **09 设置 → 备份方式** 逐项添加。只有网络授权或安装组件并不会启用自动计划 |
| MCP 有配置但没有活动 | 核对客户端实际加载的配置、绝对路径和参数。重启客户端后发起一次只读调用，检查活动与回执 |
| 双击没有进入工作台 | 确认 `_internal` 完整，试 `.\ProjectMemoryOS.exe --self-test` 检查启动资源，或加 `--no-splash` 跳过启动页。必要时可用 `--classic` 打开兼容界面排查 |
| 需要提交问题报告 | 到 **09 设置 → 诊断与导出** 生成诊断包。分享前仍请复核，去除个人路径、用户名、项目正文、令牌和完整截图中的敏感信息 |

### 文件保存在何处

默认资料根目录见[安装与升级](#安装与升级)。数据库通常位于 `data\database\project_memory_os.db`，托管文件在 `data\assets\objects`，默认 Vault 在 `data\vault`。`config` 保存配置，`logs` 保存日志。备份优先使用 `D:\ProjectMemoryOSBackups`，若盘符不存在则尝试其他非系统盘，最后回退到资料根目录下的 `backups`。请在当前机器上确认实际位置和写入权限。

| 环境变量 | 用途 |
| --- | --- |
| `PMOS_PROJECT_ROOT` | 指定资料根目录。安装版与便携版均优先使用显式设置 |
| `PMOS_DATA_DIR`、`PMOS_DB_PATH` | 分别指定数据目录或完整的 SQLite 文件路径 |
| `PMOS_CONFIG_DIR`、`PMOS_VAULT_DIR` | 分别指定配置目录和 Obsidian 笔记库 |
| `PMOS_BACKUPS_DIR`、`PMOS_LOGS_DIR` | 分别指定备份和运行日志目录 |

请只分享从发布页取得的原始发行包。已经使用过的便携目录、资料库和本地开发目录可能包含私人内容。提交源码前也请核对暂存清单，确认没有运行资料、会话映射、私钥和本机截图。

## 源码运行与构建

推荐用 Windows 11 x64、Python 3.12、有网络连接的 PowerShell 和 Git。仓库包含工作台的离线资源，日常从源码启动也无需运行前端开发服务器。

```powershell
git clone https://github.com/phhde2006/ProjectMemoryOS.git
Set-Location .\ProjectMemoryOS
.\scripts\install.ps1 -IncludeDev
.\.venv\Scripts\pmos.exe --version
.\.venv\Scripts\pmos.exe doctor --json
.\.venv\Scripts\python.exe .\scripts\run_desktop.py
```

若要在源码目录生成 Windows 双击入口，需额外安装 Visual Studio C++ x64 构建工具、Windows SDK 和 .NET Framework 编译器，再运行 `.\tools\windows-launcher\build.ps1`。源码启动器依赖当前仓库与 `.venv`。独立分发请使用下方发行构建。

### 验证与更新工作台

需要修改界面时，使用支持项目 Vite 版本的 Node.js 和 npm。退出正在使用本仓库资源的桌面端，再生成新的 `workbench.rcc`。

```powershell
npm.cmd ci --prefix workbench
npm.cmd run build --prefix workbench
.\.venv\Scripts\python.exe .\workbench\bundle.py
.\.venv\Scripts\python.exe -B -m pytest -q
.\.venv\Scripts\python.exe -B .\workbench\smoke.py
```

桌面端通过 Qt 桥接本机运行时。直接在浏览器打开打包后的 HTML 无法代替客户端。`smoke.py` 使用独立临时库和合成记录测试窗口布局、检索、编辑、审批和备份界面。

### 构建 Windows 发行包

请使用干净的源码副本和独立虚拟环境，先运行上面的 `npm.cmd ci --prefix workbench` 以提供第三方许可文件。安装版还需要 Inno Setup 6。下例使用 `uv`，也可用虚拟环境中的 pip 安装相同的 extras。

```powershell
uv pip install --python .\.venv\Scripts\python.exe -e ".[workbench,release]"
.\scripts\build_release.ps1 -Version 3.0.0
```

脚本生成启动器、桌面宿主、CLI 和许可声明，检查内置模板与私有数据边界，再生成 `release\v3.0.0` 下的 EXE、ZIP 和 `SHA256SUMS.txt`。使用 `-IsccPath` 指定编译器完整路径，`-SkipInstaller` 仅生成便携版。已有同名发行目录时，请用 `-OutputDirectory` 选择新的空目录。

## 深入阅读

- **使用与升级**　[工作台操作手册](workbench/README.md) · [启动器与故障处理](tools/windows-launcher/README.md) · [更新日志](CHANGELOG.md) · [恢复指南](docs/RECOVERY_GUIDE.md)
- **连接服务**　[MCP 工具与权限](docs/MCP_DESIGN.md) · [OpenAI](docs/OPENAI_SETUP.md) · [Gemini](docs/GEMINI_SETUP.md) · [GitHub](docs/GITHUB_SETUP.md) · [Notion](docs/NOTION_SETUP.md)
- **实现细节**　[系统架构](docs/ARCHITECTURE_V2.md) · [数据库迁移](docs/DATABASE_MIGRATION.md) · [知识模型](docs/KNOWLEDGE_SCHEMA.md) · [安全设计](docs/SECURITY.md)

部分设计文档记录早期版本。3.0 的界面入口、默认选项和发行方式以本页、[工作台说明](workbench/README.md)及[本次更新记录](docs/releases/v3.0.0.md)为准。

## 许可

项目原创内容沿用仓库的 [MIT + NO CLAUDE（MITNC-1.0）许可](LICENSE)，适用范围与限制见完整条文。第三方依赖和素材遵循各自的许可，发行包附带 `THIRD_PARTY_NOTICES.txt`。
