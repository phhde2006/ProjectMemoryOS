import { useEffect, useState } from "react";
import { Archive, ArrowRight, ChevronRight, ChevronDown, FolderOpen, Plus, RefreshCw, X, NotebookPen, FileText, CircleDashed } from "lucide-react";
import { desk, useDesk, remember, change, protect, useRead, useDelay, date, time, native, type Row } from "./bridge";
import { Add, Detail, Filter, Form, Head, Hits, Result, Tabs, mirrors, type Field } from "./ui";
import { Counts, Identity, projectType, driveStatus } from "./home";
import { ProgressEditor, type Key } from "./progress";
import "./projects.css";

const states={active:"进行中",paused:"暂停",completed:"已完成",archived:"已归档",deprecated:"停用"};
const origins={local:"本机",manual:"手动录入",agent:"AI 会话",github:"GitHub",mixed:"多个来源"};
const title={progress_summary:"进展",plan_summary:"下一步"};
const sourceNames={"":"全部来源",codex:"Codex",antigravity:"Antigravity",claude:"Claude Desktop",local:"本机"};
const sourceList=(p:Row)=>(p.archive_sources||[]).map(s=>sourceNames[s]).join(" · ");
function Badge({state}){return <span className={"state state-"+state}><i/>{states[state]||state}</span>}

export function ProjectDialog({project,close=desk().back}:{project?:Row;close?:()=>void}){
  const [initial]=useState(project);
  const [kind,choose]=useState(initial?.project_type||"团队项目");
  const isEdit=!!initial;
  const types={"团队项目":"团队项目","独立竞赛":"独立竞赛",general:"常规项目"};
  if(isEdit)types[kind]=projectType(kind);
  const basics:Field[]=[
    ["name","项目名称","text",true],["project_type","类型",types,true],["status","状态",states,true],
  ];
  const fields:Field[]=isEdit?[...basics,["description","简介","area"],["tech_stack","技术与工具，用逗号隔开","tags"],
    ["technical_notes","技术说明","area"],["goals","项目目标","area"],["retrospective","回顾","area"]]:
    [...basics,...(kind==="独立竞赛"?[["contest","竞赛名称"],["due","截止日期","date"]] as Field[]:[]),
       ["progress_summary","上次进展（可选）","area"],["plan_summary","下一步（可选）","area"]];
  return <div className="veil centered" onMouseDown={e=>{if(e.target===e.currentTarget)protect(close,e.currentTarget)}}>
    <section className="paper project-dialog" role="dialog" aria-modal="true" aria-labelledby="project-dialog-title"
        onChange={e=>{const el=e.target as HTMLSelectElement;if(el.name==="project_type")choose(el.value)}}>
      <div className="row"><h2 id="project-dialog-title">{isEdit?"编辑信息":"新建项目"}</h2>
        <button className="icon x" aria-label="关闭" onClick={e=>protect(close,e.currentTarget.closest("section"))}><X size={18}/></button></div>
      {!isEdit&&kind==="独立竞赛"&&<small>竞赛名称与截止日期会保存在项目简介里。</small>}
      <Form fields={fields} initial={initial||{project_type:"团队项目",status:"active"}} edit={isEdit} cancel={close}
        submit={isEdit?"保存更改":"创建项目"}
        onSave={(body,id)=>{
          if(!isEdit){
            const {contest,due,...entry}=body;
            if(contest||due)entry.description=[contest&&"竞赛名称　"+contest,due&&"截止日期　"+due].filter(Boolean).join("\n");
            return change("create_project",entry,{},undefined,"已创建项目 · "+entry.name,id);
          }
          return change("edit_project",body,{project_id:initial.id},initial.rev,"已更新项目信息",id)
        }} afterSave={r=>{if(isEdit)close();else desk().go("project",r.id)}}/>
    </section>
  </div>
}
function ArchiveBar({res,source,select}){
  const d=res.data, health=d?.archive_health||{};
  const counts={...d?.archive_counts,"":d?.counts?.archived};
  const issues=Object.entries(health).filter(([,v])=>v!=="ok").map(([k,v])=>
    (sourceNames[k]||"项目关联表")+(v==="partial"?" 部分会话无法读取":" 暂时无法读取"));
  const stamp=res.dataUpdatedAt?new Date(res.dataUpdatedAt).toLocaleTimeString("zh-CN",{hour12:false}):"";
  return <section className="archive-bar" aria-label="归档同步">
    <div className="archive-filters">
      <div className="pills" role="group" aria-label="归档来源">
        {Object.entries(sourceNames).filter(([k])=>!k||health[k]||counts[k]||k===source).map(([k,name])=>
          <button key={k} aria-pressed={source===k} onClick={()=>select(k)}>
            {!k&&<Archive size={15}/>}{name}<span className="num">{d?counts[k]||0:"…"}</span>
          </button>)}
      </div>
      <div className="archive-check">
        {stamp&&<time title="上次检查本机归档">{stamp}</time>}
        <button className="text" onClick={()=>res.refetch()} disabled={res.isFetching} aria-label="刷新归档">
          <RefreshCw size={14}/>{res.isFetching?"正在检查":"刷新归档"}
        </button>
      </div>
    </div>
    {d&&<small>{Object.keys(health).length?
      "关联会话归档后，项目会显示在这里。多个来源合并显示，项目进度保持不变。":
      "当前只显示本机归档，尚未关联 AI 会话。"}</small>}
    {issues.length>0&&<small className="archive-warning" role="status">{issues.join("，")}。请稍后刷新归档。</small>}
  </section>
}

function Directory(){
  const place=useDesk(s=>s.place);
  const [status="",kind="",term="",page="1",source=""]=place.filters||[];
  const archived=status==="archived";
  const [q,set]=useState(term);
  const delayed=useDelay(q);
  const res=useRead("directory",{}, {q:delayed||undefined,status:status||undefined,project_type:kind||undefined,
    page:Number(page),archive_source:archived&&source||undefined},true,archived?30_000:false);
  const d=res.data;
  function update(what=status,type=kind,search=q,n=1,origin=source){
    remember({filters:[what,type,search,String(n),what==="archived"?origin:""]});
  }
  const tabs={"":"全部",...states};
  const counts={...d?.counts,"":d?.all_count};
  const totalPages=Math.ceil((d?.total||0)/20);
  const searchActive=q||kind||status;
  const found=d?.items||[];
  return <main className="project-directory">
    <Head title="项目册" kicker="工作记录">
      <Filter value={q} set={s=>{set(s);update(status,kind,s)}} placeholder="查找项目"/>
      <Add onClick={()=>desk().modal("project")}>新建项目</Add>
    </Head>
    <div className="directory-toolbar">
      <div className="pills" aria-label="项目状态">
        {Object.entries(tabs).map(([s,label])=><button key={s} aria-pressed={s===status} onClick={()=>update(s)}>
          {label} <span className="num">{d?counts[s]||0:"…"}</span>
        </button>)}
      </div>
      <select aria-label="项目类型" value={kind} onChange={e=>update(status,e.target.value)}>
        <option value="">全部类型</option>
        {Array.from(new Set<string>([...(d?.types||[]),...(kind?[kind]:[])])).map(t=><option key={t} value={t}>{projectType(t)}</option>)}
      </select>
    </div>
    {archived&&<ArchiveBar res={res} source={source} select={s=>update(status,kind,q,1,s)}/>}
    <div className="project-table" role="table" aria-label="项目目录">
      <div className="project-tr project-th" role="row">
        {["编号",archived?"名称 / 归档来源":"名称","类型",archived?"项目状态":"状态","上次进展","更新"].map(h=><span key={h} role="columnheader">{h}</span>)}
      </div>
      <Result res={res} allowEmpty>
        {found.map((p,i)=><button key={p.id} className="project-tr project-record" data-row data-focus-key={"project-"+p.id}
            onClick={()=>desk().go("project",p.id)} aria-label={"打开项目 "+p.label}>
          <span className="num serial">{String((d.page-1)*20+i+1).padStart(2,"0")}</span>
          {archived?<span className="project-name archived-name">
            <b>{p.label}</b><small>{sourceList(p)}</small>
          </span>:<b className="project-name truncate" title={p.label}>{p.label}</b>}
          <span className="project-type truncate" title={projectType(p.project_type)}>{projectType(p.project_type)}</span>
          <Badge state={p.status}/>
          <span className="progress-text truncate" title={p.progress}>{p.progress||"还没有记录进展"}</span>
          <time>{time(p.updated_at)}</time><span className="open-project text">打开 <ArrowRight size={15}/></span>
        </button>)}
        {d&&!found.length&&<div className="empty"><FolderOpen/>
          <h2>{archived&&!q&&!kind?(source?sourceNames[source]+" 暂无已归档项目":"暂无已归档项目"):
            searchActive?"没有符合「"+(q||projectType(kind||states[status]))+"」的项目":"还没有项目"}</h2>
          {searchActive?<button className="key" onClick={()=>{set("");update("","","")}}>清除筛选</button>:
          <><p>创建第一个项目，记录上次进展与下一步。</p><Add onClick={()=>desk().modal("project")}>新建项目</Add></>}
        </div>}
      </Result>
    </div>
    {d?.total>0&&<div className="pages row"><small>共 {d.total} 个项目 · 显示 {(d.page-1)*20+1}–{(d.page-1)*20+found.length}</small>
      {totalPages>1&&<div className="actions">{[d.page-1,...Array.from({length:totalPages},(_,i)=>i+1).filter(n=>Math.abs(n-d.page)<3),d.page+1].map((n,i,a)=>
        <button key={i} className="key small" disabled={n<1||n>totalPages||n===d.page} aria-current={n===d.page?"page":undefined}
          onClick={()=>{update(status,kind,q,n);document.querySelector(".viewport")?.scrollTo(0,0)}}>{!i?"上一页":i===a.length-1?"下一页":n}</button>)}</div>}</div>}
  </main>
}

function Current({p}){
  const [editing,edit]=useState<Key>();
  return <section className="paper latest">
    <div className="row"><h3>当前状态</h3><small>已保存 · <time>{time(p.updated_at).slice(-5)}</time></small></div>
    {(["progress_summary","plan_summary"] as Key[]).map(k=><div key={k} className={"project-step "+k}>
      <div className="row"><small>{k==="progress_summary"?"上次进展":"下一步"}</small>
        {editing!==k&&<button className="text" data-write disabled={p.protected_fields?.includes(k)}
          onClick={()=>protect(()=>edit(k))}>改{title[k]}</button>}
      </div>
      {editing===k?<ProgressEditor project={p} only={k} close={()=>edit(undefined)}/>:<p>{p[k]||(k==="progress_summary"?"还没有记录进展":"还没有写下一步")}</p>}
    </div>)}
    <small className="project-hint">两项可以单独保存，也可以在「续写进展」里一起修改。</small>
  </section>
}
function Timeline({p}){
  return <section className="paper project-history"><h3>进展时间线</h3>
    {!p.timeline?.length&&<p>还没有进展变更记录。</p>}
    {p.timeline?.map((r,i)=><article key={r.at+"-"+i}><time>{time(r.at)}</time>
      {r.changes?.length?r.changes.map(v=><div key={v.field}>
        <small>{title[v.field]}</small><p>{v.before||"（空）"} <ArrowRight size={14}/> {v.after||"（空）"}</p>
      </div>):r.fields.length?<p>已修改{r.fields.map(k=>title[k]).join("与")} · 此次审计仅记录字段名</p>:
          <p>项目有过更新 · 旧版没有记录变更明细</p>}
    </article>)}
  </section>
}
function Related({items,label="关联内容",tail=null as any}){
  return <section className="paper related"><div className="row"><h3>{label}</h3>{tail}</div>
    {items.length?items.map(h=><button key={h.kind+h.id} className="line" data-focus-key={h.kind+"-"+h.id}
        onClick={()=>desk().go(h.kind,h.id)}>
      <small className={h.kind}>{{memory:"记忆",asset:"素材",knowledge:"笔记",source:"来源"}[h.kind]}</small>
      <b>{h.label}</b><ChevronRight size={15}/></button>):<p>还没有{label}。</p>}
  </section>
}
function Recap({p,short=false}){
  return <section className="paper recap">
    <div className="row"><h3>回顾</h3><button className="text" onClick={()=>desk().go("memory",undefined,"reports")}>查看全部回顾 <ArrowRight size={14}/></button></div>
    {p.retrospective&&<p>{p.retrospective}</p>}
    {!p.reviews.length&&!p.retrospective&&<p>日报和周报里还没有提及这个项目。</p>}
    {p.reviews.slice(0,short?1:undefined).map(r=><button className="line" data-focus-key={"review-"+r.id} key={r.id} onClick={()=>desk().go("memory",undefined,"reports",[r.id])}>
      <b>{r.label}</b><span>{r.hint}</span><ChevronRight size={15}/></button>)}
  </section>
}
function Technical({p}){
  const data=[["项目编号",p.id],["创建时间",date(p.created_at)],["来源",origins[p.origin]||p.origin],
      ["记忆",p.memories.length+" 条"],["素材",p.assets.length+" 件"],["最近同步",mirrors[p.mirror]||p.mirror],
      ["技术与工具",p.tech_stack?.join("、")],["技术说明",p.technical_notes],["项目目标",p.goals],["简介",p.description]];
  return <dl className="project-facts">{data.map(([label,v])=>v?<div key={label}><dt>{label}</dt><dd>{v}</dd></div>:null)}</dl>
}
function ProjectDetail({id}){
  const read=useRead("project",{project_id:id});
  const summary=useRead("orrery");
  const drive=useRead("drive");
  const backup=driveStatus(drive.data);
  const [edit,editing]=useState(false);
  const current=useDesk(s=>s.place.state?.pane||"overview");
  const [pane,set]=useState(current);
  const [remove,ask]=useState(false);
  const p=read.data;
  // 只有成功显示项目详情才算打开，悬停、切换星点、搜索预览或后台读取都不记入。
  useEffect(()=>{
    if(p?.id===id&&p.status!=="deprecated"&&!desk().locked)native("project-opened:"+id);
  },[id,p?.id]);
  if(!p)return <main><Result res={read}/>{read.isError&&<button className="text" onClick={()=>desk().go("project")}>打开项目册</button>}</main>;
  const tabs={overview:"概览",steps:"进展与下一步",memories:"记忆 "+p.memories.length,assets:"素材 "+p.assets.length,links:"关联 "+p.links.length,tech:"技术信息",review:"回顾"};
  const more=[...p.memories.slice(0,1),...p.assets.slice(0,1),...p.links.slice(0,1)];
  const changeTab=(key:string)=>{set(key);remember({state:{pane:key}});document.querySelector(".viewport")?.scrollTo(0,0)};
  return <main className="project-detail">
    <div className="project-header">
      <div className="row project-top">
        <div>
          <div className="name-line"><h1 title={p.name}>{p.name}</h1><Badge state={p.status}/></div>
          <small>{projectType(p.project_type)}　·　编号 <span className="num" title={p.id}>{p.id.slice(0,8)}</span>　·　更新于 <time>{time(p.updated_at)}</time></small>
        </div>
        <div className="actions"><button data-write className="key" onClick={()=>protect(()=>editing(true))}>编辑信息</button>
          <button data-write className="key blue" data-focus-key="progress" onClick={()=>desk().go("project",p.id,"progress")}><NotebookPen size={16}/>续写进展</button></div>
      </div>
      <Tabs items={tabs} value={pane} set={changeTab}/>
    </div>
    {p.status==="deprecated"&&<div className="row disabled-project"><span>此项目已停用，不会出现在首页。</span>
      <button className="key" data-write onClick={()=>protect(()=>void change("edit_project",{status:"active"},{project_id:id},p.rev,"已重新启用项目"))}>重新启用</button>
      <button className="key danger" data-write onClick={()=>protect(()=>ask(true))}>删除项目</button></div>}
    <div className="project-columns">
      <div className="project-main">
        {["steps","overview"].includes(pane)&&<Current p={p}/>}
        {pane==="overview"&&<>
          <Related items={more} tail={<button className="text" onClick={()=>protect(()=>changeTab("links"))}>查看关联 <ChevronRight size={14}/></button>}/>
          <Recap p={p} short/>
        </>}
        {pane==="steps"&&<Timeline p={p}/>}
        {["memories","assets","links"].includes(pane)&&<Related items={p[pane]} label={{memories:"记忆",assets:"素材",links:"关联笔记"}[pane]}/>}
        {pane==="tech"&&<section className="paper"><h3>技术信息</h3><Technical p={p}/></section>}
        {pane==="review"&&<Recap p={p}/>}
      </div>
      <aside className="project-side">
        <div className="paper"><Identity data={summary.data||{}}/></div>
        <section className="paper todo"><h3>待办</h3><Counts data={summary.data} drive={drive.data}/></section>
        <section className="paper linked-sync">
          <div className="row"><h3>备份</h3><button className="text" onClick={()=>desk().go("sync")}>管理备份 <ArrowRight size={14}/></button></div>
          <div className="row"><span>Google 云端硬盘</span><small className={backup.tone}>{backup.text}</small></div>
        </section>
        <details className="paper"><summary>技术信息</summary><Technical p={p}/></details>
      </aside>
    </div>
    {edit&&<ProjectDialog project={p} close={()=>editing(false)}/>}
    {remove&&<div className="veil centered"><section role="dialog" aria-modal="true" aria-label="删除项目" className="paper confirm-leave">
      <h3>删除「{p.name}」？</h3>
      <p>{p.memories.length} 条记忆和 {p.assets.length} 件素材会保留并解除项目关联。原始文件保持不变。此操作不可撤销。</p>
      <div className="actions"><button autoFocus className="key" data-close onClick={()=>ask(false)}>取消</button>
        <button className="key danger" data-write onClick={async()=>{
          const r=await change("delete_project",{}, {project_id:id},p.rev,"已删除项目记录");
          if(r)desk().go("project");
        }}>删除项目</button>
      </div>
    </section></div>}
  </main>
}
export function Projects(){
  const id=useDesk(s=>s.place.id);
  return id?<ProjectDetail key={id} id={id}/>:<Directory/>;
}
