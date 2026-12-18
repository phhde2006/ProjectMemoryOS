# Project Memory OS 2.0 备份校验与灾难恢复指南（RECOVERY_GUIDE.md）

---

## 1. 备份架构与安全铁律

- **一致性在线热备**：始终使用 SQLite `Connection.backup()` 创建一致快照，绝不直接复制活跃数据库文件。
- **AES-256-GCM 密钥分离加密**：加密主密钥保存于 Windows DPAPI（`backup_encryption_key`），绝不随 `.pmosbak.enc` 归档包一起存放。
- **3-2-1 策略**：本地主副本（`backups/`）+ 可选第二本地盘/外接盘副本（`secondary_backup_dir`）+ 可选异地强制加密副本（`offsite_encrypted_dir`）。

---

## 2. 离线导出备份主密钥（强烈建议立即执行）

> 若更换电脑或重装 Windows，仅凭备份包无法解密，必须持有独立保存的主密钥文件。严禁将主密钥放进备份目录本身（系统会自动拦截该误操作）：

```powershell
cd C:\path\to\ProjectMemoryOS
.\.venv\Scripts\pmos-backup.exe export-key --output "E:\OfflineKeyVault\pmos_master.key"
```

---

## 3. 创建与深度校验备份

```powershell
# 一键创建加密备份并自动执行解密 + 逐文件 SHA-256 + PRAGMA integrity_check 深度核验
.\.venv\Scripts\pmos-backup.exe create

# 对指定历史归档包单独执行深度校验
.\.venv\Scripts\pmos-backup.exe verify --archive ".\backups\pmos_backup_<post-upgrade>.pmosbak.enc"
```

当前仓库已为您保存两个关键里程碑已验证加密归档：
1. **v1.0.0 升级前基线快照**：`backups/pmos_backup_<pre-upgrade>.pmosbak.enc`
2. **v2.0.0 升级后已验证快照**：`backups/pmos_backup_<post-upgrade>.pmosbak.enc`

---

## 4. 灾难恢复与版本回退步骤

### 4.1 全量隔离恢复演练（推荐定期验证，不影响生产目录）

```powershell
.\.venv\Scripts\pmos-backup.exe restore `
  --archive ".\backups\pmos_backup_<post-upgrade>.pmosbak.enc" `
  --target-data-dir "D:\PMOS_RestoreDrill\data" `
  --target-config-dir "D:\PMOS_RestoreDrill\config"
```

### 4.2 紧急生产数据回滚（例如需回退至升级前快照）
1. 关闭所有正在运行的桌面端、API、MCP Server 与 Watchdog 进程。
2. 若在异机恢复，附加 `--key-file "<离线主密钥路径>"`。
3. 执行恢复命令（显式加 `--overwrite` 确认覆盖目标数据库）：

```powershell
.\.venv\Scripts\pmos-backup.exe restore `
  --archive ".\backups\pmos_backup_<pre-upgrade>.pmosbak.enc" `
  --target-data-dir ".\data" `
  --target-config-dir ".\config" `
  --overwrite
```

4. 运行 `.\.venv\Scripts\pmos-doctor.exe` 确认 `SQLite 完整性：ok` 与核心实体计数一致。

---

## 5. 细粒度数据与同步冲突恢复

1. **误改个人记忆 / 知识笔记**：无需全库回滚！直接在桌面端「个人记忆中心」点击 **「撤销回上一版」**，或通过 MCP `memory_rollback` / REST `POST /api/v1/memories/{id}/rollback` 恢复至任意历史修订版。
2. **Obsidian Vault 双向同步冲突**：系统绝不覆盖任一方编辑，在 `vault_sync_state` 标记 `conflict`。核对后可直接以 SQLite 权威重导或在 Obsidian 整理后重新同步。
3. **Notion 双向同步冲突**：本地 SQLite 权威始终受保护。通过 `NotionSyncEngine.resolve_conflict(..., resolution='keep_local' | 'accept_remote')` 显式裁决即可恢复一致。
