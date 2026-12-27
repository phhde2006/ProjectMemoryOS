import { useEffect, useState } from "react";
import {
  BookOpen, CalendarDays, ChevronRight, Cloud, CloudDownload, FolderOpen, HardDrive, History,
  KeyRound, ListChecks, Minus, Plus, RefreshCw, ShieldCheck, SlidersHorizontal,
} from "lucide-react";
import { change, db, desk, native, protect, useDesk, useRead, type Row } from "./bridge";
import { Head, Result, Tabs } from "./ui";
import {
  Badge, DriveMark, DriveScope, DriveView, Jobs, RestorePoints, timestamp, Toggle, useConsoleState,
} from "./console-sync";
import { MirrorPanel } from "./optional-mirrors";
import "./backup-channels.css";

const google = "google_drive";
const vault = "rule-vault-sync";
const notion = "rule-notion-sync";
const local = "rule-encrypted-backup";
const channels = {
  [google]: { name: "Google 云端硬盘", icon: DriveMark, description: "在本机完成加密和校验后，把加密归档上传到你的云端硬盘。" },
  [vault]: { name: "Obsidian", icon: BookOpen, description: "与本机笔记库双向同步已登记的知识和记忆，导出项目、人脉和来源笔记。" },
  [notion]: { name: "Notion", icon: Cloud, description: "将允许共享的记录同步到 Notion。首次使用需配置集成令牌和镜像库。" },
  [local]: { name: "本地加密备份", icon: HardDrive, description: "在本机备份目录创建加密归档并校验，不上传到网盘。" },
};
const addedChannels = (suite?: Row): Row[] => (suite?.items || []).filter(
  (row: Row) => row.added === true && Object.hasOwn(channels, row.rule_id),
);
const channelPath = (row: Row) => ({rule_id: row.rule_id});

export function ChannelSettings() {
  const query = useRead("suite", {}, {}, true, 12000);
  const busy = useDesk(s => s.busy);
  const offline = useDesk(s => s.offline);
  const blocked = busy || offline || query.isError;
  const extra = addedChannels(query.data);
  async function toggle(row: Row) {
    const name = channels[row.rule_id].name;
    await change("set_channel", {added: !row.added}, channelPath(row), row.rev,
      row.added ? "已移除「" + name + "」，原有文件和历史记录已保留" : "已将「" + name + "」添加到备份页，自动计划保持关闭");
  }
  return <div className="channel-settings">
    <div className="console-between">
      <h2>备份方式</h2>
      <button className="text" onClick={() => desk().go("sync", undefined, "plan",
        ["console", "plan", "", extra.length === 1 ? extra[0].rule_id : google])}>前往备份页<ChevronRight size={16}/></button>
    </div>
    <p>默认只显示 Google 云端硬盘。其他方式按需添加，添加后可在备份页单独配置和运行。</p>
    <div className="channel-option channel-default" data-channel-default="">
      <DriveMark/>
      <div><h3>{channels[google].name}</h3><small>{channels[google].description}</small></div>
      <span className="channel-fixed">默认显示</span>
    </div>
    <div className="channel-caption"><h3>可选方式</h3>
      {query.data && <small role="status">已添加 {extra.length} / {query.data.items.length}</small>}</div>
    <Result res={query}>
      {query.data?.items.map((row: Row) => {
        const info = channels[row.rule_id];
        if (!info) return null;
        const Icon = info.icon;
        const active = !!row.active_job_id;
        return <div className="channel-option" key={row.rule_id} data-channel-option={row.rule_id}>
          <Icon size={25} strokeWidth={1.6} aria-hidden/>
          <div>
            <div className="drive-name"><h3>{info.name}</h3>
              {active ? <Badge tone="busy">任务进行中</Badge> : row.added && <Badge tone="ok">已添加</Badge>}</div>
            <small>{info.description}</small>
            {active && row.added && <small>任务完成或取消后即可移除。</small>}
          </div>
          <button className={"key small" + (row.added ? " channel-remove" : " channel-add")} data-write=""
            aria-label={(row.added ? "移除 " : "添加 ") + info.name}
            disabled={blocked || (active && row.added)} onClick={() => void toggle(row)}>
            {row.added ? <Minus size={16}/> : <Plus size={16}/>}{row.added ? "移除" : "添加"}
          </button>
        </div>;
      })}
    </Result>
    <div className="channel-foot"><ShieldCheck size={17}/><small>添加后不会自动运行。移除会暂停对应计划，已有文件、凭据和历史记录均会保留。</small></div>
  </div>;
}

function ChannelTabs({ extra, current, select, disabled }) {
  return <div className="channel-bar" role="group" aria-label="选择备份方式">
    {[google, ...extra.map(row => row.rule_id)].map(id => {
      const { name, icon: Icon } = channels[id];
      return <button type="button" key={id} data-channel-tab={id} aria-pressed={current === id}
        disabled={disabled} onClick={() => current !== id && protect(() => select(id))}>
        <Icon size={17} aria-hidden/>{name}
      </button>;
    })}
  </div>;
}

const periods = [
  [5, "每 5 分钟"], [15, "每 15 分钟"], [30, "每 30 分钟"], [60, "每小时"],
  [180, "每 3 小时"], [360, "每 6 小时"], [720, "每 12 小时"], [1440, "每天"], [10080, "每周"],
] as const;
function ChannelPlan({ lane, suite, scope, blocked, ready, pick }) {
  const [selection, setSelection] = useState(String(lane.interval_minutes));
  const [custom, setCustom] = useState(String(lane.interval_minutes));
  const input = selection === "custom" ? custom : selection;
  const minutes = Number(input);
  const valid = /^\d+$/.test(input) && minutes >= 5 && minutes <= 10080;
  useEffect(() => {
    setSelection(String(lane.interval_minutes));
    setCustom(String(lane.interval_minutes));
  }, [lane.interval_minutes, lane.rev]);
  const backup = lane.rule_id === local;
  const label = backup ? "自动备份" : "自动同步";
  const canEnable = ready && suite.automation_enabled;
  const waiting = lane.enabled && (lane.scope_changed || !canEnable);
  async function save(enabled?: boolean) {
    if (enabled !== false && !valid) return;
    const body: Row = {};
    if (enabled !== undefined) body.enabled = enabled;
    if (enabled !== false) body.interval_minutes = minutes;
    if (backup && enabled) body.backup_scope_rev = scope.backup_scope_rev;
    await change("schedule", body, channelPath(lane), lane.rev,
      enabled === false ? label + "已暂停" : enabled ? label + "计划已保存" : "已更新运行周期");
  }
  return <>
    <div className="console-setting drive-auto">
      <div><h3>{label}</h3>
        <p>{!ready ? "完成上方配置后可以开启计划。" :
          !suite.automation_enabled ? "本机后台自动化已停用，仍可手动运行。" :
          lane.scope_changed ? "备份范围已变更。核对范围并重新确认后，计划才会继续。" :
          lane.enabled ? "工作台运行期间按所选周期执行。暂停计划后仍可手动运行。" :
          "选择运行周期后打开开关。只有确认后，工作台才会按计划执行。"}</p>
      </div>
      <span>{waiting ? "已暂停" : lane.enabled ? "已开启" : "已关闭"}</span>
      <Toggle label={label} checked={lane.enabled} disabled={blocked || (!lane.enabled && (!canEnable || !valid))}
        action={() => void save(!lane.enabled)}/>
    </div>
    <div className="drive-setting-line">
      <div><h3>运行周期</h3>
        {valid ? <small>仅适用于「{channels[lane.rule_id].name}」</small> :
          <small className="console-danger" role="alert">请输入 5 至 10080 之间的整数分钟</small>}</div>
      <select className="channel-interval" aria-label="运行周期" disabled={blocked}
        value={selection} onChange={e => setSelection(e.target.value)}>
        {!periods.some(([value]) => value === lane.interval_minutes) &&
          <option value={lane.interval_minutes}>每 {lane.interval_minutes} 分钟</option>}
        {periods.map(([value, text]) => <option key={value} value={value}>{text}</option>)}
        <option value="custom">自定义周期</option>
      </select>
      {selection === "custom" && <label className="channel-minutes">
        <input type="number" aria-label="间隔分钟" min={5} max={10080} step={1}
          value={custom} aria-invalid={!valid} disabled={blocked} onChange={e => setCustom(e.target.value)}/>分钟</label>}
      {(lane.scope_changed || minutes !== lane.interval_minutes) &&
        <button className="key small" data-write="" disabled={blocked || !valid || (lane.enabled && !canEnable)}
          onClick={() => void save(lane.enabled ? true : undefined)}>{lane.scope_changed ? "重新确认计划" : "保存周期"}</button>}
    </div>
    <div className="drive-setting-line">
      <div><h3>{backup ? "备份范围" : "同步范围"}</h3>
        <small>{backup ? "数据库" + (scope.include_private_identity ? "、加密个人资料" : "") + (scope.include_cas ? "、托管素材" : "") + (scope.include_inbox ? "、收件箱原稿" : "")
          : lane.rule_id === vault ? "已登记的笔记及导出记录" : "获准共享的六类记录"}</small></div>
      <button className="text" onClick={() => pick("options")}>{backup ? "查看与调整" : "查看范围"}<ChevronRight size={15}/></button>
    </div>
  </>;
}

function SyncScope({ isVault, suite, status }) {
  const counts = suite.registered_counts;
  return <>
    <div className="console-between"><h3>同步范围</h3>
      <small>{isVault ? "按已登记的笔记统计" : "已配置 " + (status?.notion_sync_module_status || "—") + " 个镜像库"}</small>
    </div>
    {isVault ? <>
      <p>只对已登记的知识和记忆正文进行双向同步。遇到分歧时保留两份内容，可在「镜像分歧」中核对。</p>
      {[["知识", "knowledge"], ["记忆", "memory"], ["项目", "project"], ["人脉", "person"], ["来源", "source"]]
        .map(([name, key]) => <div className="drive-scope-row" key={key}>
          <strong>{name}</strong><span>{["knowledge","memory"].includes(key) ? "正文双向同步" : "仅导出到笔记库"}</span>
          <span>已登记 {counts[key] || 0} 条</span>
        </div>)}
    </> : <>
      <p>同步项目、素材、版本、知识、验证记录和注册来源。仅发送通过共享规则检查的记录。镜像存在分歧时，先核对后再选择保留的内容。</p>
      <div className="drive-setting-line">
        <div><h3>镜像记录</h3><small>已登记 {status?.total_sync_records ?? 0} 条</small></div>
        <small>最近同步　{timestamp(status?.last_synced_at)}</small>
      </div>
    </>}
  </>;
}

function ChannelDetail({ lane, suite, scope, blocked, tab, expanded, pick, update }) {
  const id = lane.rule_id;
  const isLocal = id === local;
  const isNotion = id === notion;
  const status = useRead("notion", {}, {}, isNotion);
  const initialized = status.data?.notion_sync_module_status === "6/6";
  const ready = !isNotion || (lane.credential_ready && initialized && !status.isError);
  const active = !!lane.active_job_id;
  const { name, icon: Icon, description } = channels[id];
  const [once, setOnce] = useState<boolean | undefined>();
  useEffect(() => setOnce(undefined), [scope?.backup_scope_rev]);
  const sections = isLocal
    ? {plan: "备份计划", options: "备份范围", receipts: "任务回执", restore: "恢复点"}
    : {plan: "同步计划", options: "同步范围", receipts: "任务回执", clashes: "镜像分歧" + (lane.conflict_count ? " " + lane.conflict_count : "")};
  const selected = Object.hasOwn(sections, tab) ? tab : "plan";
  async function run(pull = false) {
    if (blocked || active || !ready) return;
    const body: Row = {};
    if (isLocal) {
      body.backup_scope_rev = scope.backup_scope_rev;
      if (once !== undefined) body.include_inbox_once = once;
    }
    const result = pull
      ? await change("pull", {}, {}, undefined, "已提交读取 Notion 变更的任务")
      : await change("run_channel", body, channelPath(lane), lane.rev, isLocal ? "已提交本地加密备份" : "已提交同步任务");
    if (result?.job_id && !desk().locked && desk().place.space === "sync" && desk().place.filters?.[3] === id) {
      setOnce(undefined);
      pick("receipts", result.job_id);
    }
  }
  const assurance = isLocal ? "仅写入本机备份目录。请另行妥善保存恢复密钥。" :
    isNotion ? "仅同步符合共享规则的记录。集成令牌保存在本机凭据库。" : "不会将笔记库内容上传到其他备份方式。";
  const missing = isNotion && !lane.credential_ready;
  const setup = isNotion && lane.credential_ready && !initialized;
  const label = isLocal ? "备份" : "同步";
  return <>
    <section className="paper console-panel drive-hero channel-hero" aria-label={name}>
      <div className="drive-title">
        <Icon className="channel-icon" size={42} strokeWidth={1.5} aria-hidden/>
        <div><div className="drive-name"><h2>{name}</h2>
          <Badge tone={active ? "busy" : ready ? "ok" : "warn"}>
            {active ? "运行中" : missing ? "待授权" : setup ? status.isError ? "状态不可用" :
              status.isPending ? "检查中" : "待初始化" : "已就绪"}
          </Badge>
        </div>
        <p role="status">{setup && status.data ? "已配置 " + status.data.notion_sync_module_status + " 个镜像库。初始化将补齐缺少的库。" : description}</p>
        </div>
      </div>
      <div className="drive-buttons">
        {isNotion ? <>
          <button className={missing ? "key blue" : "text"} data-write="" disabled={active || blocked}
            onClick={() => protect(() => native("credential:notion"))}><KeyRound size={16}/>{missing ? "配置令牌" : "更新令牌"}</button>
          {setup && <button className="key blue" data-write="" disabled={active || blocked || !status.data || status.isError}
            onClick={() => protect(() => native("notion-initialize"))}>初始化镜像库</button>}
          {ready && <button className="key" data-write="" disabled={active || blocked} onClick={() => void run(true)}>
            <CloudDownload size={17}/>读取变更</button>}
        </> : <button className="text" disabled={blocked}
          onClick={() => protect(() => native(isLocal ? "backup-folder" : "vault-folder"))}>
          <FolderOpen size={16}/>{isLocal ? "打开备份目录" : "打开笔记库"}</button>}
        <button className={"key drive-backup" + (ready ? " blue" : "")} data-write="" disabled={blocked || active || !ready}
          onClick={() => void run()}>{isLocal ? <ShieldCheck size={18}/> : <RefreshCw size={18}/>}{active ? "运行中" : "立即" + label}</button>
      </div>
      <div className="drive-stats">
        <div><small><History size={15}/>上次运行</small>
          <strong>{lane.last_run_at ? <time>{timestamp(lane.last_run_at)}</time> : "尚无记录"}</strong></div>
        <div><small><CalendarDays size={15}/>下次自动{label}</small>
          <strong>{lane.next_due_at && ready ? <time>{timestamp(lane.next_due_at)}</time> : lane.enabled ? "计划已暂停" : "未开启"}</strong></div>
        <div><small><ListChecks size={15}/>{isLocal ? "本机归档" : "待核对"}</small>
          {isLocal ? <button className="text" onClick={() => pick("restore")}>查看恢复点<ChevronRight size={15}/></button>
            : <button className="text" onClick={() => pick("clashes")}>{lane.conflict_count} 项镜像分歧<ChevronRight size={15}/></button>}</div>
      </div>
      <div className="drive-assurance"><span><ShieldCheck size={17}/>{assurance}</span>
        {isLocal && <label className="drive-once">
          <input type="checkbox" disabled={blocked || active} checked={once ?? scope.include_inbox}
            onChange={e => setOnce(e.target.checked === scope.include_inbox ? undefined : e.target.checked)}/>
          本次包含收件箱原稿{once !== undefined ? "（仅本次）" : ""}
        </label>}
      </div>
    </section>
    <Tabs items={sections} value={selected} set={pick}/>
    <section className="paper console-panel drive-detail">
      {selected === "plan" && <ChannelPlan {...{ lane, suite, scope, blocked, ready, pick }}/>}
      {selected === "options" && (isLocal ? <DriveScope state={scope} blocked={blocked} local shared/>
        : <SyncScope isVault={!isNotion} suite={suite} status={status.data}/>)}
      {selected === "receipts" && <Jobs channel={id} expanded={expanded} select={value => update({expanded: value})}/>}
      {selected === "restore" && <RestorePoints blocked={blocked} pick={pick}/>}
      {selected === "clashes" && <MirrorPanel provider={isNotion ? "notion" : "vault"} blocked={blocked || active || !ready}/>}
    </section>
  </>;
}

export function Sync() {
  const [{ tab, expanded, client }, update] = useConsoleState("plan");
  const suite = useRead("suite", {}, {}, true, 20000);
  const extra = addedChannels(suite.data);
  const lane = extra.find(row => row.rule_id === client);
  // 本地归档只依赖本机范围。即使网盘组件不可用，其他方式仍可独立运行。
  const query = useRead("drive", {}, {}, !lane, 30000);
  const localOnly = lane?.rule_id === local;
  const scope = useRead("backup_scope", {}, {}, localOnly);
  const busy = useDesk(s => s.busy);
  const offline = useDesk(s => s.offline);
  const connecting = useDesk(s => s.authorizing || s.installingDrive);
  const blocked = busy || offline || connecting;
  const running = !lane && !!query.data?.active_job_id || extra.some(row => !!row.active_job_id);
  useEffect(() => {
    if (!running || offline) return;
    const timer = window.setInterval(() => {
      if (!lane) void query.refetch();
      void suite.refetch();
    }, 2400);
    return () => window.clearInterval(timer);
  }, [running, offline, !!lane, query.refetch, suite.refetch]);

  function pick(tab: string, expanded = "") {
    update({tab, expanded});
    window.requestAnimationFrame(() => {
      const node = document.querySelector<HTMLElement>(".sync-board > .tabs");
      const bounds = node?.closest(".viewport")?.getBoundingClientRect();
      if (node && bounds && (node.getBoundingClientRect().bottom > bounds.bottom - 220 ||
          node.getBoundingClientRect().top < bounds.top)) node.scrollIntoView({block:"start"});
    });
  }
  function refresh() {
    void db.invalidateQueries({predicate: q => ["drive", "suite", "drive_receipts", "jobs",
      "notion", "backup_scope", "backups", "mirror_conflicts"].includes(String(q.queryKey[0]))});
  }
  const panel = lane && (!localOnly || scope.data) ? <ChannelDetail key={lane.rule_id} lane={lane}
    suite={suite.data} scope={{...scope.data, backup_scope_rev: scope.data?.rev}} tab={tab} expanded={expanded}
    pick={pick} update={update} blocked={blocked || suite.isError || (localOnly && scope.isError)}/> : null;
  return <main className="wb-console sync-board">
    <Head title={extra.length ? "备份与同步" : "云端备份"} kicker={channels[lane?.rule_id ?? google].name}>
      <button className="text channel-manage" disabled={busy || connecting} onClick={() => desk().go("ops", undefined, "channels")}>
        <SlidersHorizontal size={16}/>管理备份方式
      </button>
      <button className="key" disabled={query.isFetching || suite.isFetching || offline} onClick={refresh}>
        <RefreshCw size={16}/>刷新状态
      </button>
    </Head>
    {suite.isError && <div className="console-notice console-danger" role="alert">暂时无法读取可选方式，请刷新后重试。</div>}
    {!!extra.length && <ChannelTabs extra={extra} current={lane?.rule_id ?? google} disabled={busy || connecting}
      select={id => update({client:id, tab:"plan", expanded:""})}/>}
    {lane ? localOnly ? <Result res={scope}>{panel}</Result> : panel :
      client && client !== google && suite.isPending ? <p role="status">正在读取备份方式…</p> :
      <DriveView query={query} blocked={blocked || query.isError} tab={tab} expanded={expanded}
        pick={pick} update={update} shared={extra.some(row => row.rule_id === local)}/>}
  </main>;
}
