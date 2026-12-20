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

<a id="inbox"></a>
### 3.1 收件箱原稿随加密包保存

尚未整理入库的剪藏可能只存在于 Obsidian 的 `00-Inbox/`。默认备份不包含这些文件。可在「同步 → 恢复点 → 备份收件箱原稿」开启，按本机提示确认。范围包含当前 Vault 收件箱及其子目录中的普通文件，已处理但仍留在该目录的文件也会收录。不会移动、删除或改写原稿。Vault 的其他目录不在该选项内。

| 需要 | 选择 |
| --- | --- |
| 以后手动和定时备份都包含 | 在工作台开启开关，配置会保留在本机 SQLite 中 |
| 只在本次包含 | 原生备份页面选「仅本次包含」，或执行 `.\.venv\Scripts\pmos-backup.exe create --include-inbox` |
| 只在本次排除 | 原生页面选「仅本次不含」，或执行 `.\.venv\Scripts\pmos-backup.exe create --no-include-inbox` |
| 全新数据库的初始设置 | `config/settings.yaml` 的 `backup.include_inbox` 默认为 `false`。单次参数优先，其次为工作台已保存设置，然后读取 YAML |

- 只有加密备份可以包含原稿。若同时选择 `--no-encrypt`，命令会拒绝执行。第二本地和异地副本包含相同内容。关闭开关不会清除历史备份里的原稿。
- 跳过点号开头的文件或目录、临时文件、常见密钥文件、硬链接、符号链接和重解析点。目录按跳过一项计。遇到原稿读取失败或读取期间被编辑，任务会报错，请保存后重试。不要把备份输出目录放进收件箱。
- 创建后核对 `includes_inbox`、`inbox_file_count`、`inbox_skipped_count` 和校验结果。开启选项但收件箱为空时，收录数量为零。包外摘要不列原稿名称和逐文件散列值。完整清单在密文内。
- 将备份恢复到独立空目录。校验报告 `verified_inbox_files` 与恢复报告 `restored_inbox_files` 应等于收录数。原稿位于 `<目标数据目录>\vault\00-Inbox\`，即便原 Vault 自定义在别处，也不会写回活动目录。请先核对原稿，再决定如何合并。`--overwrite` 不能覆盖已有收件箱。
- 升级之前的备份没有此选项，仍可按旧清单校验与恢复。请单独保留当时的原稿。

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
2. **Obsidian 双向冲突**　打开「同步 → 镜像分歧」。上次同步后的两份正文会并排显示。可以选「保留本机，更新这一页」或「采用 Obsidian 正文」。若修改已确认的 A 级记忆，须再到「记忆 → 修改审批」核对。若选择时文件或本机再次更新，请重新对照。通过「查看 Obsidian 裁决记录」可回看当时的两份原文。原稿缺失、身份不符或正文边界无法判断时，先在原端找回文件并保留副本，禁止把整份带元数据的 Markdown 当正文导入。
3. **Notion 双向同步冲突**：本地 SQLite 权威始终受保护。通过 `NotionSyncEngine.resolve_conflict(..., resolution='keep_local' | 'accept_remote')` 显式裁决即可恢复一致。
