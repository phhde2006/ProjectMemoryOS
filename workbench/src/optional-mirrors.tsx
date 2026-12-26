import { useEffect, useState } from "react";
import { ChevronDown, History, RefreshCw } from "lucide-react";
import { change, db, desk, time, useDesk, usePages, useRead, type Row } from "./bridge";
import { More, Result } from "./ui";
import "./optional-mirrors.css";

type Provider = "vault" | "notion";
type PanelProps = { provider: Provider; blocked: boolean };
type Resolution = "keep_local" | "accept_remote";
const names = { vault: "Obsidian", notion: "Notion" };
const decisions = { keep_local: "保留本机", accept_remote: "采用手稿", request_approval: "送交审批" };
const fields = {
  description: "项目说明", status: "项目状态", content: "正文",
  applicable_conditions: "适用条件", limitations: "局限性",
};
const kinds = {
  projects: "项目", project: "项目", knowledge: "知识", memory: "记忆", assets: "素材",
  versions: "版本", validation_records: "验证记录", sources: "来源", person: "人脉", source: "笔记",
};

function labelFor(row: Row) {
  // 后端没有标题时只给出类别和短编号。保留已有标题，不补充完整记录编号。
  const prefix = row.entity_type + " · ";
  return row.label === prefix + row.entity_id.slice(-8) && Object.hasOwn(kinds, row.entity_type)
    ? kinds[row.entity_type] + " · " + row.label.slice(prefix.length) : row.label;
}

function Pair({ local, remote, left, right }: {
  local: string; remote: string; left: string; right: string;
}) {
  return <div className="mirror-pair">
    {[[left, local], [right, remote]].map(([caption, text]) => <div key={caption}>
      <h4>{caption}</h4>
      <div className="mirror-body" role="region" aria-label={caption} tabIndex={0}>
        {text || <small>空白</small>}
      </div>
    </div>)}
  </div>;
}

function VaultHistory() {
  const [open, setOpen] = useState(false);
  const [selected, select] = useState("");
  const history = usePages("vault_history", { limit: 8 }, {}, open);
  const detail = useRead("vault_record", { resolution_id: selected }, {}, open && !!selected);
  return <details className="vault-history" onToggle={e => {
    setOpen(e.currentTarget.open);
    if (!e.currentTarget.open) select("");
  }}>
    <summary className="mirror-heading" data-collapsible="" aria-expanded={open}>
      <History size={16} aria-hidden/><strong>查看 Obsidian 裁决记录</strong><ChevronDown size={16} aria-hidden/>
    </summary>
    {open && <div className="mirror-archive">
      <div className="console-between">
        <small>展开可查看裁决时的两份正文。送审记录还需在修改审批中确认。</small>
        <button type="button" className="text" disabled={history.isFetching}
          onClick={() => void history.refetch()}>刷新记录</button>
      </div>
      {history.isError && history.data && <p role="alert">未能刷新，以下为上次读取的记录。</p>}
      <Result res={history} hint="还没有裁决记录。">
        {history.items.map(row => <div key={row.id}>
          <button type="button" className="mirror-record" data-collapsible="" data-row=""
            data-focus-key={"vault-history-" + row.id} aria-expanded={selected === row.id}
            onClick={() => select(selected === row.id ? "" : row.id)}>
            <strong>{row.label}</strong><span>{decisions[row.decision]}</span>
            <time>{time(row.decided_at)}</time><ChevronDown size={16} aria-hidden/>
          </button>
          {selected === row.id && <Result res={detail}>
            {detail.data && <Pair left={"当时的本机稿 · 第 " + row.local_revision + " 版"}
              right="当时的 Obsidian 手稿" local={detail.data.local} remote={detail.data.remote}/>}
          </Result>}
        </div>)}
      </Result>
      <More res={history}/>
    </div>}
  </details>;
}

function MirrorConflict({ provider, row, blocked, refresh }: PanelProps & {
  row: Row; refresh: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [submitted, setSubmitted] = useState("");
  const isVault = provider === "vault";
  const supported = isVault ? ["knowledge", "memory"].includes(row.entity_type)
    : ["projects", "knowledge"].includes(row.entity_type) && row.changes.length > 0;
  const path = { conflict_id: row.id };
  const review = useRead("vault_comparison", path, {}, open && isVault && supported);
  const ticket = useRead("job", { job_id: submitted }, {}, !!submitted);
  const offline = useDesk(s => s.offline);
  const running = !!submitted && !["completed", "failed", "cancelled"].includes(ticket.data?.status);
  const entry = isVault ? review.data : row;
  const stale = isVault && !!entry && (entry.id !== row.id || entry.rev !== row.rev || review.isError);
  const readOnly = blocked || running || !supported || !entry || stale || (isVault && review.isFetching);

  // 不依赖窗口始终收到任务通知。回执结束后重新读取分歧和历史，避免沿用旧对照。
  useEffect(() => {
    if (!submitted || offline) return;
    if (!running) {
      void db.invalidateQueries({ queryKey: ["mirror_conflicts"] });
      if (isVault) {
        void db.invalidateQueries({ queryKey: ["vault_history"] });
        void db.invalidateQueries({ queryKey: ["vault_comparison", { conflict_id: row.id }] });
      }
      return;
    }
    if (ticket.isError) return;
    const timer = window.setInterval(() => void ticket.refetch({ cancelRefetch: false }), 2500);
    return () => window.clearInterval(timer);
  }, [submitted, running, offline, isVault, row.id, ticket.isError, ticket.refetch]);

  function compare() {
    refresh();
    if (isVault && supported) void review.refetch();
  }

  async function resolve(resolution: Resolution) {
    if (readOnly || !entry["can_" + resolution]) return;
    // 只提交本条的版本和决定。工作台原生层另行核对并向用户确认。
    const result = isVault
      ? await change("resolve_vault", { resolution, comparison: entry.comparison }, path, entry.rev,
        "已提交这一条 Obsidian 裁决，正在核对双方版本")
      : await change("resolve_mirror", { resolution }, path, row.rev,
        "已提交这一条 Notion 裁决，正在核对双方版本");
    if (result?.job_id) setSubmitted(result.job_id);
    else compare();
  }

  return <details className={"mirror-conflict " + (isVault ? "vault-conflict" : "notion-conflict")}
    onToggle={e => {
      setOpen(e.currentTarget.open);
      if (e.currentTarget.open && isVault && supported && review.data) void review.refetch();
    }}>
    <summary className="mirror-heading" data-collapsible="" aria-expanded={open}
      data-focus-key={"mirror-" + provider + "-" + row.id}>
      <strong>{labelFor(row)}</strong>
      {running ? <small>正在核对</small> : row.observed_at ? <time>{time(row.observed_at)}</time> : null}
      <ChevronDown size={16} aria-hidden/>
    </summary>
    {open && <div className="mirror-review">
      {!supported ? <p>没有可用于单条裁决的对照，请在原端手动核对。两份内容均保留。</p>
        : isVault ? <Result res={review}>
          {entry && <>
            <div className="console-between">
              <span>{entry.reason && <strong>{entry.reason}　</strong>}
                {entry.base_revision != null ? "上次同步为第 " + entry.base_revision + " 版。" : "没有共同版本记录。"}</span>
              <button type="button" className="text" onClick={compare}
                disabled={review.isFetching || running}>重新对照</button>
            </div>
            {stale && <p className="console-warn" role="alert">当前对照已失效，请重新对照后再选择。</p>}
            <Pair left={"本机 · 第 " + entry.local_revision + " 版"}
              right={entry.body_only ? "Obsidian · 正文" : "Obsidian · 原始文件"}
              local={entry.local} remote={entry.remote}/>
            {!entry.body_only && <p>正文边界或自动生成的部分有变动。如需保留片段，请先在 Obsidian 中整理。</p>}
            {entry.awaiting_approval && <p>这次修改已送审，保留本机稿会撤回待审修改。
              <button type="button" className="text" onClick={() => desk().go("memory", undefined, "review")}>
                查看修改审批</button></p>}
          </>}
        </Result> : <>
          <small>以下是本机保存的字段对照。选择后将重新核对这一页的版本。</small>
          {row.changes.map((item, i) => <div key={i} className="mirror-field">
            <strong>{Object.hasOwn(fields, item.field) ? fields[item.field] : "其他字段"}</strong>
            <Pair left="本机" right="Notion" local={item.before} remote={item.after}/>
          </div>)}
        </>}
      {submitted && <div role="status" className="mirror-receipt">
        {ticket.isError ? <>暂时无法读取任务回执，请先确认处理结果。
          <button type="button" className="text" onClick={() => void ticket.refetch()}>刷新回执</button></>
          : running ? "正在核对双方版本…"
          : ticket.data?.status !== "completed" ? "这次裁决未完成，请重新核对双方版本。"
          : ticket.data?.resolution === "request_approval" ? "已送到修改审批。"
          : ticket.data?.outcome === "warning" ? "任务已结束，仍需核对分歧。" : "这次裁决已处理。"}
      </div>}
      {supported && entry && <div className="console-actions mirror-actions">
        {entry.can_keep_local || entry.can_accept_remote ? <>
          <button type="button" className="key" data-write="" disabled={readOnly || !entry.can_keep_local}
            onClick={() => void resolve("keep_local")}>保留本机，更新这一页</button>
          <button type="button" className="key" data-write="" disabled={readOnly || !entry.can_accept_remote}
            onClick={() => void resolve("accept_remote")}>
            {isVault ? entry.needs_approval ? "将这次修改送审" : "采用 Obsidian 正文" : "采用 Notion 字段"}
          </button>
        </> : <small>当前无法自动应用这项裁决，请在原端核对。</small>}
      </div>}
    </div>}
  </details>;
}

export function MirrorPanel({ provider, blocked }: PanelProps) {
  const rows = usePages("mirror_conflicts", { provider, limit: 12 });
  const unavailable = useDesk(s => s.busy || s.offline || s.locked);
  const items = rows.items.filter(row => row.provider === provider);
  const mismatch = items.length !== rows.items.length;
  const refresh = () => void rows.refetch();
  return <section key={provider} className="optional-mirrors" data-provider={provider}
    aria-label={names[provider] + " 镜像分歧"}>
    <div className="console-between">
      <h3>镜像分歧{!mismatch && rows.total != null && <span> · {rows.total}</span>}</h3>
      <button type="button" className="text" disabled={rows.isFetching} onClick={refresh}>
        <RefreshCw size={15} aria-hidden/>{rows.isFetching ? "刷新中…" : "刷新分歧"}</button>
    </div>
    {mismatch || (rows.isError && rows.data)
      ? <p className="console-warn" role="alert">分歧列表未能完整更新，请刷新后再裁决。</p>
      : !!items.length && <small>{blocked ? "当前仅可查阅本机已有的分歧。"
        : "逐条展开核对。确认前，本机和 " + names[provider] + " 各自保留原稿。"}</small>}
    <Result res={rows} hint="没有需要核对的分歧。">
      {items.map(row => <MirrorConflict key={row.id} provider={provider} row={row} refresh={refresh}
        blocked={blocked || unavailable || rows.isFetching || rows.isError || mismatch}/>)}
    </Result>
    <More res={rows}/>
    {provider === "vault" && <VaultHistory/>}
  </section>;
}
