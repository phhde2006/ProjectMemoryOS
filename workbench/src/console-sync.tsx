import { useEffect, useState, type KeyboardEvent, type ReactNode } from "react";
import {
  AlertTriangle, CalendarDays, Check, ChevronDown, Circle, Clock3, Cloud, CloudUpload, Download,
  History, LoaderCircle, RefreshCw, ShieldCheck, X,
} from "lucide-react";
import { change, desk, native, protect, time, useDesk, usePages, useRead, type Row } from "./bridge";
import { More, Result, Tabs } from "./ui";

// 返回栈只保存筛选枚举、展开条目的不透明编号，正文和输入草稿都不进入导航状态。
export function useConsoleState(initial: string) {
  const place = useDesk((s) => s.place);
  const [tab, expanded = "", client = "", decision = ""] =
    place.filters?.[0] === "console" ? place.filters.slice(1) : [place.tab || initial];
  const state = { tab, expanded, client, decision };
  return [state, (patch: Partial<typeof state>) => {
    const next = { ...state, ...patch };
    useDesk.setState((s) => ({
      place: { ...s.place, filters: ["console", next.tab, next.expanded, next.client, next.decision] },
    }));
  }] as const;
}

export function formatBytes(value: unknown) {
  if (typeof value !== "number" || !Number.isFinite(value)) return "未记录";
  const n = Math.min(4, Math.max(0, Math.floor(Math.log(Math.max(1, value)) / Math.log(1024))));
  return (value / 1024 ** n).toFixed(n ? 1 : 0) + " " + ["B", "KiB", "MiB", "GiB", "TiB"][n];
}

export function Toggle({ label, checked, disabled = false, action, write = true }) {
  return (
    <button type="button" role="switch" className="console-switch" aria-checked={checked}
      data-write={write ? "" : undefined} disabled={disabled} aria-label={label} onClick={action}>
      <span><i /></span>
    </button>
  );
}

type Tone = "ok" | "warn" | "danger" | "conflict" | "busy" | "neutral";
export function Badge({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  const Icon = { ok: Check, warn: Circle, danger: X, conflict: AlertTriangle, busy: LoaderCircle, neutral: Clock3 }[tone];
  return <span className={"console-badge tone-" + tone}><Icon size={14} aria-hidden />{children}</span>;
}

export function rowKeys(e: KeyboardEvent<HTMLElement>, collapse?: () => void) {
  if (e.nativeEvent.isComposing || e.nativeEvent.keyCode === 229 || e.altKey || e.ctrlKey || e.metaKey) return;
  if (e.key === "Escape" && collapse) {
    e.preventDefault();
    e.stopPropagation();
    collapse();
    return;
  }
  if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
  const parent = e.currentTarget.closest("[data-console-list]");
  if (!parent) return;
  const nodes = Array.from(parent.querySelectorAll<HTMLElement>("[data-console-row]"));
  const next = nodes[nodes.indexOf(e.currentTarget) + (e.key === "ArrowDown" ? 1 : -1)];
  if (next) {
    e.preventDefault();
    next.focus();
  }
}

const jobNames = {
  wiki_ingest: "整理手稿", backup: "本地加密备份", vault_sync: "Obsidian 同步", notion_sync: "Notion 同步",
  incremental_scan: "增量扫描", initial_directory_scan: "首次扫描", inbox_process: "处理收件箱",
  periodic_review: "复盘", automation_tick: "自动巡检", asset_classification: "整理素材",
  integrity_verification: "完整性检查",
};
const jobStates = {
  pending: "等待", running: "运行中", retry_scheduled: "等待重试", completed: "成功",
  cancelled: "已取消", failed: "失败",
};
const countLabels = {
  created: "新增", updated: "更新", synced: "同步", imported: "导入", exported: "导出",
  skipped: "跳过", conflicts: "冲突", blocked: "拦截", failed: "失败", files: "文件",
};
const finished = ["failed", "cancelled", "completed"];
function elapsed(row: Row, now = Date.now()) {
  if (!row.started_at) return "未记录";
  const end = row.completed_at || (finished.includes(row.status) ? row.updated_at : undefined);
  const seconds = Math.max(0, Math.floor(((end ? Date.parse(end) : now) - Date.parse(row.started_at)) / 1000));
  if (!Number.isFinite(seconds)) return "未记录";
  return seconds >= 60 ? Math.floor(seconds / 60) + " 分 " + seconds % 60 + " 秒" : seconds + " 秒";
}
function jobLabel(job: Row) {
  if (job.google_drive) return "Google 云端硬盘";
  if (job.operation === "verify") return "本机恢复点校验";
  return jobNames[job.job_type] || "后台任务";
}
function direction(job: Row) {
  if (job.operation === "verify") return "本机校验加密归档";
  if (job.google_drive) return "本机密文 → Google 云端硬盘";
  if (job.job_type === "vault_sync") return "本机资料 ↔ Obsidian 笔记库";
  if (job.job_type === "notion_sync") return job.operation === "pull" ? "读取 Notion 变更" : "同步 Notion 镜像";
  if (job.job_type === "backup") return "本机资料 → 本地加密归档";
}
function JobBadge({ job }: { job: Row }) {
  const warning = job.outcome === "warning";
  const tone: Tone = job.status === "failed" ? "danger" : warning ? "warn" :
    job.status === "completed" ? "ok" : job.status === "running" ? "busy" : "neutral";
  return <Badge tone={tone}>{job.cancel_requested && !finished.includes(job.status) ? "正在取消" :
    warning ? "需核对" : jobStates[job.status] || "未记录"}</Badge>;
}

function JobDetail({ job }: { job: Row }) {
  const busy = useDesk((s) => s.busy);
  const scope = typeof job.include_inbox_once === "boolean" ? job.include_inbox_once : job.includes_inbox;
  const counts = Object.entries(countLabels).filter(([key]) => typeof job.counts?.[key] === "number");
  const retryable = job.can_retry && job.operation !== "resolve";
  const needsScope = !job.can_retry && job.operation === "backup" && ["failed", "cancelled"].includes(job.status);
  const reviewBackup = () => desk().go("sync", undefined, "options",
    job.google_drive ? undefined : ["console","options","","rule-encrypted-backup"]);
  return (
    <div className="console-expanded">
      <div className="console-meta">
        {direction(job) && <span>方向　{direction(job)}</span>}
        <span>开始　<time>{time(job.started_at)}</time></span>
        <span>结束　<time>{time(job.completed_at)}</time></span>
        <span>请求 ID　<code>{job.request_short || "未记录"}</code></span>
        {job.next_retry_at && <span>下次重试　<time>{time(job.next_retry_at)}</time></span>}
        {typeof scope === "boolean" && <span>收件箱原稿　{scope ? "包含" : "不包含"}
          {typeof job.include_inbox_once === "boolean" && "（仅本次）"}</span>}
      </div>
      {(counts.length > 0 || ["sync", "pull"].includes(job.operation)) && <div className="console-meta receipt-counts">
        {counts.map(([key, label]) => <span key={key}>{label} <code>{job.counts[key]}</code></span>)}
        {["sync", "pull"].includes(job.operation) &&
          ["created", "updated", "skipped", "conflicts"].filter((k) => typeof job.counts?.[k] !== "number")
            .map((k) => <span key={k}>{countLabels[k]}数未记录</span>)}
      </div>}
      {job.status === "failed" && <p className="console-danger">
        {job.message}
      </p>}
      {job.outcome === "warning" && <p>任务已结束，仍有需要核对的记录。</p>}
      {needsScope && <p>如需再次备份，请重新确认收件箱原稿的范围。</p>}
      <div className="console-actions">
        {needsScope && <button className="key" onClick={reviewBackup}>查看备份范围</button>}
        {retryable && <button className="key" data-write="" disabled={busy}
          onClick={() => change("retry", {}, { job_id: job.id }, job.rev, "已重新排队，请查看回执")}>重试任务</button>}
        {!finished.includes(job.status) && <button className="key" disabled={busy || job.cancel_requested}
          data-write="" onClick={() => change("cancel", {}, { job_id: job.id }, job.rev, "已请求取消任务")}>取消任务</button>}
      </div>
    </div>
  );
}

export function Jobs({ expanded, select, channel = "" }: {
  expanded: string; select: (value: string) => void; channel?: string;
}) {
  const jobs = usePages("jobs", channel ? { channel, limit: 50 } : { current_only: true, limit: 50 });
  const running = jobs.items.some(j => !finished.includes(j.status));
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => void jobs.refetch(), 2500);
    return () => window.clearInterval(timer);
  }, [running, jobs.refetch]);
  return (
    <div data-console-list="" className="console-jobs">
      <div className="console-subhead">
        <span>{channel ? "任务回执" : "本机后台任务"}</span>
        <button className="text" disabled={jobs.isFetching} onClick={() => jobs.refetch()}>刷新状态</button>
      </div>
      <small className="queue-note">{channel ? "仅显示此方式的任务。展开可查看执行结果和详情。" : "展开任务可查看回执、取消未完成的任务或重试。"}</small>
      <Result res={jobs} hint={channel ? "这项方式还没有执行记录。" : "目前没有后台任务。"}>
        {jobs.items.map((job) => {
          const open = job.id === expanded;
          return <div className="console-job-wrap" key={job.id}>
            <button className="console-job" data-console-row="" data-collapsible="" data-focus-key={"job-" + job.id}
              aria-expanded={open} onClick={() => select(open ? "" : job.id)}
              onKeyDown={(e) => rowKeys(e, open ? () => select("") : undefined)}>
              <time>{time(job.updated_at)}</time>
              <strong>{jobLabel(job)}</strong>
              <JobBadge job={job} />
              {finished.includes(job.status) ? <span>耗时 {elapsed(job)}</span> :
                <progress aria-label="任务进度" value={job.progress} max={1} />}
              <span className="console-link">{open ? "收起详情" : "查看详情"}<ChevronDown size={16} /></span>
            </button>
            {open && <JobDetail job={job} />}
          </div>;
        })}
      </Result>
      <More res={jobs} />
    </div>
  );
}


const driveSteps = {
  waiting:"排队中", encrypting:"正在本机加密并校验", verified:"本机校验通过",
  uploading:"正在上传密文", uploaded:"云端已接收", authorization:"授权或范围需要确认",
  verify_failed:"校验失败，未上传", backup_failed:"本机备份失败", upload_failed:"上传未完成",
  cancelled:"已取消", failed:"任务未完成",
};
const frequencyChoices = [[60,"每小时"],[360,"每 6 小时"],[1440,"每天"],[10080,"每周"]] as const;
function frequency(value: number) {
  return frequencyChoices.find(([n])=>n===value)?.[1] || "每 "+value+" 分钟";
}
export function timestamp(value?:string) {
  return value ? new Date(value).toLocaleString("zh-CN",{year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit"}) : "—";
}
export function DriveMark(){
  return <svg className="drive-symbol" viewBox="0 0 72 64" aria-hidden="true">
    <path fill="#188038" d="M24 1h24L36 22H12Z"/>
    <path fill="#34a853" d="M24 1 0 43l12 20 24-41Z"/>
    <path fill="#fbbc04" d="M48 1H24l24 42h24Z"/>
    <path fill="#ea4335" d="M24 1h24L36 22Z"/>
    <path fill="#4285f4" d="M0 43h72L60 63H12Z"/>
    <path fill="#1967d2" d="M0 43h24L12 63Z"/>
    <path fill="#f9ab00" d="M48 43h24L60 63Z"/>
  </svg>;
}
function ReceiptBadge({row}) {
  if(row.recovered_at)return <Badge tone="ok">已补验云端</Badge>;
  if(row.verified_existing)return <Badge tone="ok">云端已核验</Badge>;
  const tone:Tone=row.status==="failed"?"danger":row.status==="cancelled"?"warn":
    row.status==="completed" && row.stage==="uploaded"?"ok":row.status==="running"?"busy":"neutral";
  return <Badge tone={tone}>{driveSteps[row.stage] || jobStates[row.status]}</Badge>;
}
function DriveReceipts({expanded,select,state,pick,repair,blocked}) {
  const receipts=usePages("drive_receipts",{limit:40});
  const activity=state.latest?.status;
  useEffect(()=>{
    if(!activity)return;
    void receipts.refetch();
    if(!state.active_job_id)return;
    const timer=window.setInterval(()=>void receipts.refetch(),4500);
    return ()=>window.clearInterval(timer);
  },[activity,state.active_job_id,receipts.refetch]);
  return <section data-console-list="" className="drive-receipts">
    <div className="console-between"><h3>备份回执</h3>
      <button className="text" disabled={receipts.isFetching} onClick={()=>void receipts.refetch()}><RefreshCw size={15}/>刷新</button>
    </div>
    <p>本机保留每次云端备份的结果。断开连接后仍可查阅历史回执。</p>
    <Result res={receipts} hint="还没有云端备份回执。完成首次备份后，可以在这里核对时间与大小。">
      {receipts.items.map(row=>{
        const open=row.job_id===expanded;
        return <div className="console-job-wrap" key={row.job_id}>
          <button className="console-job drive-receipt" data-console-row="" data-focus-key={"drive-"+row.job_id}
            aria-expanded={open} onClick={()=>select(open?"":row.job_id)}
            onKeyDown={e=>rowKeys(e,open?()=>select(""):undefined)}>
            <time>{timestamp(row.created_at)}</time>
            <strong>{row.retry_of?"核验与补传":row.automatic?"自动备份":"手动备份"}</strong>
            <ReceiptBadge row={row}/>
            <code>{row.size_bytes==null?"—":formatBytes(row.size_bytes)}</code>
            <span className="console-link">{open?"收起":"详情"}<ChevronDown size={16}/></span>
          </button>
          {open && <div className="console-expanded">
            <div className="console-meta">
              <span>{row.same_connection?"当前授权":"之前的授权"}</span>
              <span>发起时间　<time>{timestamp(row.created_at)}</time></span>
              <span>完成时间　<time>{timestamp(row.completed_at)}</time></span>
              <span>任务编号　<code>{row.job_id.slice(0,8)}</code></span>
            </div>
            <p>范围包括本机数据库{row.include_private_identity?"、加密个人资料":""}{row.include_cas?"、托管素材":""}{row.include_inbox?"、收件箱原稿":""}。</p>
            {row.retry_of && <p>原任务　<code>{row.retry_of.slice(0,8)}</code>　沿用原密文，没有重新打包。</p>}
            {row.stage==="uploaded" && <p>{row.verified_existing?"云端已有相同归档，未重复上传。":""}云端文件大小和 SHA-256 均与本机归档一致。</p>}
            {row.stage==="upload_failed" && (row.recovered_at ?
              <p>首次传输未取得回执。已于 {timestamp(row.recovered_at)} 补验通过，原任务记录保留。</p> :
              <>
                <p className="console-danger">{row.issue_message || "本次传输未取得有效的云端回执，已保留本机恢复点。"}</p>
                {row.same_connection && row.backup_id && !row.retry_of &&
                  <button className="key" disabled={blocked||!!state.active_job_id} onClick={()=>repair(row.job_id)}>
                    <RefreshCw size={15}/>核验并补传原归档
                  </button>}
              </>)}
            {row.stage==="authorization" && <p>连接或备份范围已更改。请先核对当前授权和备份计划。</p>}
            {row.backup_id && <button className="text" onClick={()=>pick("restore")}>本次归档已在本机通过校验，查看恢复点</button>}
            {!finished.includes(row.status) && <progress aria-label="当前任务进度" value={row.progress} max={1}/>}
          </div>}
        </div>;
      })}
      <More res={receipts}/>
    </Result>
  </section>;
}

function DriveSettings({state,blocked,pick}) {
  const [minutes,select]=useState<number>(state.interval_minutes);
  useEffect(()=>select(state.interval_minutes),[state.interval_minutes,state.rev]);
  const canEnable=state.connected && state.automation_enabled;
  const waiting=state.enabled && (state.scope_changed || !canEnable);
  const changed=minutes!==state.interval_minutes;
  async function setPlan(enabled:boolean) {
    const result=await change("drive_schedule",{
      enabled, interval_minutes:minutes, backup_scope_rev:state.backup_scope_rev,
    },{},state.rev,enabled?"自动备份计划已保存":"自动备份已关闭");
    if(result)select(result.interval_minutes);
  }
  return <>
    <div className="console-setting drive-auto">
      <div><h3>自动备份</h3>
        <p>{waiting?"当前计划已暂停。重新确认授权和范围后才能继续。":
          !state.automation_enabled?"后台自动化已停用。仍可手动发起备份。":
          !state.connected?"连接 Google 云端硬盘后可以启用自动备份。":
          state.enabled?"工作台运行期间按计划创建加密副本。到期时若工作台未运行，下次启动后补做一次。":
          "选择频率，再开启自动备份。开启前会再次核对范围。"}</p>
      </div>
      <span>{waiting?"已暂停":state.enabled?"已开启":"已关闭"}</span>
      <Toggle label="自动备份" checked={state.enabled} disabled={blocked||(!state.enabled&&!canEnable)}
        action={()=>void setPlan(!state.enabled)}/>
    </div>
    <div className="drive-setting-line">
      <div><h3>备份频率</h3><small>{state.enabled?"当前计划 · "+frequency(state.interval_minutes):"开启时应用所选频率"}</small></div>
      <div className="drive-presets" role="group" aria-label="备份频率">
        {frequencyChoices.map(([value,label])=><button key={value} aria-pressed={minutes===value}
          disabled={blocked} onClick={()=>select(value)}>{label}</button>)}
      </div>
      {state.enabled && (changed||waiting) && <button className="key small" data-write disabled={blocked||!canEnable}
        onClick={()=>void setPlan(true)}>{waiting?"重新确认计划":"保存频率"}</button>}
    </div>
    <div className="drive-setting-line">
      <div><h3>备份范围</h3><small>数据库{state.include_private_identity?"、加密个人资料":""}{state.include_cas?"、托管素材":""}{state.include_inbox?"、收件箱原稿":""}</small></div>
      <button className="text" onClick={()=>pick("options")}>查看与调整</button>
    </div>
  </>;
}

export function DriveScope({state,blocked,local=false,shared=false}) {
  const rows=[
    ["本机数据库","项目、记忆、知识、人物及相关记录。",true],
    ["加密个人资料","「关于我」的五项资料单独加密，解密密钥和 AI 读取授权仅保存在本机。",state.include_private_identity],
    ["托管素材","仅包含已保存在本机归档库中的副本，不读取只读引用的外部文件。",state.include_cas],
    ["配置与密钥","归档不包含设置文件、凭据库、解密密钥和独立清单。",false],
  ];
  return <>
    <div className="console-between"><h3>备份范围</h3>
      <small>{local ? "加密归档仅保存在本机" : "仅上传校验通过的加密归档"}</small></div>
    {rows.map(([name,details,enabled])=><div className="drive-scope-row" key={String(name)}>
      <strong>{name}</strong><span>{details}</span>
      <Badge tone={enabled?"ok":"neutral"}>{enabled?"包含":"不包含"}</Badge></div>)}
    <div className="console-setting backup-scope">
      <div><h3>收件箱原稿</h3>
        <p>下次备份{state.include_inbox?"会":"不会"}包含 00-Inbox 中符合安全要求的原稿和附件。</p>
        <small>{shared ? "Google 云端硬盘与本地加密备份共用这项设置。" : "此选项适用于今后的手动与自动备份。"}变更后需重新确认自动备份计划，已有归档保持原样。</small>
      </div>
      <span>{state.include_inbox?"包含":"不包含"}</span>
      <Toggle label="备份收件箱原稿" checked={state.include_inbox} disabled={blocked}
        action={()=>change("set_backup_scope",{include_inbox:!state.include_inbox},{},state.backup_scope_rev,
          "已更新后续备份范围，已有恢复点保持原样")}/>
    </div>
  </>;
}

export function RestorePoints({ blocked, pick }) {
  const backups = usePages("backups");
  const [selected, setSelected] = useState("");
  return <>
    <div className="console-between">
      <h3>恢复点</h3>
      <button className="text" onClick={() => pick("options")}>查看备份范围</button>
    </div>
    <p>这里列出本机归档，包括之前的恢复点。云端副本需先下载到本机，再用原密钥校验并恢复到独立空目录。</p>
    <div className="console-actions restore-actions">
      <button className="key" onClick={() => protect(() => native("recovery-guide"))}>查看恢复指南</button>
    </div>
    <Result res={backups} hint="还没有恢复点。本机加密备份完成后，可在这里校验归档。">
      {backups.items.map((b) => <div className="console-backup" key={b.id}>
        <div><strong><time>{time(b.created_at)}</time> · {b.encrypted ? "已加密" : "未加密"}</strong>
          <small>收件箱原稿　{b.includes_inbox ? "包含 " + b.inbox_file_count + " 份" : "不包含"}
            {b.inbox_skipped_count > 0 && " · 跳过 " + b.inbox_skipped_count + " 项"}</small>
        </div>
        <div><code>{formatBytes(b.total_size_bytes)}</code>
          <small>校验和前缀　<code>{b.checksum_short || "未记录"}</code></small></div>
        {b.verification_status === "verified" ? <Badge tone="ok">校验通过</Badge> :
          b.verification_status === "failed" ? <Badge tone="danger">校验失败</Badge> : <Badge>未校验</Badge>}
        <div className="console-actions">
          <button className="key" data-write="" disabled={blocked || !b.encrypted}
            onClick={() => change("verify", {}, { backup_id: b.id }, undefined, "已提交本机校验，可在设置页查看任务队列")}>校验</button>
          <button className="key" data-collapsible="" aria-expanded={selected === b.id}
            onClick={() => setSelected(selected === b.id ? "" : b.id)}>恢复步骤 <ChevronDown size={15} /></button>
        </div>
        {b.verification_status === "failed" && <p className="console-danger">这个恢复点校验失败，可能已损坏。请先检查其他副本。</p>}
        {selected === b.id && <div className="console-expanded restore-steps">
          <p>先按时间 <time>{time(b.created_at)}</time> 和校验和前缀 <code>{b.checksum_short || "未记录"}</code> 核对归档。
            {b.includes_inbox ? "这份归档包含 " + b.inbox_file_count + " 份收件箱原稿。" : "这份归档不含收件箱原稿。"}</p>
          <p>{b.verification_status === "verified" ? "此归档已通过校验。" : "请先确认归档通过校验。"}
            另行备份当前数据后，按指南在独立空目录中恢复并检查内容。</p>
          <button className="text" onClick={() => protect(() => native("recovery-guide"))}>阅读恢复指南</button>
        </div>}
      </div>)}
    </Result>
    <More res={backups} />
  </>;
}


const sections={plan:"备份计划",options:"备份范围",receipts:"备份回执",restore:"恢复点"};
export function DriveView({query,blocked,tab,expanded,pick,update,shared}) {
  const active=Object.prototype.hasOwnProperty.call(sections,tab)?tab:tab==="backups"?"restore":"plan";
  const state=query.data;
  const [once,setOnce]=useState<boolean|undefined>();
  const authorizing=useDesk(s=>s.authorizing);
  const installing=useDesk(s=>s.installingDrive);
  const activeJob=state?.active_job_id;
  useEffect(()=>setOnce(undefined),[state?.connected,state?.backup_scope_rev]);
  // 切到其他方式时卸载此面板，本次覆盖选项不会跟随到下一次备份。
  async function run(retryOf?:string){
    if(blocked||!state?.connected||activeJob)return;
    const body:Row={backup_scope_rev:state.backup_scope_rev};
    if(retryOf)body.retry_of=retryOf;
    else if(once!==undefined)body.include_inbox_once=once;
    const reply=await change("drive_backup",body,{},state.rev,retryOf?
      "正在核对原归档，只在云端缺失时补传":"已提交备份，待本机加密和校验通过后上传");
    if(reply?.job_id && !desk().locked && desk().place.space==="sync"){
      setOnce(undefined);
      pick("receipts",reply.job_id);
    }
  }
  const pending=state?.scope_changed || (state?.enabled && !state.automation_enabled);
  return <Result res={query}>
      {state && <>
        {query.isError && <div className="console-notice console-danger" role="alert">读取失败，以下为上次读取的状态。请刷新后再操作。</div>}
        <section className="paper console-panel drive-hero" aria-label="Google 云端硬盘">
          <div className="drive-title">
            <DriveMark/>
            <div>
              <div className="drive-name"><h2>Google 云端硬盘</h2>
                <Badge tone={installing||authorizing?"busy":state.connected?"ok":"warn"}>
                  {installing?"正在安装":authorizing?"等待授权":state.connected?"已授权":"未连接"}
                </Badge>
              </div>
              <p role="status">{installing?"正在下载并校验网盘组件。安装完成后，可单独连接 Google 云端硬盘。":
                authorizing?"请在浏览器中完成 Google 授权。5 分钟内有效，随时可以取消。":
                state.connected||!state.available?state.reason+"。":"连接后，可将加密备份保存到自己的 Google 云端硬盘。"}</p>
            </div>
          </div>
          <div className="drive-buttons">
            {installing||authorizing ?
              <button className="key drive-connect" onClick={()=>native("drive-cancel")}><X size={17}/>{installing?"取消安装":"取消连接"}</button> :
              state.connected ?
              <button className="text" data-write="" disabled={blocked||!!activeJob} onClick={()=>protect(()=>native("drive-disconnect"))}>断开连接</button> :
              <button className="key blue drive-connect" data-write="" disabled={blocked}
                onClick={()=>protect(()=>native(state.available?"drive-connect":"drive-install"))}>
                {state.available?<><Cloud size={18}/>连接 Google 云端硬盘</>:<><Download size={18}/>安装网盘组件</>}</button>}
            <button className={"key drive-backup"+(state.connected?" blue":"")} data-write=""
              disabled={blocked||!state.connected||!!activeJob} onClick={()=>void run()}>
              <CloudUpload size={18}/>{activeJob?"备份中":"立即备份"}
            </button>
          </div>
          <div className="drive-stats">
            <div><small><History size={15}/>最近成功备份</small>
              <strong>{state.last_success_at?<time>{timestamp(state.last_success_at)}</time>:state.connected?"尚无记录":"—"}</strong></div>
            <div><small><CalendarDays size={15}/>下次自动备份</small>
              <strong>{state.next_due_at?<time>{timestamp(state.next_due_at)}</time>:pending?"计划已暂停":"未开启"}</strong></div>
            <div><small><Clock3 size={15}/>最近任务</small>
              {state.latest?<button className="text" onClick={()=>pick("receipts",state.latest.job_id)}>
                <ReceiptBadge row={state.latest}/></button>:<strong>{state.connected?"尚无任务":"—"}</strong>}</div>
          </div>
          <div className="drive-assurance">
            <span><ShieldCheck size={17}/>先在本机加密并校验，只上传密文。请另行妥善保存恢复密钥。</span>
            {state.connected && <label className="drive-once">
              <input type="checkbox" disabled={blocked||!!activeJob}
                checked={once??state.include_inbox}
                onChange={e=>setOnce(e.target.checked===state.include_inbox?undefined:e.target.checked)}/>
              本次包含收件箱原稿{once!==undefined?"（仅本次）":""}
            </label>}
          </div>
        </section>
        <Tabs items={sections} value={active} set={pick}/>
        <section className="paper console-panel drive-detail">
          {active==="plan" && <DriveSettings state={state} blocked={blocked} pick={pick}/>}
          {active==="options" && <DriveScope state={state} blocked={blocked} shared={shared}/>}
          {active==="receipts" && <DriveReceipts state={state} expanded={expanded} select={expanded=>update({expanded})} pick={pick} repair={run} blocked={blocked}/>}
          {active==="restore" && <RestorePoints blocked={blocked} pick={pick}/>}
        </section>
      </>}
    </Result>;
}
