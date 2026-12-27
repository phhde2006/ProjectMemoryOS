import { useEffect, useRef, useState, type ReactNode } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import {
  AlertTriangle, ChevronDown, Copy, Database, Download, FolderOpen,
  RefreshCw, ShieldCheck,
} from "lucide-react";
import { change, desk, native, protect, say, setGpuAcceleration, setSimple, setSkipSplash, time, useDesk, usePages, useRead, type Row } from "./bridge";
import { Head, InlineEdit, More, Result, Tabs } from "./ui";
import { Badge, formatBytes, Jobs, rowKeys, Toggle, useConsoleState } from "./console-sync";
import { ChannelSettings } from "./backup-channels";
import { NativeTools } from "./native-tools";
import { ApiConfig, configuredClients } from "./access-config";
import "./console.css";

export { Sync } from "./backup-channels";

const clients = ["Antigravity", "ChatGPT", "Claude"];
const permission = { read: "只读", candidate_submission: "提交候选", metadata_update: "修改元数据", admin: "管理" };
const toolsText = {
  pmos_brief: "按任务目标获取精简上下文",
  pmos_search: "查找项目、记忆、素材和知识",
  pmos_read: "按引用读取摘要、证据或用法",
};
const outcomes = { allowed: "通过", blocked: "拒绝", pending: "待确认", failed: "失败" };

function clock(value?: string | number) {
  if (!value) return "无记录";
  const d = new Date(value);
  if (!Number.isFinite(d.getTime())) return "无记录";
  return d.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });
}
function shortId(id?: string) {
  return id && /^[a-z0-9_-]{8,}$/i.test(id) ? id.slice(0, 8) : "未记录";
}
function keyFor(label: string) {
  const key = (label ?? "").toLowerCase().replace(/[\s_.-]/g, "").replace(/desktop$/, "");
  if (key === "codex") return "ChatGPT";
  if (key === "gemini") return "Antigravity";
  return clients.find((v) => v.toLowerCase() === key) || "其他来源";
}
function SignalCard({ name, status, available, selected, onSelect }) {
  const when = status?.last_activity_at;
  const registered = status?.read_configured === true;
  return (
    <button className="signal-card" aria-pressed={selected} onClick={onSelect} data-focus-key={"source-" + name}>
      <span className="signal-name"><strong>{name}</strong></span>
      <span className="signal-recent">
        {when ? <>最近活动 <time title={time(when)}>{clock(when)}</time></> : "最近活动　无记录"}
      </span>
      <span className="signal-state">
        <span className={registered ? "signal-scope" : ""}>
          {registered ? "MCP 已配置" : status?.read_configured===false ? "MCP 未配置" : "未检测到 MCP 配置"}
        </span>
        {registered && available>0 && <span>{available} 项核心读取工具</span>}
      </span>
    </button>
  );
}

function ActivityRows({ rows, expanded, select }) {
  const parent = useRef<HTMLDivElement>(null);
  const virtual = rows.length > 50;
  const list = useVirtualizer({
    count: rows.length,
    enabled: virtual,
    getScrollElement: () => parent.current,
    getItemKey: (i) => rows[i].id,
    estimateSize: () => window.innerWidth <= 960 ? 80 : 52,
    overscan: 8,
  });
  function content(index: number) {
    const row = rows[index];
    const open = expanded === row.id;
    const action = { read: "只读", write: "写入", run: "执行" }[row.action] || "未记录";
    const name = keyFor(row.client);
    return <>
      <button className="signal-row" aria-expanded={open} data-console-row="" data-collapsible=""
        data-focus-key={"signal-" + shortId(row.id)} onClick={() => select(open ? "" : row.id)}
        onKeyDown={(e) => rowKeys(e, open ? () => select("") : undefined)}>
        <time>{time(row.at)}</time><strong>{name}</strong><code>{row.tool}</code>
        <span className={row.action === "read" ? "" : "console-danger"}>{action}</span>
        <Badge tone={row.decision === "allowed" ? "ok" : row.decision === "pending" ? "warn" : "danger"}>
          {outcomes[row.decision] || "未记录"}
        </Badge>
        <code>{row.duration_ms} ms</code><ChevronDown aria-hidden size={16} />
      </button>
      {open && <div className="console-expanded signal-details">
        <div className="console-meta">
          <span>操作　{action} · {outcomes[row.decision]}</span>
          <span>所需权限　{permission[row.required] || "无记录"}</span>
          <span>已授予{permission[row.granted] || "权限未记录"}</span>
          <span>耗时　<code>{row.duration_ms} ms</code></span>
          <span>请求 ID　<code>{shortId(row.id)}</code></span>
        </div>
        <p>{row.tool === "pmos_search" ? "查询摘要" : "参数摘要"}　未记录。只保留调用信息，不保存请求正文或返回内容。</p>
        <small>结果条数　未记录</small>
      </div>}
    </>;
  }
  return (
    <div className={"signal-list" + (virtual ? " virtual" : "")} ref={parent} data-scroll="" data-console-list="">
      {virtual ? <div className="signal-window" style={{ height: list.getTotalSize() }}>
        {list.getVirtualItems().map((item) =>
          <div key={item.key} ref={list.measureElement} data-index={item.index} className="signal-entry"
            style={{ position: "absolute", width: "100%", top: item.start }}>{content(item.index)}</div>)}
      </div> : rows.map((r, i) => <div className="signal-entry" key={r.id}>{content(i)}</div>)}
    </div>
  );
}

function Filtered({ res, empty, clear, children }: {
  res: any; empty: string; clear?: () => void; children: ReactNode;
}) {
  if (!res.isPending && !res.items.length && !res.isError) {
    return <div className="empty"><span>{empty}</span>{clear && <button className="text" onClick={clear}>清除筛选</button>}</div>;
  }
  return <>
    <Result res={res.isError && res.items.length ? { ...res, isError: false } : res}>{children}</Result>
    {res.hasNextPage && <button className="more" disabled={res.isFetching} onClick={() => res.fetchNextPage()}>
      {res.isFetchingNextPage ? "加载中…" : "加载更多"} · {res.items.length} / {res.total}
    </button>}
  </>;
}

export function Signals() {
  const [{ tab, expanded, client, decision }, update] = useConsoleState("activity");
  const system = useRead("system", {}, {}, true, 12000), tools = useRead("tools");
  const activity = usePages("activity", { client: client || undefined, decision: decision || undefined, limit: 100 },
    {}, tab === "activity");
  const sessions = usePages("agents", { client: client || undefined, limit: 100 }, {}, tab === "agents");
  const current = tab === "agents" ? sessions : tab === "activity" ? activity : tools;
  const queries = tab === "tools" ? [system, tools] : [system, tools, current];
  const refreshing = queries.some((q) => q.isFetching);
  const stale = queries.find((q) => q.isError);
  const refresh = () => Promise.all(queries.map((q) => q.refetch()));
  const core = (system.data?.mcp_core_read_tools || []).filter((k: string) => Object.hasOwn(toolsText, k));
  const configured = configuredClients(system.data);
  const offered = (name: string) => !name || configured.includes(name);
  const clear = () => update({ expanded: "", client: "", decision: "" });
  const filter = (client: string) => update({ client, expanded: "" });
  return (
    <main className="wb-console signal-board">
      <Head title="跨 AI 共享" kicker="07 / 客户端与权限">
        <button className="key" onClick={refresh} disabled={refreshing}>
          <RefreshCw size={16} />{refreshing ? "刷新中…" : "刷新状态"}
        </button>
      </Head>
      {stale && <div className="console-notice" role="alert">
        <AlertTriangle size={16} />无法读取最新状态{stale.dataUpdatedAt ? "，显示的是 " + clock(stale.dataUpdatedAt) + " 的记录" : ""}
        <button className="text" onClick={refresh} disabled={refreshing}>重试</button>
      </div>}
      <div className="signal-sources" aria-label="按来源筛选">
        {clients.map((name) => <SignalCard key={name} name={name} available={offered(name) ? core.length : 0}
          selected={client === name} status={system.data?.mcp_clients?.find((r) => r.client === name)}
          onSelect={() => filter(client === name ? "" : name)} />)}
      </div>
      <div className="console-between signal-tabs">
        <Tabs items={{ activity: "读/写足迹", tools: "工具权限", agents: "会话" }}
          value={tab} set={(tab) => update({ tab })} />
        <div className="console-actions">
          {tab === "activity" && <select aria-label="筛选结果" value={decision}
            onChange={(e) => update({ decision: e.target.value, expanded: "" })}>
            <option value="">所有结果</option>
            {Object.entries(outcomes).map(([v, name]) => <option key={v} value={v}>{name}</option>)}
          </select>}
          <select aria-label="筛选来源" value={client} onChange={(e) => filter(e.target.value)}>
            <option value="">所有来源</option>{clients.map((v) => <option key={v} value={v}>{v}</option>)}
          </select>
        </div>
      </div>
      <section className="paper console-panel">
        {tab === "activity" ? <Filtered res={activity}
          empty={client ? "这个来源还没有符合筛选的记录。" : decision ? "没有符合筛选的记录。" : "还没有调用记录。首次调用本机 MCP 后，活动会显示在这里。"}
          clear={client || decision ? clear : undefined}>
          <ActivityRows key={client + "-" + decision} rows={activity.items} expanded={expanded}
            select={(expanded) => update({ expanded })} />
        </Filtered> : tab === "tools" ? <>
          <div className="console-subhead">
            <span>{client ? client + " · " : ""}本机只读工具</span>
            <small>完整目录 {tools.data?.length ?? "—"} 项 · 按当前只读范围展示</small>
          </div>
          {offered(client) && core.length ? core.map((tool) => <div className="signal-tool" key={tool}>
            <code>{tool}</code><span>{toolsText[tool]}</span><span className="signal-scope">只读</span>
          </div>) : <div className="empty">未检测到{client ? " " + client + " " : ""}的可用工具。</div>}
        </> : <Filtered res={sessions} empty={client ? "这个来源还没有会话记录。" : "还没有登记的会话。只读调用不会自动登记会话。"}
          clear={client ? clear : undefined}>
          {sessions.items.map((row) => <div className="signal-session" key={row.id}>
            <time>{time(row.started_at)}</time><strong>{keyFor(row.client)}</strong>
            <span>会话 <code>{shortId(row.id)}</code></span><span>调用次数未记录</span>
            <small>{row.ended_at ? "结束于 " + time(row.ended_at) : "未记录结束"}</small>
          </div>)}
        </Filtered>}
      </section>
      <p className="console-footnote">MCP 配置来自本机客户端设置。最近活动来自历史回执，不能代表当前连接状态。</p>
    </main>
  );
}

function EffectsSetting({ simple }: { simple:boolean }) {
  const preferGpu = useDesk(s=>s.preferGpu);
  const {backend,adapter,fallback} = useDesk(s=>s.effects);
  const note = simple ? "精简动效已开启，星环保持静止。"
    : matchMedia("(prefers-reduced-motion: reduce)").matches ? "系统已开启减少动态效果，星环保持静止。"
    : backend==="static" ? "当前设备无法绘制动态粒子，已使用静态星环。"
    : !preferGpu ? "星环由 CPU 低帧率绘制。" + (backend==="pending"?"返回星仪后生效。":"")
    : backend==="gpu" ? (adapter ? "星环已使用 " + adapter + " 渲染。" : "GPU 加速已启用。")
    : backend==="cpu" && fallback ? "当前显卡加速不可用，星环已自动切换为 CPU 低帧率渲染。"
    : "进入星仪时优先使用 GPU，不支持时自动切换到 CPU。";
  return <div className="console-setting" data-effect-setting>
    <div><h3>GPU 加速</h3><small aria-live="polite">{note}</small></div>
    <span>{preferGpu ? "自动" : "仅 CPU"}</span>
    <Toggle label="GPU 加速" checked={preferGpu} action={()=>setGpuAcceleration(!preferGpu)} write={false} />
  </div>;
}

function SystemState({ query }: { query: any }) {
  const simple = useDesk((s) => s.simple);
  const skipSplash = useDesk((s) => s.skipSplash);
  const s = query.data;
  return <Result res={query}>{s && <>
    <div className="console-between">
      <h2>{s.app_name} · <span className="console-mono">{s.version}</span></h2>
      <button className="key" disabled={query.isFetching} onClick={() => query.refetch()}>
        <RefreshCw size={16} />重新检测
      </button>
    </div>
    <p>已应用 {s.migrations.length} 项迁移 · 后台任务{s.job_worker_running ? "正在运行" : "由其他进程处理或已暂停"}
      {" · 文件监听"}{s.file_monitor_running ? "已启动" : "已暂停"}</p>
    <div className="console-meta ops-database"><Database size={16} aria-hidden />
      <span>主库　<code>{s.database_under_data ? "…\\data\\database\\" : "自定义目录（已隐藏）"}</code></span>
      <span>数据库文件　<code>{formatBytes(s.database_size_bytes)}</code></span>
    </div>
    <div className="console-setting">
      <div><h3>精简动效</h3>
        <small>{simple ? "星仪使用静态图，切页和列表不播放动画。" : "星环会缓慢转动，光晕随之明暗变化。切到后台时暂停。"}</small></div>
      <span>{simple ? "开" : "关"}</span>
      <Toggle label="精简动效" checked={simple} action={() => setSimple(!simple)} write={false} />
    </div>
    <EffectsSetting simple={simple} />
    <div className="console-setting">
      <div><h3>跳过启动页</h3><small>下次启动时{skipSplash ? "直接进入工作台。" : "显示启动页。"}</small></div>
      <span>{skipSplash ? "开" : "关"}</span>
      <Toggle label="跳过启动页" checked={skipSplash} action={() => setSkipSplash(!skipSplash)} write={false} />
    </div>
    <ApiConfig system={s} blocked={query.isError}/>
    <NativeTools/>
  </>}</Result>;
}

function Costs({ system }) {
  const query = useRead("usage"), d = query.data;
  return <Result res={query}>{d && <>
    <h2>模型与预算</h2>
    <div className="ops-budgets">
      {["daily", "monthly"].map((period, i) => {
        const limit = d[period + "_limit_usd"], used = d[period + "_spend_usd"];
        const remaining = Math.max(0, limit - used);
        const reached = used >= limit;
        return <div className="ops-budget" key={period}>
          <div className="console-between">
            <b>{i ? "本月" : "今天"} · UTC</b>
            {reached && <Badge tone="warn">已达预算上限</Badge>}
          </div>
          <span>已用 <code>$ {used.toFixed(4)}</code> / <code>$ {limit.toFixed(2)}</code></span>
          <progress aria-label={(i ? "本月" : "今天") + "剩余额度"} max={limit || 1} value={remaining} />
          <small>{limit ? "剩余 $" + remaining.toFixed(4) : "额度为零"}</small>
        </div>;
      })}
    </div>
    <p>本月请求 {d.total_calls} 次，重试 {d.retry_calls} 次，失败 {d.failed_calls} 次。
      实际报告 <code>$ {d.monthly_actual_usd.toFixed(4)}</code> · 估算 <code>$ {d.monthly_estimated_usd.toFixed(4)}</code></p>
    {!!d.unconfirmed_calls && <p>有 {d.unconfirmed_calls} 次没有明确账单，暂按估算占用预算。</p>}
    <p>单次上限 {d.per_task_max_tokens} 个词元。{d.budget_paused && "预算已暂停。"}限额和模型选择仅在本进程内生效。</p>
    <InlineEdit label="设置预算" submit="保存预算" fullPayload initial={d} revision={d.rev}
      fields={[["daily_limit_usd", "每天 · 美元", "number", true], ["monthly_limit_usd", "每月 · 美元", "number", true],
        ["per_task_max_tokens", "单次词元上限", "number", true]]}
      onSave={(b, rev) => change("budget", b, {}, rev, "已调整本次运行的预算")} />
    <h3 className="ops-heading">模型提供方</h3>
    {system?.models.map((m) => <div className="ops-model" key={m.provider}>
      <code>{m.provider}</code><span>{m.configured ? "已设置" : "还没设置"}</span>
      <span><code>{m.current_model}</code></span>
      <InlineEdit label="切换模型" submit="应用模型" initial={{ model: m.current_model }} revision={m.rev}
        fields={[["model", "模型", Object.fromEntries(m.available_models.map((v) => [v, v]))]]}
        onSave={(b, r) => change("switch", { ...b, provider: m.provider }, {}, r, "已切换本次运行的模型")} />
    </div>)}
  </>}</Result>;
}

function Sources() {
  const sources = usePages("sources"), rules = useRead("rules"), drive = useRead("drive");
  const visible = rules.data?.filter(r=>!["rule-vault-sync","rule-notion-sync","rule-encrypted-backup","rule-google-drive"].includes(r.rule_id));
  return <>
    <div className="console-between">
      <h2>本机来源与规则</h2>
      <button className="key" onClick={()=>protect(()=>native("github"))}>本机来源管理</button>
    </div>
    <div className="ops-rule-row">
      <strong>Google 云端硬盘</strong>
      <span>{!drive.data?"状态未读取":!drive.data.connected?"未连接":drive.data.scope_changed?"范围待确认":
        drive.data.enabled&&drive.data.automation_enabled?"自动备份已开启":"已授权 · 手动备份"}</span>
      <button className="text" onClick={() => desk().go("sync", undefined, "options")}>查看备份范围</button>
    </div>
    <div className="ops-rule-row">
      <strong>MCP 来源</strong><span>Antigravity、ChatGPT、Claude 按客户端分组显示只读工具。</span>
      <button className="text" onClick={() => desk().go("signals", undefined, "tools")}>查看工具权限</button>
    </div>
    <details className="ops-rules">
      <summary>查看规则</summary>
      <Result res={rules} hint="还没有自动化规则。">
        {visible?.map((r) => <div key={r.rule_id} className="ops-rule-row">
          <strong>{r.name}</strong><small>间隔 {r.interval_minutes} 分钟</small>
          <span>{r.enabled ? "已启用" : "已停用"}</span>
        </div>)}
      </Result>
      <h3 className="ops-heading">已登记来源</h3>
      <Result res={sources} hint="还没有登记来源。可通过本机来源管理添加文件夹。">
        {sources.items.map((row) => <div className="ops-rule-row" key={row.id}>
          <strong>{row.label}</strong><span>{row.pending_count} 项待整理</span>
          <span>{row.enabled ? "已启用" : "已停用"}</span>
        </div>)}
      </Result>
      <More res={sources} />
    </details>
  </>;
}

function Logs({ level, choose }) {
  const logs = usePages("logs", { level: level || undefined, limit: 100 });
  const panel = useRef<HTMLDivElement>(null);
  function copyVisible() {
    if (!panel.current) return;
    const windowRect = panel.current.getBoundingClientRect();
    const mainRect = panel.current.closest(".viewport")?.getBoundingClientRect();
    const top = Math.max(0, windowRect.top, mainRect?.top || 0);
    const bottom = Math.min(innerHeight, windowRect.bottom, mainRect?.bottom || innerHeight);
    const visible = Array.from(panel.current.querySelectorAll<HTMLElement>("[data-log-id]"))
      .filter((el) => {
        const rect = el.getBoundingClientRect();
        return rect.bottom > top && rect.top < bottom;
      }).map((el) => el.dataset.logId!).filter((id) => /^[a-f0-9]{16}$/.test(id));
    const ids = [...new Set(visible)];
    if (!ids.length) return say("没有可复制的可见日志");
    if (ids.length > 100) return say("本次只能复制 100 行，请缩小日志显示范围", true);
    native("copy-log:" + ids.join(","));
  }
  return <>
    <div className="console-between ops-log-options">
      <select aria-label="日志级别" value={level} onChange={(e) => choose(e.target.value)}>
        <option value="">全部级别</option><option value="WARNING">警告</option>
        <option value="ERROR">错误</option><option value="CRITICAL">严重错误</option>
      </select>
      <div className="console-actions">
        <button className="key" aria-label="刷新日志" disabled={logs.isFetching} onClick={() => logs.refetch()}><RefreshCw size={16} />刷新</button>
        <button className="key" disabled={!logs.items.length || logs.isError} onClick={copyVisible}><Copy size={16} />复制可见行</button>
        <button className="key" onClick={() => native("logs-folder")}><FolderOpen size={16} />打开日志文件夹</button>
      </div>
    </div>
    {logs.isError ? <div className="empty">无法读取日志<button className="key" onClick={() => logs.refetch()}>重试</button></div> :
      <Result res={logs} hint={level ? "没有符合此级别的日志。切换到全部级别查看其他记录。" : "还没有可显示的运行日志。"}>
        <div className="ops-logs" data-scroll="" ref={panel} tabIndex={0} role="region" aria-label="脱敏日志">
          {logs.items.map((r, i) => <div className="ops-log" data-log-id={r.log_id} key={r.log_id + "-" + i}>
            <time>{time(r.at)}</time><code>{r.level}</code><code>{r.component}</code><span>{r.message}</span>
          </div>)}
        </div>
        <More res={logs} />
      </Result>}
  </>;
}

function ExportCard({ kind }: { kind: "diagnostics" | "settings" }) {
  const blocked = useDesk((s) => s.offline || s.busy);
  const [failed, setFailed] = useState(false);
  const [receipt, setReceipt] = useState<Row>();
  const settings = kind === "settings";
  const title = settings ? "导出设置" : "导出诊断包";
  const exportSummary = async () => {
    setFailed(false);
    setReceipt(undefined);
    const result = await change("export", { kind }, {}, undefined, "已" + title);
    if (desk().locked) return;
    if (result?.filename) setReceipt(result);
    else if (desk().errors && !/未执行|已取消|核对回执/.test(desk().msg)) setFailed(true);
  };
  return <div className="ops-export">
    <h3><ShieldCheck size={18} />{title}</h3>
    <p>{settings ? "仅包含当前备份方式的自动计划开关与间隔、收件箱原稿选项和运行预算。不含路径、正文、授权或凭据。"
      : "包含版本、导出时间和本机检查摘要。不会导出凭据、项目正文或原始日志。"}</p>
    <div className="console-actions">
      <button className="key" disabled={blocked} data-write="" onClick={exportSummary}>
        <Download size={16} />{failed ? "重试" + title : title}
      </button>
      {receipt && <button className="text" onClick={() => native("logs-folder")}>打开日志文件夹</button>}
    </div>
    {receipt && <p role="status">已导出到日志目录　<code>diagnostics / {receipt.filename}</code> · {formatBytes(receipt.size_bytes)}</p>}
    {failed && <p className="console-danger" role="alert">导出未完成，请检查日志目录的可用空间与写入权限后重试。</p>}
  </div>;
}

function fontStatus(){
  const {display,grotesk,rounded}=document.documentElement.dataset;
  const label=(flag:string|undefined,name:string)=>flag==null?"检测中":flag==="true"?name:"系统回退字体";
  return [
    ["标题字体",label(display,"得意黑")],
    ["英文字体",label(grotesk,"Space Grotesk")],
    ["中文界面",label(rounded,"Noto Sans SC")],
  ];
}

function Diagnostics({ query, system }) {
  const {backend,adapter}=useDesk(s=>s.effects);
  const [fonts,setFonts]=useState(fontStatus);
  useEffect(()=>{
    const watch=new MutationObserver(()=>setFonts(fontStatus()));
    watch.observe(document.documentElement,{attributes:true,attributeFilter:["data-display","data-grotesk","data-rounded"]});
    setFonts(fontStatus());
    return ()=>watch.disconnect();
  },[]);
  const checks = [
    ["工作台版本", system?.version || "未读取"],
    ["系统平台", system?.platform || "未读取"],
    ["星环渲染", {pending:"待进入星仪检测",gpu:adapter || "GPU 加速",cpu:"CPU 低帧率",paused:"动效已暂停",static:"静态星环"}[backend]],
    ...fonts,
  ];
  return <>
    <div className="console-between">
      <h2>本机诊断</h2>
      <button className="key" disabled={query.isFetching} onClick={() => query.refetch()}><RefreshCw size={16} />重新检测</button>
    </div>
    <Result res={query}>
      {checks.map(([name, state]) => <div className="ops-check" key={name}><span>{name}</span><span>{state}</span></div>)}
      {query.data?.map((r) => <div className="ops-check" key={r.name}>
        <span>{r.name}</span>
        <Badge tone={({ ok: "ok", failed: "danger", warning: "warn" })[r.state] || "neutral"}>{r.message}</Badge>
      </div>)}
    </Result>
    <ExportCard kind="diagnostics" />
    <ExportCard kind="settings" />
  </>;
}

export function Operations() {
  const [{ tab, expanded, decision }, update] = useConsoleState("system");
  const system = useRead("system", {}, {}, true, tab === "system" ? 12000 : false);
  const checks = useRead("diagnostics", {}, { check_db_integrity: true }, tab === "check" || tab === "system");
  const databaseFailed = checks.data?.some((r) => r.name === "本机数据库" && r.state === "failed");
  return (
    <main className="wb-console ops-board">
      <Head title="设置" kicker="09 / 系统与偏好">
        <button className="key" onClick={()=>protect(()=>native("settings"))}>本机设置</button>
      </Head>
      {databaseFailed && <div className="console-notice console-danger" role="alert">
        <AlertTriangle size={16} />数据库完整性检查未通过
        {tab !== "check" && <button className="text" onClick={() => protect(() => update({ tab: "check" }))}>查看诊断</button>}
      </div>}
      <Tabs items={{ system: "本机状态", channels: "备份方式", usage: "模型与预算", jobs: "任务队列", sources: "来源与规则",
        logs: "脱敏日志", check: "诊断与导出" }} value={tab} set={(tab) => update({ tab })} />
      <section className="paper console-panel">
        {tab === "system" ? <SystemState query={system} /> :
          tab === "channels" ? <ChannelSettings /> :
          tab === "usage" ? <Costs system={system.data} /> :
            tab === "jobs" ? <Jobs expanded={expanded} select={(expanded) => update({ expanded })} /> :
              tab === "sources" ? <Sources /> :
                tab === "logs" ? <Logs level={decision} choose={(decision) => update({ decision })} /> :
                  <Diagnostics query={checks} system={system.data} />}
      </section>
    </main>
  );
}
