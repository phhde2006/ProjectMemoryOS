# 白昼瓷釉星仪工坊

Project Memory OS 的 Windows 桌面工作台，基于 v2.1.0 源码。个人本机使用。与经典界面共用一个 Runtime，旧安装版需重新构建才能看到工作台。

## 打开

在仓库根目录使用 PowerShell。第一次打开现有数据库时会执行编号 008–011 的增量迁移。请先确认有可恢复的近期加密备份。运行中仍遵守本机既有的自动同步和备份设置。

```powershell
.\.venv\Scripts\python.exe scripts\run_desktop.py
.\.venv\Scripts\python.exe scripts\run_desktop.py --classic
```

新环境运行 `.\scripts\install.ps1 -IncludeDev`，也可以通过 `uv pip install --python .\.venv\Scripts\python.exe -e ".[dev,workbench]"` 安装。已构建的离线资源位于 `app/desktop/resources/workbench.rcc`，日常使用不需要 Node.js、Vite 或浏览器服务。

- 在星仪上按住空白拖动，方向键逐格转动。单击标记查看读签，双击打开档案。Ctrl+K 搜索，Esc 退一层。右上角的锁清除工作台会话。
- 手稿桌默认在本机整理。打开外部 AI 选项后仍需原生确认，并受既有授权和预算约束。单条记忆要先核对来源，点击盖印并通过本机确认才会变成 A 级。
- 灯箱按版本读取引用。图片、受限 SVG、带封面的 PPTX、二进制 STL 和短文本可以预览。未归档且已变动的原件不会用新内容代替。较复杂的 SVG、其他三维格式、无封面的文稿保留说明与引用。
- 自动同步以实际启用项为准。没有凭据的 Notion 任务会跳过。只有拿到单页对照的项目和知识支持在工作台裁决，Vault 仍保留双方差异供人工复核。凭据、恢复与路径注册由经典界面处理。
- 外部 MCP 进程需要重新启动后才有新增的工具调用足迹，不追填历史。模型和预算调整仅在本次进程有效。

## 重新生成与验收

在仓库根目录执行。构建使用 Node.js 24、TypeScript、Vite 和项目的 Python 环境。生成的 JS 由 Qt 资源系统装入，网页没有 HTTP 后端地址或认证材料。由于请求桥接依赖 Qt，直接打开 HTML 不提供业务功能。

```powershell
npm.cmd ci --prefix workbench
npm.cmd run build --prefix workbench
.\.venv\Scripts\python.exe workbench\bundle.py
.\.venv\Scripts\python.exe -B -m pytest -q
.\.venv\Scripts\python.exe -B workbench\smoke.py
```

`smoke.py` 强制使用新建临时目录和合成记录，关闭后台任务。脚本会在该隔离窗口点击一次合成记忆的原生确认，断言数据库仅有一条记录升级，并输出临时截图目录。离屏运行可能打印图形驱动上下文警告，验收以退出码、截图和断言为准。

## 接口与边界

- 模型与操作清单见 `app/workbench/models.py`、`routes.py`。私有 FastAPI 由 `Host` 用 ASGI 作用域对象调用，不挂载到公开服务器，外部客户端不能调用私有审批。旧 HTTP 接口继续使用原有客户端认证，工作台不处理令牌。
- 所有写操作由 Python 检查操作编号和版本。操作摘要、审计和数据库改动在同一写事务内提交。镜像出口由桌面后台消费，独立进程间用 SQLite 事件号对齐。Qt 通过后台轮询事件表与信号更新界面，私有事件流端点共用该表。
- 对照方案见 `docs/FRONTEND_CREATIVE_DESIGN_SPEC.md`。实际图谱采用限制节点数的 SVG，超出范围后展开邻居或使用目录。尚无实机持续帧率或远端端到端验收结论。
