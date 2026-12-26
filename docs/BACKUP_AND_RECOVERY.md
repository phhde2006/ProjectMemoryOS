# Project Memory OS — 3-2-1 加密备份与灾难恢复操作手册（BACKUP_AND_RECOVERY.md）

> **3.0 使用提示**　以下保留旧版资料。当前安装、工作台、MCP 与备份入口见[首页使用指南](../README.md)和[3.0.0 更新说明](releases/v3.0.0.md)。

> **核心原则（规范第 15 节）**  
> 1. **绝不直接拷贝正在运行中的 SQLite 文件**：所有数据库备份均通过 `sqlite3.Connection.backup()` 经由串行写队列生成一致性在线热备快照。  
> 2. **加密密钥与备份归档严格分离**：AES-256-GCM 加密主密钥独立保存于 Windows DPAPI 凭据库，或由您显式导出至独立离线介质（如加密 U 盘/密码管理器），系统主动拦截将密钥导出至任何备份目录内部的行为。  
> 3. **Notion 同步绝非备份替代品**：云端镜像不包含大二进制与完整 CAS 物理对象；完整灾难恢复必须依托本手册的 3-2-1 加密备份包。

---

## 1. 3-2-1 备份架构

| 层级 | 作用 | 默认位置 / 配置项 | 加密要求 |
| --- | --- | --- | --- |
| **Primary（本地主副本）** | 快速回滚与日常完整性核验 | `backups/`（支持 `PMOS_BACKUPS_DIR` 覆盖） | 默认开启 AES-256-GCM（`.pmosbak.enc`） |
| **Secondary（第二本地/外接盘副本）** | 防范单块硬盘物理损坏 | `config/settings.yaml` -> `backup.secondary_backup_dir`（如 `D:\PMOS_Backups_Secondary`） | 自动复制并复核 SHA-256 |
| **Off-site（异地/云盘同步副本）** | 防范整机丢失、勒索或灾害 | `config/settings.yaml` -> `backup.offsite_encrypted_dir` | **强制加密（严禁明文写入异地目录）** |

每份完整归档包含：
- `database/project_memory_os.db`（在线热备快照，经 `PRAGMA integrity_check == ok` 核验）
- `cas/objects/...`（全部不可变 SHA-256 托管资产对象）
- `config/*.yaml`（全部无密钥运行配置）
- `manifest.json`（逐文件 SHA-256 摘要、迁移版本与元数据清单）
- 可选的 `vault/00-Inbox/` 原稿与子目录中的附件。只允许进入加密包，默认关闭。详见[收件箱选项与隔离恢复](RECOVERY_GUIDE.md#inbox)。

---

## 2. 常用运维命令（`scripts/backup_tool.py`）

### 2.1 创建加密备份并自动深度校验
```powershell
& "C:\path\to\ProjectMemoryOS\.venv\Scripts\python.exe" `
  "C:\path\to\ProjectMemoryOS\scripts\backup_tool.py" create
```

指定第二副本与异地加密副本目录（完整 3-2-1）：
```powershell
& "C:\path\to\ProjectMemoryOS\.venv\Scripts\python.exe" `
  "C:\path\to\ProjectMemoryOS\scripts\backup_tool.py" create `
  --secondary-dir "D:\PMOS_Backups_Secondary" `
  --offsite-dir "D:\CloudSync\PMOS_Encrypted_Backups"
```

需要本次包含收件箱时使用 `.\.venv\Scripts\python.exe scripts\backup_tool.py create --include-inbox`。本次排除使用 `--no-include-inbox`，省略参数沿用工作台或配置。若已配置第二本地或异地目录，这些副本也会包含相同密文。恢复时即便指定 `--overwrite`，也不合并已有的 `vault/00-Inbox/`。

### 2.2 独立导出 AES-256 主密钥（强烈建议首次备份后立即离线保管）
```powershell
# 注意：路径必须独立于任何备份目录之外（例如加密 U 盘 E:\Keys\pmos_master.key）
& "C:\path\to\ProjectMemoryOS\.venv\Scripts\python.exe" `
  "C:\path\to\ProjectMemoryOS\scripts\backup_tool.py" export-key `
  --output "E:\Keys\pmos_master.key"
```

### 2.3 校验任意备份包完整性（防篡改、防静默位翻转）
```powershell
& "C:\path\to\ProjectMemoryOS\.venv\Scripts\python.exe" `
  "C:\path\to\ProjectMemoryOS\scripts\backup_tool.py" verify `
  --archive "C:\path\to\ProjectMemoryOS\backups\pmos_backup_xxx.pmosbak.enc"
```

---

## 3. 完整灾难恢复演练 SOP

假设原机器数据丢失，您在新环境仅持有加密备份文件 `pmos_backup_xxx.pmosbak.enc` 与独立保管的密钥文件 `pmos_master.key`：

1. **先做隔离恢复演练（推荐先恢复到临时校验目录，绝不盲目覆盖现网数据）**：
   ```powershell
   & "C:\path\to\ProjectMemoryOS\.venv\Scripts\python.exe" `
     "C:\path\to\ProjectMemoryOS\scripts\backup_tool.py" restore `
     --archive "D:\PMOS_Backups_Secondary\pmos_backup_xxx.pmosbak.enc" `
     --target-data-dir "D:\PMOS_Restored_Data" `
     --target-config-dir "D:\PMOS_Restored_Config" `
     --key-file "E:\Keys\pmos_master.key"
   ```
2. **核验恢复报告**：命令返回 `"db_integrity": "ok"`、`"valid": true` 以及恢复出的 CAS 对象数量。
3. **验证运行时重启**：将 `PMOS_DATA_DIR` 指向 `D:\PMOS_Restored_Data` 并运行 `scripts/init_db.py` 或 `scripts/search_assets.py`，确认全部项目、资产、版本与检索索引 100% 完好。
4. 如需覆盖既有目录，须显式附加 `--overwrite` 标志（并在覆盖前先停止所有正在访问数据库的桌面端/API/MCP 进程）。
