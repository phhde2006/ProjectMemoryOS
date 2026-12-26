# 记忆工坊 3.0 备份校验与灾难恢复指南

---

## 1. 先核实备份范围

本文的命令在 Windows 安装或便携目录中执行。源码版请把命令开头的 `.\pmos.exe` 换成 `.\.venv\Scripts\pmos.exe`。下面的盘符、文件名和目录都是示例，应换成你实际持有的归档与可写的空目录。

在「08 备份」中选择 Google 云端硬盘，或先去「09 设置 → 备份方式」添加本地加密备份。Google 方式在本机加密并校验后才会上传密文。备份回执里的本机校验和云端确认分别记录。若要恢复云端副本，请先下载原密文，切勿把密钥和密文放在一起。Obsidian 和 Notion 的同步记录不能代替可独立还原的加密包。

默认备份位置优先使用 `D:\ProjectMemoryOSBackups`。在没有该盘符的电脑上可能使用其他非系统盘或资料目录下的 `backups`。运行 `.\pmos.exe doctor --json` 核对资料根目录，并检查实际备份回执。仅引用的外部文件、未选择收录的原稿和凭据应另外妥善保管。

- **一致性在线热备**：始终使用 SQLite `Connection.backup()` 创建一致快照，绝不直接复制活跃数据库文件。
- **AES-256-GCM 密钥分离加密**：加密主密钥保存于 Windows DPAPI（`backup_encryption_key`），绝不随 `.pmosbak.enc` 归档包一起存放。
- **3-2-1 策略**：本地主副本（以实际配置为准）+ 可选第二本地盘/外接盘副本（`secondary_backup_dir`）+ 可选异地强制加密副本（`offsite_encrypted_dir`）。

---

## 2. 在首次加密备份后导出恢复密钥

> 若更换电脑或重装 Windows，仅凭备份包无法解密，必须持有独立保存的主密钥文件。严禁将主密钥放进备份目录本身。

```powershell
.\pmos.exe backup export-key --output "E:\OfflineKeyVault\pmos_master.key"
```

---

## 3. 创建与深度校验备份

```powershell
# 一键创建加密备份并自动执行解密 + 逐文件 SHA-256 + PRAGMA integrity_check 深度核验
.\pmos.exe backup create

# 对指定历史归档包单独执行深度校验
.\pmos.exe backup verify --archive "D:\ProjectMemoryOSBackups\已校验的归档.pmosbak.enc"
```

发布包不包含个人归档。使用自己创建并通过校验的文件。

---

<a id="inbox"></a>
### 3.1 收件箱原稿随加密包保存

尚未整理入库的剪藏可能只存在于 Obsidian 的 `00-Inbox/`。默认备份不包含这些文件。可在「08 备份 → 备份范围 → 收件箱原稿」开启，按本机提示确认。范围包含当前 Vault 收件箱及其子目录中的普通文件，已处理但仍留在该目录的文件也会收录。不会移动、删除或改写原稿。Vault 的其他目录不在该选项内。

| 需要 | 选择 |
| --- | --- |
| 以后手动和定时备份都包含 | 在工作台开启开关，配置会保留在本机 SQLite 中 |
| 只在本次包含 | 勾选「本次包含收件箱原稿」，或执行 `.\pmos.exe backup create --include-inbox` |
| 只在本次排除 | 取消勾选「本次包含收件箱原稿」，或执行 `.\pmos.exe backup create --no-include-inbox` |
| 全新数据库的初始设置 | `config/settings.yaml` 的 `backup.include_inbox` 默认为 `false`。单次参数优先，其次为工作台已保存设置，然后读取 YAML |

- 只有加密备份可以包含原稿。若同时选择 `--no-encrypt`，命令会拒绝执行。第二本地和异地副本包含相同内容。关闭开关不会清除历史备份里的原稿。
- 跳过点号开头的文件或目录、临时文件、常见密钥文件、硬链接、符号链接和重解析点。目录按跳过一项计。遇到原稿读取失败或读取期间被编辑，任务会报错，请保存后重试。不要把备份输出目录放进收件箱。
- 创建后核对 `includes_inbox`、`inbox_file_count`、`inbox_skipped_count` 和校验结果。开启选项但收件箱为空时，收录数量为零。包外摘要不列原稿名称和逐文件散列值。完整清单在密文内。
- 将备份恢复到独立空目录。校验报告 `verified_inbox_files` 与恢复报告 `restored_inbox_files` 应等于收录数。原稿位于 `<目标数据目录>\vault\00-Inbox\`，即便原 Vault 自定义在别处，也不会写回活动目录。请先核对原稿，再决定如何合并。`--overwrite` 不能覆盖已有收件箱。
- 升级之前的备份没有此选项，仍可按旧清单校验与恢复。请单独保留当时的原稿。

## 4. 灾难恢复与版本回退步骤

### 4.1 全量隔离恢复演练（推荐定期验证，不影响生产目录）

```powershell
.\pmos.exe backup restore `
  --archive "D:\ProjectMemoryOSBackups\已校验的归档.pmosbak.enc" `
  --target-data-dir "D:\PMOS_RestoreDrill\data" `
  --target-config-dir "D:\PMOS_RestoreDrill\config"
```

### 4.2 将已验证的副本用于日常工作

1. 保留当前资料库的独立副本，退出使用该库的桌面端、MCP、API 及文件监听进程。异机还原应给校验和恢复命令附加 `--key-file` 及离线密钥路径。
2. 先检查上一步返回的恢复报告。使用独立的 PowerShell 窗口按本次进程设置 `PMOS_PROJECT_ROOT`，指向恢复目录中同时包含 `data` 与 `config` 的父目录。核对配置中的外部路径，避免指回原库。若原来设置过 `PMOS_DATA_DIR` 或 `PMOS_DB_PATH` 等覆盖项，请先确认它们不会把操作指向正在使用的数据库。
3. 在该窗口运行 `.\pmos.exe doctor --json`，确认 `paths.db_path` 指向刚还原的数据库，`db_integrity` 为 `ok`。核对项目数、托管对象及收件箱后，再打开桌面端。
4. 重新检查云端授权、引用素材的位置和客户端使用的根目录。切换成功前不要清理原库。已有非空目标库默认会受到保护，常规恢复无需 `--overwrite`。

---

## 5. 细粒度数据与同步冲突恢复

1. **误改个人记忆 / 知识笔记**：无需全库回滚！直接在桌面端「个人记忆中心」点击 **「撤销回上一版」**，或通过 MCP `memory_rollback` / REST `POST /api/v1/memories/{id}/rollback` 恢复至任意历史修订版。
2. **Obsidian 双向冲突**　打开「备份 → Obsidian」查看镜像分歧。上次同步后的两份正文会并排显示。可以选「保留本机，更新这一页」或「采用 Obsidian 正文」。若修改已确认的 A 级记忆，须再到「记忆 → 修改审批」核对。若选择时文件或本机再次更新，请重新对照。通过「查看 Obsidian 裁决记录」可回看当时的两份原文。原稿缺失、身份不符或正文边界无法判断时，先在原端找回文件并保留副本，禁止把整份带元数据的 Markdown 当正文导入。
3. **Notion 双向同步冲突**：本地 SQLite 权威始终受保护。通过 `NotionSyncEngine.resolve_conflict(..., resolution='keep_local' | 'accept_remote')` 显式裁决即可恢复一致。
