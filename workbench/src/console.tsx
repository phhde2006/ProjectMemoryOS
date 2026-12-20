import { useEffect, useRef, useState } from "react";
import { RefreshCw, ShieldCheck, BookOpen, Cloud, Radio, LockKeyhole } from "lucide-react";
import { desk, useDesk, useRead, usePages, change, time, date, say } from "./bridge";
import { Head, Tabs, Result, More, InlineEdit, Classic, statuses, colors } from "./ui";
import { bead, laneNames, sync } from "./home";
const jobNames = {
  wiki_ingest: "整理手稿",
  backup: "加密备份与校验",
  notion_sync: "Notion 镜像",
  vault_sync: "Obsidian 镜像",
  incremental_scan: "增量扫描",
  initial_directory_scan: "首次扫描",
  inbox_process: "处理收件箱",
  periodic_review: "复盘",
  automation_tick: "自动巡检",
  asset_classification: "整理标本",
  integrity_verification: "完整性检查",
};
function Jobs() {
  const jobs = usePages("jobs");
  return (
    <>
      <Result res={jobs} hint="没有后台任务。">
        {jobs.items.map((j) => (
          <div className="job" key={j.id}>
            <div>
              <b>{jobNames[j.job_type] || j.job_type}</b>
              <small>
                {time(j.updated_at)} · {j.message}
              </small>
            </div>
            <progress value={j.progress} max="1" />
            <span>{j.cancel_requested && j.status === "running" ? "正在取消" : statuses[j.status]}</span>
            {j.can_retry ? (
              <button
                className="key"
                onClick={() => change("retry", {}, { job_id: j.id }, j.rev, "已重新排队")}
              >
                重试
              </button>
            ) : (
              ["running", "pending", "retry_scheduled"].includes(j.status) && (
                <button
                  className="key"
                  disabled={j.cancel_requested}
                  onClick={() => change("cancel", {}, { job_id: j.id }, j.rev, "已请求取消")}
                >
                  取消
                </button>
              )
            )}
          </div>
        ))}
      </Result>
      <More res={jobs} />
    </>
  );
}
function Lane({ r }) {
  const [adjust, toggle] = useState(false),
    [value, set] = useState(r.interval_minutes);
  const Icon = {
    "rule-vault-sync": BookOpen,
    "rule-notion-sync": Cloud,
    "rule-encrypted-backup": ShieldCheck,
  }[r.rule_id];
  const save = (b) => change("schedule", b, { rule_id: r.rule_id }, r.rev);
  return (
    <div className={"machine " + bead(r)}>
      <div className="row">
        <Icon size={24} strokeWidth={1.5} />
        <div className="vent" />
        <span className="lamp">
          <i className={bead(r)} />
          {r.active_job_id
            ? "执行中"
            : r.conflict_count
              ? "待核对"
              : !r.credential_ready
                ? "未授权"
                : {
                    never_run: "尚未执行",
                    queued: "排队中",
                    ok: "已完成",
                    warn_conflict: "有分歧",
                    error: "失败",
                  }[r.last_status] || "暂无结果"}
        </span>
      </div>
      <h2>{laneNames[r.rule_id]}</h2>
      <small>上次运行 · {time(r.last_run_at)}</small>
      <div className="row knobs">
        <label>
          <button
            className="lever"
            role="switch"
            aria-label={"自动" + laneNames[r.rule_id]}
            aria-checked={r.enabled}
            onClick={() => save({ enabled: !r.enabled })}
          >
            <i />
          </button>
          {r.enabled ? "自动" : "手动"}
        </label>
        <button
          className="knob"
          onClick={() => {
            set(r.interval_minutes);
            toggle(!adjust);
          }}
        >
          <i style={{ transform: "rotate(" + Math.log2(r.interval_minutes) * 35 + "deg)" }} />
          {r.interval_minutes} 分钟
        </button>
      </div>
      {adjust && (
        <div className="actions">
          <input
            type="number"
            min={5}
            max={10080}
            aria-label="间隔分钟"
            value={value}
            onChange={(e) => set(+e.target.value)}
          />
          <button
            className="key"
            onClick={async () => {
              if (await save({ interval_minutes: value })) toggle(false);
            }}
          >
            应用
          </button>
        </div>
      )}
      <small>{r.enabled ? "下次 · " + time(r.next_due_at) : "自动运行已暂停"}</small>
      <button
        className="key full"
        disabled={!!r.active_job_id || !r.credential_ready}
        onClick={() => sync([r])}
      >
        只运行这项
      </button>
    </div>
  );
}
function VaultChoice({ row }) {
  const [opened, setOpen] = useState(false);
  const [submitted, job] = useState("");
  const path = { conflict_id: row.id };
  const review = useRead("vault_comparison", path, {}, opened);
  const ticket = useRead("job", { job_id: submitted }, {}, !!submitted);
  const entry = review.data;
  const panel = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    if (opened && entry) panel.current?.scrollIntoView({ block: "nearest" });
  }, [opened, entry?.id]);
  const active = submitted && !["failed", "cancelled", "completed"].includes(ticket.data?.status);
  async function resolve(resolution: string) {
    const result = await change(
      "resolve_vault",
      { resolution, comparison: entry.comparison },
      path,
      entry.rev,
      "已交给本机重新核对双方版本",
    );
    if (result) job(result.job_id);
    else void review.refetch();
  }
  return (
    <details
      ref={panel}
      className="vault-conflict"
      onToggle={(e) => {
        const value = e.currentTarget.open;
        setOpen(value);
        if (value && review.data) void review.refetch();
      }}
    >
      <summary>Obsidian · {entry?.label || row.label}</summary>
      {opened && (
        <Result res={review}>
          {entry && (
            <>
              <div className="row">
                <p>
                  {entry.reason}。
                  {entry.base_revision
                    ? "上次同步为第 " + entry.base_revision + " 版。"
                    : "旧笔记缺少共同版本。"}
                </p>
                <button className="text" onClick={() => review.refetch()}>
                  重新对照
                </button>
              </div>
              <div className="compare">
                <div>
                  <h4>本机 · 第 {entry.local_revision} 版</h4>
                  <p>{entry.local}</p>
                </div>
                <div>
                  <h4>Obsidian · {entry.body_only ? "正文" : "原始文件"}</h4>
                  <p>{entry.remote}</p>
                </div>
              </div>
              {entry.awaiting_approval && (
                <button className="text" onClick={() => desk().go("memory", undefined, "review")}>
                  这条已送审，去核对修改
                </button>
              )}
              {!entry.body_only && <p>正文边界或自动生成的部分有改动。需要保留片段时，请先在原端整理。</p>}
              {submitted && (
                <p>
                  {active
                    ? "正在核对版本…"
                    : ticket.data?.status === "completed"
                      ? "这次选择已处理。"
                      : "未能应用，请重新对照，两份内容都保留了。"}
                </p>
              )}
              <div className="actions">
                <button
                  className="key"
                  disabled={!!active || review.isFetching || !entry.can_keep_local}
                  onClick={() => resolve("keep_local")}
                >
                  保留本机，更新这一页
                </button>
                <button
                  className="key"
                  disabled={!!active || review.isFetching || !entry.can_accept_remote}
                  onClick={() => resolve("accept_remote")}
                >
                  {entry.needs_approval ? "将这次修改送审" : "采用 Obsidian 正文"}
                </button>
              </div>
            </>
          )}
        </Result>
      )}
    </details>
  );
}

function VaultHistory() {
  const [open, toggle] = useState(false);
  const [id, show] = useState("");
  const rows = usePages("vault_history", { limit: 8 }, {}, open);
  const detail = useRead("vault_record", { resolution_id: id }, {}, open && !!id);
  const decision = { keep_local: "保留本机", accept_remote: "采用手稿", request_approval: "送交审批" };
  return (
    <details
      className="vault-history"
      onToggle={(e) => {
        toggle(e.currentTarget.open);
        if (!e.currentTarget.open) show("");
      }}
    >
      <summary>查看 Obsidian 裁决记录</summary>
      {open && (
        <>
          <p>这里保留了做选择时的两份原文。送交审批的修改仍需本人同意。</p>
          <Result res={rows} hint="还没有裁决记录。">
            {rows.items.map((r) => (
              <div key={r.id}>
                <button
                  className="line"
                  aria-expanded={id === r.id}
                  onClick={() => show(id === r.id ? "" : r.id)}
                >
                  <b>{r.label}</b>
                  <span>{decision[r.decision]}</span>
                  <small>{time(r.decided_at)}</small>
                </button>
                {id === r.id && (
                  <Result res={detail}>
                    {detail.data && (
                      <div className="compare">
                        <div>
                          <h4>当时的本机稿 · 第 {r.local_revision} 版</h4>
                          <p>{detail.data.local}</p>
                        </div>
                        <div>
                          <h4>当时的 Obsidian 手稿</h4>
                          <p>{detail.data.remote}</p>
                        </div>
                      </div>
                    )}
                  </Result>
                )}
              </div>
            ))}
          </Result>
          <More res={rows} />
        </>
      )}
    </details>
  );
}

function BackupScope() {
  const scope = useRead("backup_scope");
  const v = scope.data;
  return (
    <Result res={scope}>
      {v && (
        <div className="line backup-scope">
          <div>
            <b>备份收件箱原稿</b>
            <p>手动和定时加密备份{v.include_inbox ? "会" : "不会"}包含 00-Inbox 里的原稿和附件。</p>
            <small>
              跳过隐藏项、链接、密钥文件和临时文件。
              {v.secondary && "另有第二份副本。"}
              {v.offsite && "已配置异地加密副本。"}
            </small>
          </div>
          <button
            className="lever"
            role="switch"
            aria-label="备份收件箱原稿"
            aria-checked={v.include_inbox}
            disabled={scope.isFetching}
            onClick={() =>
              change(
                "set_backup_scope",
                { include_inbox: !v.include_inbox },
                {},
                v.rev,
                v.include_inbox ? "后续备份不再包含原稿" : "下次加密备份会带上收件箱原稿",
              )
            }
          >
            <i />
          </button>
        </div>
      )}
    </Result>
  );
}

export function Sync() {
  const res = useRead("suite"),
    s = res.data;
  const [tab, pick] = useState(desk().place.tab || "jobs");
  const vault = useRead("vault"),
    notion = useRead("notion");
  const backups = usePages("backups", {}, {}, tab === "backups");
  const clash = usePages("mirror_conflicts", {}, {}, tab === "clash");
  const enabled = s?.items.filter((r) => r.enabled) || [];
  return (
    <main>
      <Head title="同步与备份" kicker="07 / 遥测仪表匣">
        <button className="key blue big" disabled={!enabled.length} onClick={() => sync(enabled)}>
          <RefreshCw size={17} />
          {enabled.length === 3 ? "一键全同步" : "运行已启用项"}
        </button>
      </Head>
      <Result res={res}>
        {s && !s.automation_enabled && <p>全局自动运行已暂停，仍可手动执行。</p>}
        <div className="machines">
          {s?.items.map((r) => (
            <Lane key={r.rule_id} r={r} />
          ))}
        </div>
      </Result>
      <section className="paper">
        <div className="row">
          <Tabs
            items={{ jobs: "任务回执", backups: "恢复点", clash: "镜像分歧", details: "同步范围" }}
            value={tab}
            set={pick}
          />
        </div>
        {tab === "jobs" ? (
          <Jobs />
        ) : tab === "backups" ? (
          <>
            <BackupScope />
            <Classic area="backups" label="在原生窗口核对目录与恢复" />
            <Result res={backups}>
              {backups.items.map((b) => (
                <div className="line" key={b.id}>
                  <b>
                    {time(b.created_at)} · {b.encrypted ? "已加密" : "未加密"}
                    <small>
                      {b.includes_inbox ? "原稿 " + b.inbox_file_count + " 份" : "未收录原稿"}
                      {b.inbox_skipped_count > 0 && " · 跳过 " + b.inbox_skipped_count + " 项"}
                    </small>
                  </b>
                  <small>
                    {b.verification_status === "verified"
                      ? "已校验"
                      : b.verification_status === "failed"
                        ? "校验失败"
                        : "未确认校验"}
                  </small>
                  <button
                    className="key"
                    disabled={!b.encrypted}
                    onClick={() => change("verify", {}, { backup_id: b.id }, undefined, "已提交校验")}
                  >
                    校验
                  </button>
                </div>
              ))}
            </Result>
            <More res={backups} />
          </>
        ) : tab === "clash" ? (
          <>
            <p>点开逐条核对。做决定之前，本机与镜像各自保留。</p>
            <Result res={clash} hint="没有需要核对的分歧。">
              {clash.items.map((r) =>
                r.provider === "vault" && ["memory", "knowledge"].includes(r.entity_type) ? (
                  <VaultChoice key={r.id} row={r} />
                ) : (
                  <details key={r.id}>
                    <summary>
                      {r.provider} · {r.label}
                    </summary>
                    {r.changes.map((d) => (
                      <blockquote key={d.field}>
                        <small>本机 · {d.field}</small>
                        <p>{d.before}</p>
                        <small>镜像</small>
                        <p>{d.after}</p>
                      </blockquote>
                    ))}
                    {r.can_keep_local ? (
                      <div className="actions">
                        {["keep_local", "accept_remote"].map((resolution, i) => (
                          <button
                            className="key"
                            key={i}
                            onClick={() =>
                              change(
                                "resolve_mirror",
                                { resolution },
                                { conflict_id: r.id },
                                r.rev,
                                "已提交单条核对",
                              )
                            }
                          >
                            {i ? "合入镜像改动" : "保留本机，更新此页"}
                          </button>
                        ))}
                      </div>
                    ) : (
                      <p>需要在原端手动核对，暂不覆盖。</p>
                    )}
                  </details>
                ),
              )}
            </Result>
            <More res={clash} />
            <VaultHistory />
          </>
        ) : (
          <>
            <p>
              本机笔记 {vault.data?.notes ?? "—"} 篇 · 收件 {vault.data?.inbox ?? "—"} 份
            </p>
            <p>
              Notion 已配置 {notion.data?.notion_sync_module_status || "—"} 个数据库，已有{" "}
              {notion.data?.total_sync_records ?? "—"} 项映射。最近同步于{" "}
              {time(notion.data?.last_synced_at)}。
            </p>
            <div className="actions">
              <button
                className="key"
                disabled={!notion.data?.notion_credential_configured}
                onClick={() => change("pull", {}, {}, undefined, "已提交拉取")}
              >
                拉取 Notion
              </button>
              <Classic area="notion" label="原生连接设置" />
            </div>
          </>
        )}
      </section>
    </main>
  );
}
const permission = {
  read: "只读",
  candidate_submission: "提交候选",
  metadata_update: "修改元数据",
  admin: "管理",
};
export function Signals() {
  const [tab, pick] = useState("activity"),
    [client, choose] = useState(""),
    [decision, filter] = useState("");
  const tools = useRead("tools"),
    sessions = usePages("agents");
  const res = usePages("activity", { client: client || undefined, decision: decision || undefined });
  return (
    <main>
      <Head title="信号桥" kicker="08 / 跨 AI 共享">
        <Radio size={27} />
      </Head>
      <div className="radios">
        {["Antigravity", "Codex", "Gemini", "ChatGPT"].map((k, i) => (
          <button
            key={k}
            className="radio"
            aria-pressed={client === k}
            style={{ "--hue": colors[i] } as any}
            onClick={() => {
              choose(k === client ? "" : k);
              pick("activity");
            }}
          >
            <i />
            <b>{k}</b>
            <span />
          </button>
        ))}
      </div>
      <section className="paper">
        <div className="row">
          <Tabs
            items={{
              activity: "读写足迹",
              tools: "工具权限 · " + (tools.data?.length ?? "—"),
              agents: "会话",
            }}
            value={tab}
            set={pick}
          />
          {tab === "activity" && (
            <select value={decision} aria-label="筛选结果" onChange={(e) => filter(e.target.value)}>
              <option value="">所有结果</option>
              <option value="blocked">被拦截</option>
              <option value="pending">待确认</option>
              <option value="failed">失败</option>
            </select>
          )}
        </div>
        {tab === "activity" ? (
          <>
            <Result res={res} hint="还没收到匹配的活动。工具进程重启后才会记录新调用。">
              {res.items.map((a) => (
                <div className="line" key={a.id}>
                  <small>{time(a.at)}</small>
                  <b>
                    {a.client} · {a.tool}
                  </b>
                  <span>
                    需要{permission[a.required]} / 授予{permission[a.granted]}
                  </span>
                  <small>{a.duration_ms} ms</small>
                  <strong>
                    {{ allowed: "通过", blocked: "已拦截", pending: "待确认", failed: "失败" }[a.decision]}
                  </strong>
                </div>
              ))}
            </Result>
            <More res={res} />
          </>
        ) : tab === "tools" ? (
          <Result res={tools}>
            {tools.data?.map((t) => (
              <div className="line" key={t.name}>
                <b>{t.name}</b>
                <small>{permission[t.min_permission]}</small>
              </div>
            ))}
          </Result>
        ) : (
          <>
            <Result res={sessions}>
              {sessions.items.map((s) => (
                <div className="line" key={s.id}>
                  <b>{s.client}</b>
                  <small>
                    {time(s.started_at)} · {s.ended_at ? time(s.ended_at) : "未记录结束"}
                  </small>
                </div>
              ))}
            </Result>
            <More res={sessions} />
          </>
        )}
      </section>
    </main>
  );
}
function Costs({ system }) {
  const cost = useRead("usage"),
    d = cost.data;
  return (
    <Result res={cost}>
      {d && (
        <>
          <h3>本次运行的 AI 预算</h3>
          {["daily", "monthly"].map((k, i) => (
            <div className="job" key={k}>
              <b>{i ? "本月" : "今天"} · UTC</b>
              <progress max={d[k + "_limit_usd"] || 1} value={d[k + "_spend_usd"]} />
              <span>
                $ {d[k + "_spend_usd"].toFixed(4)} / {d[k + "_limit_usd"]}
              </span>
            </div>
          ))}
          <p>
            本月请求 {d.total_calls} 次，其中重试 {d.retry_calls} 次，失败 {d.failed_calls} 次。 实际报告 $
            {d.monthly_actual_usd.toFixed(4)} · 估算 ${d.monthly_estimated_usd.toFixed(4)}
          </p>
          {!!d.unconfirmed_calls && <p>有 {d.unconfirmed_calls} 次没有明确账单，暂按估算占用预算。</p>}
          <p>
            单次上限 {d.per_task_max_tokens} 个词元。{d.budget_paused ? "预算已暂停。" : ""}
            限额和模型选择在本进程内生效。
          </p>
          <InlineEdit
            label="调整限额"
            fullPayload
            initial={d}
            fields={[
              ["daily_limit_usd", "每天 · 美元", "number", true],
              ["monthly_limit_usd", "每月 · 美元", "number", true],
              ["per_task_max_tokens", "单次词元上限", "number", true],
            ]}
            revision={d.rev}
            onSave={(b, r) => change("budget", b, {}, r, "本次运行限额已调整")}
          />
          {system?.models.map((m) => (
            <div className="line" key={m.provider}>
              <b>
                {m.provider} · {m.current_model}
              </b>
              <InlineEdit
                label="切换"
                initial={{ model: m.current_model }}
                revision={m.rev}
                fields={[["model", "模型", Object.fromEntries(m.available_models.map((v) => [v, v]))]]}
                onSave={(b, r) =>
                  change("switch", { ...b, provider: m.provider }, {}, r, "本进程模型已切换")
                }
              />
            </div>
          ))}
        </>
      )}
    </Result>
  );
}
export function Operations() {
  const [tab, pick] = useState(desk().place.tab || "system"),
    sys = useRead("system"),
    s = sys.data;
  const checks = useRead("diagnostics", {}, { check_db_integrity: true }, tab === "check");
  const sources = usePages("sources", {}, {}, tab === "sources"),
    logs = usePages("logs", {}, {}, tab === "logs");
  const rules = useRead("rules", {}, {}, tab === "sources");
  const simple = useDesk((s) => s.simple);
  return (
    <main>
      <Head title="检修抽屉" kicker="09 / 本机设置">
        <Classic />
      </Head>
      <Tabs
        items={{
          system: "本机状态",
          usage: "模型与预算",
          jobs: "任务队列",
          sources: "来源与规则",
          logs: "脱敏日志",
          check: "诊断",
        }}
        value={tab}
        set={pick}
      />
      <section className="paper">
        {tab === "system" ? (
          <Result res={sys}>
            {s && (
              <>
                <h2>
                  {s.app_name} · {s.version}
                </h2>
                <p>
                  已应用 {s.migrations.length} 项迁移 · 后台任务
                  {s.job_worker_running ? "正在运行" : "由其他进程处理或已暂停"} · 文件监听
                  {s.file_monitor_running ? "已启动" : "已暂停"}
                </p>
                <button className="key" onClick={() => useDesk.setState({ simple: !simple })}>
                  {simple ? "恢复完整动效" : "精简动效"}
                </button>
                <h4>授权状态</h4>
                {Object.keys(s.configured).map((k) => (
                  <div className="line" key={k}>
                    <LockKeyhole size={15} />
                    <b>{k}</b>
                    <small>{s.configured[k] ? "已设置" : "还没设置"}</small>
                  </div>
                ))}
                <Classic label="在原生窗口管理凭据" area="ai" />
              </>
            )}
          </Result>
        ) : tab === "jobs" ? (
          <Jobs />
        ) : tab === "usage" ? (
          <Costs system={s} />
        ) : tab === "sources" ? (
          <>
            <Classic area="github" label="在原生窗口登记来源" />
            <Result res={sources}>
              {sources.items.map((r) => (
                <div className="line" key={r.id}>
                  <b>{r.label}</b>
                  <small>{r.pending_count} 项待整理</small>
                  <button
                    className="key"
                    disabled={!r.enabled || r.source_type !== "local_directory"}
                    onClick={() =>
                      change("scan", { source_id: r.id, incremental: true }, {}, undefined, "扫描已排队")
                    }
                  >
                    增量扫描
                  </button>
                </div>
              ))}
            </Result>
            <More res={sources} />
            <h4>自动化规则</h4>
            {rules.data?.map((r) => (
              <div className="line" key={r.rule_id}>
                <b>{r.name}</b>
                <small>{r.interval_minutes} 分钟</small>
                <button
                  className="key"
                  onClick={() => change("toggle", { enabled: !r.enabled }, { rule_id: r.rule_id }, r.rev)}
                >
                  {r.enabled ? "停用" : "启用"}
                </button>
              </div>
            ))}
          </>
        ) : tab === "logs" ? (
          <>
            <Result res={logs}>
              {logs.items.map((r, i) => (
                <div className="line" key={i}>
                  <small>
                    {time(r.at)} · {r.level}
                  </small>
                  <span>{r.message}</span>
                </div>
              ))}
            </Result>
            <More res={logs} />
          </>
        ) : (
          <>
            <button
              className="key"
              onClick={async () => {
                const r = await change("export");
                if (r) say("已导出到日志目录的 diagnostics / " + r.filename);
              }}
            >
              导出无正文诊断摘要
            </button>
            <Result res={checks}>
              {checks.data?.map((r) => (
                <div className="line" key={r.name}>
                  <b>{r.name}</b>
                  <small>{r.message}</small>
                </div>
              ))}
            </Result>
          </>
        )}
      </section>
    </main>
  );
}
