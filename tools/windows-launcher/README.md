# 记忆工坊 · Windows 启动器

双击项目根目录的 `ProjectMemoryOS.exe` 即可打开记忆工坊。需要固定入口时，把这个文件的快捷方式添加到 Dock 或桌面。请将以下两个文件都留在源码根目录。

| 文件 | 用途 |
| --- | --- |
| `ProjectMemoryOS.exe` | 显示启动页、按数据库和界面模式复用窗口，主窗口最大化后退出 |
| `ProjectMemoryOS.Desktop.exe` | 加载本项目的 CPython 和 PySide6，持有 Qt 窗口，关窗后退出 |

两个 EXE 都内嵌了 `app\desktop\resources\pmos.ico` 的完整图标组。按进程读取图标的 Dock 可以直接从宿主获取应用图标。首次切换到这个版本前，请保存工作并正常关闭旧版窗口。若同库同模式已有由脚本打开的窗口，启动器会继续复用它，原进程的图标也会保留到关窗。

宿主根据 `.venv\pyvenv.cfg` 的 `home` 和该目录下的解释器版本定位 CPython DLL，通过 [Py_Main](https://docs.python.org/3.12/c-api/veryhigh.html#c.Py_Main) 在进程内运行 `scripts\run_desktop.py`。Python 侧的 `sys.executable` 指向项目的 `.venv\Scripts\pythonw.exe`，解释器子进程可继续使用虚拟环境。网页渲染辅助进程来自该虚拟环境中的 PySide6。桌面宿主导出 [RTSSHooksCompatibility](https://beeradmoore.com/disabling-rtss-for-dotnet-apps/) 并把值设为 0，向 RTSS 声明本应用不需要叠加显示，不改动其他应用的监控配置。

![启动页预览](preview.png)

## 常用方式

| 操作 | 命令 |
| --- | --- |
| 打开记忆工坊 | `.\ProjectMemoryOS.exe` |
| 打开经典界面 | `.\ProjectMemoryOS.exe --classic` |
| 跳过星空启动页 | `.\ProjectMemoryOS.exe --no-splash` |
| 检查新版所需文件、依赖、配置与离线资源 | `.\ProjectMemoryOS.exe --self-test` |
| 只检查经典版 | `.\ProjectMemoryOS.exe --classic --self-test` |

同一源码目录、数据库和界面模式下，再次双击会恢复原窗口并最大化。已有窗口处于锁定状态时，启动器只唤回窗口，不改变锁定状态。经典版和新版允许同时打开。启动器不启动外部浏览器、HTTP 或 MCP 进程。原应用的后台任务仍按用户设置执行。

## 开场与等待

星空背景完整嵌入 EXE，按鼠标所在屏幕全屏等比裁切。品牌字单独绘制，优先使用本机的幼圆与 Arial Rounded MT Bold，缺失时会尝试微软雅黑和 Segoe UI。运行时不需要联网、下载字体或加载外部背景图。启动页没有入场动画、进度百分比或最低停留时间。

启动器等待工作台报告首屏数据和控件已就绪。状态行按本次等待时间切换，超过 6 秒可以按 C 单独打开经典版。若工作台提前退出、报告首帧失败或超过 20 秒仍未就绪，启动页显示操作面板，等待选择。

| 操作 | 行为 |
| --- | --- |
| 重试或 Esc | 先检查原进程。仍在加载时继续等待，已报告首帧失败时请原窗口重新加载。只有原进程已退出才会重新启动 |
| 打开经典版或 C | 启动或恢复同一数据目录的经典版，保留尚在等待的工作台 |
| 查看诊断 | 运行与 `--self-test` 相同的启动组件自检，显示结果。不会启动业务运行时，也不对数据库是否完整作出判断 |

在界面设置中启用「跳过启动页」后，启动器按当前数据目录的 `desktop_preferences.json` 读取 `skip_splash`。也可以用 `--no-splash` 只跳过本次开场。两种方式都保留启动失败时的操作面板。`--quiet` 用于自动化检查，失败时直接返回退出码，不等待人工选择。

窗口第一次绘制完成时，工作台在自己的主窗口设定 `ProjectMemoryOS.FirstFrameReady`。值 1 表示首帧可操作，值 2 表示首帧明确失败。重试失败帧会向原窗口发送 `ProjectMemoryOS.RetryFirstFrame`。宿主在当前 Windows 会话内保留仅含进程号的内存映射，名称按项目根目录、数据库路径和界面模式区分。映射随进程退出自动消失，重开启动器可以据此接回尚未创建窗口的宿主。

若依赖缺失，在仓库根目录使用 `.\scripts\install.ps1`。缺少新版资源时按 [工作台说明](../../workbench/README.md) 构建，也可直接用经典版。若官方入口启动失败，可查看 `logs\desktop_launch_error.log`。这两个 EXE 均未签名，仅用于本机源码版。运行依赖 x64 Windows、.NET Framework、本项目的虚拟环境及对应的 x64 CPython 基础安装。

## 自检、编译与复测

自检会离屏绘制启动页、检查依赖和资源，完成后退出，不会打开工作台、实例化业务运行时或打开数据库。使用 `--quiet` 可关闭提示框，从 PowerShell 读取退出码。

```powershell
$p = Start-Process -FilePath .\ProjectMemoryOS.exe -ArgumentList '--self-test','--quiet' -WindowStyle Hidden -PassThru -Wait
$p.ExitCode
```

退出码 0 表示成功，2 表示缺少文件，3 表示自检加载失败，4 表示启动失败，5 表示等待超时，64 表示参数有误。超时不会强制终止工作台。工作台采用官方的最大化策略。若 WMI 不可用，识别手动运行的旧版 Python 窗口可能受限。

重新编译前，先正常关闭桌面端。编译需要 .NET Framework 的 C# 编译器、带 x64 C++ 工具和 Windows SDK 的 Visual Studio 或 Build Tools，以及项目虚拟环境中的 pywin32。构建脚本在 `build` 中暂存两个产物，核对位数、图标、DPI 清单、宿主版本和兼容声明后复制到项目根目录。加 `-StageOnly` 可只编译并核验暂存文件。常规构建还会校验内嵌背景的 SHA-256，调用实际的启动页绘图函数导出 `build\preview-check.png`。如需更新文档预览，可单独运行 `render-preview.ps1`。

验收脚本使用 pywin32 创建不切换到前台的独立 Windows 桌面，把配置、数据库、日志、备份和 Vault 指向临时目录。`test_launcher.py` 验证真实 Qt 客户端的首帧、持窗宿主映像、窗口图标、并发打开、最小化恢复、不同数据库互不干扰、脚本窗口复用、经典版与新版共存、进程内关闭 GPU、正常退出、重启及空数据库完整性。

`test_startup.py` 在临时目录复制两个 EXE，使用受控的空白窗口模拟迟到和失败的首帧，实测各阶段计时、按键、诊断、重试、临时快捷方式和进程复用。截图来自独立桌面的实际启动器窗口，不含真实用户界面或数据库内容。

```powershell
.\tools\windows-launcher\build.ps1
.\.venv\Scripts\python.exe -I -B -X utf8 .\tools\windows-launcher\test_launcher.py
.\.venv\Scripts\python.exe -I -B -X utf8 .\tools\windows-launcher\test_startup.py --out .\tools\windows-launcher\build\acceptance
```
