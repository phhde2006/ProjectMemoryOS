"""工作台的本机操作确认，表单值只用面向用户的中文表达。"""

from __future__ import annotations

from app.security.private_identity import has_private_identity


def drive_confirmation(rt, op, fields):
    if op == "drive_backup" and fields.get("retry_of"):
        from app.backup import drive_workflow as flow

        original, rec = flow.repair_source(rt, fields["retry_of"], flow.local_status(rt)["connection_id"])
        scope = "本机数据库" + ("、托管素材" if original.payload["include_cas"] else "")
        scope += "、加密个人资料" if getattr(rec, "includes_private_identity", False) else ""
        scope += "、收件箱原稿" if rec.includes_inbox else "，不含收件箱原稿"
        detail = (f"原任务 {original.id[:8]}  ·  {rec.total_size_bytes / 1024:,.1f} KiB  ·  {scope}。\n"
                  "先核对同一 Google 云端硬盘中的同名文件。仅在文件缺失时上传一次原密文，"
                  "不重新打包，不覆盖已有文件。")
        return "核验并补传原归档", detail, "核验并补传"
    if op == "drive_schedule" and not fields.get("enabled"):
        return "暂停自动备份", "暂停后仍可手动备份。已有的本机和网盘文件将继续保留。", "暂停备份"
    if op == "drive_schedule":
        minutes = int(fields["interval_minutes"])
        interval = (f"{minutes // 1440} 天" if not minutes % 1440 else
                    f"{minutes // 60} 小时" if not minutes % 60 else f"{minutes} 分钟")
        title, verb = "启用 Google 云端硬盘自动备份", "保存并启用"
        frequency = f"每 {interval} 备份一次。"
    else:
        title, verb = "备份到 Google 云端硬盘", "立即备份"
        frequency = "只运行这一次，不改变定时设置。"
    inbox = fields.get("include_inbox_once", rt.backups.include_inbox)
    scope = ["工作台数据库"]
    if has_private_identity(rt.config):
        scope.append("加密个人资料（密钥和 AI 授权仅保留在本机）")
    if rt.config.settings.backup.include_cas_assets:
        scope.append("托管素材")
    if inbox:
        scope.append("收件箱原稿")
    detail = (frequency + "先在本机生成加密副本，校验通过后上传到 Google 云端硬盘。"
              + "\n备份内容为" + "、".join(scope) + "。"
              + ("" if inbox else "不包含收件箱原稿。") + "不会上传配置或密钥。")
    return title, detail, verb


CHANNEL_LABELS = {"rule-vault-sync": "Obsidian", "rule-notion-sync": "Notion",
                  "rule-encrypted-backup": "本地加密备份"}


def channel_confirmation(rt, op, fields, paths):
    """从本机已登记的三种方式生成确认说明，不接受网页提供的标题或路径。"""
    rid = paths["rule_id"]
    label = CHANNEL_LABELS[rid]
    name = label if rid == "rule-encrypted-backup" else f" {label} "
    if op == "set_channel":
        if fields["added"]:
            return (f"添加{name}到备份页", "只在备份页显示这项功能。不会立即执行任务，也不会启用自动计划。", "添加")
        return (f"移除{name.rstrip()}", "该方式会从备份页隐藏，自动计划也会暂停。保留已有文件、凭据、恢复点和历史记录。", "移除")
    local = rid == "rule-encrypted-backup"
    if local:
        inbox = fields.get("include_inbox_once", rt.backups.include_inbox)
        scope = "本机数据库" + ("、托管素材" if rt.config.settings.backup.include_cas_assets else "")
        scope += "、加密个人资料" if has_private_identity(rt.config) else ""
        scope += "、收件箱原稿" if inbox else "，不含收件箱原稿"
        detail = f"在本机备份目录生成加密归档并校验。范围包括{scope}。不含配置或密钥，不向网盘上传。"
    elif rid == "rule-vault-sync":
        detail = "从本机 Obsidian 笔记库读取已登记的变更，写回符合条件的笔记并刷新主页。遇到分歧时会保留双方内容。"
    else:
        detail = "将符合共享规则的项目、素材、版本、知识、验证记录和注册来源同步到已登记的 Notion 镜像库。已有的分歧需要逐条核对。"
    if op == "run_channel":
        return ("立即创建本地加密备份" if local else f"立即同步到 {label}" if rid == "rule-notion-sync" else "立即同步 Obsidian",
                detail + "\n只运行这一次，不改变自动计划。", "立即备份" if local else "立即同步")
    task = "自动备份" if local else "自动同步"
    if fields.get("enabled") is False:
        return f"暂停{name}的{task}", "暂停后仍可手动运行。已生成的文件和历史记录都会保留。", "暂停"
    period = fields.get("interval_minutes")
    if period is None:
        period = next(r.interval_minutes for r in rt.automation.list_rules() if r.rule_id == rid)
    interval = f"{period//1440} 天" if not period%1440 else f"{period//60} 小时" if not period%60 else f"{period} 分钟"
    if fields.get("enabled") is True:
        return f"开启{name}的{task}", f"每 {interval} 运行一次。\n{detail}", "确认开启"
    return f"调整{name}的运行周期", f"将运行周期调整为每 {interval} 一次。自动计划的开关保持不变。", "保存周期"


def action_detail(op, fields, paths):
    if op == "budget":
        return (f"每日上限 {fields['daily_limit_usd']} 美元，每月上限 {fields['monthly_limit_usd']} 美元。"
                f"单次最多使用 {fields['per_task_max_tokens']} 个令牌。")
    if op == "switch":
        return f"将本次运行使用的 {fields['provider']} 模型调整为 {fields['model']}。"
    if op in ("toggle", "schedule"):
        rule = fields.get("rule_id") or paths.get("rule_id")
        name = {"rule-google-drive": "Google 云端硬盘备份", "rule-daily-review": "每日总结",
                "rule-weekly-review": "每周复盘"}.get(rule, "所选自动化规则")
        action = "启用" if fields.get("enabled") else "暂停"
        period = f"每 {fields['interval_minutes']} 分钟运行一次。" if fields.get("interval_minutes") else ""
        return f"本次将{action}{name}。{period}"
    if op == "resolve_mirror":
        return ("保留本机版本，并将这一条记录写回 Notion。其他条目不变。"
                if fields.get("resolution") == "keep_local"
                else "采用已核对的 Notion 字段更新这一条本机记录。其他条目不变。")
    return {
        "retry": "重新提交当前任务。若任务使用外部服务，可能产生新的用量。",
        "scan": "读取选中来源下符合范围的文件并更新索引，原始文件保持不变。",
        "archive_person": "这张名片的归档状态将改变，原有互动记录会保留。",
        "archive_interaction": "将更新本次互动的归档状态，名片和其他互动记录保持不变。",
        "validate_asset": "把本次验证结论和依据保存到当前素材版本，保留既有记录。",
        "pull": "从已登记的 Notion 镜像库读取变更，更新符合条件的本机记录。有分歧的内容保留双方版本，等待逐条核对。",
    }.get(op, "请核对当前选择。确认后将写入本机记录。")
