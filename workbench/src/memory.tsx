import { useState, useEffect, useRef } from "react";
import { ArrowRight, Check, ChevronRight, CircleCheck, Eye, FileText, Filter as FilterIcon, FolderArchive, History as Recover, NotebookPen, Pencil, Search, ShieldCheck, X } from "lucide-react";
import { change, desk, db, useRead, usePages, useDesk, useDelay, jump, native, date, time, protect, remember, say, offerUndo, type Row } from "./bridge";
import { Add, Head, Form, More, Result, Detail, Filter, Hits, categories, statuses, grades, Source } from "./ui";
import { History } from "./history";
import "./memory.css";
const pathOf=(r:Row)=>({memory_id:r.id});
const pending=(r:Row)=>["active","expiring_soon"].includes(r.expiration_status)&&["C","D"].includes(r.verification_grade)&&!r.reviewed;
const statusOf=(r:Row)=>r.expiration_status==="expiring_soon"?"即将到期":r.expiration_status==="merged"?"已合并":
    r.expiration_status!=="active"?statuses[r.expiration_status]||"非活跃":pending(r)?"待核实":r.reviewed?"已核实":"活跃";
const fields={title:"名称",content:"原文",category:"分类",confidence:"置信度",expiration_status:"状态"};
const Grade=({item})=><span className={"grade grade"+item.verification_grade} title={grades[item.verification_grade]}> {item.verification_grade} 级</span>;

function Queue({scope,select,counts}){
  return <section className="queue-cards" aria-label="独立队列">
    {[["verify","待核实",counts?.unverified,"C/D 级 · 活跃或即将到期"],["review","修改审批",counts?.approvals,"待处理申请"]].map(([id,label,n,note])=>
      <button className={"queue-card "+id} key={String(id)} data-focus-key={"queue-"+id} aria-pressed={id===scope} onClick={()=>select(id)}>
        <i aria-hidden="true"/><span>{label}</span><b className="num">{n??"…"}</b>
        <small>{note}</small><span className="text">查看队列 <ArrowRight size={14}/></span>
      </button>)}
  </section>
}
function ReviewCard({id,advance}){
  const read=useRead("approval",{approval_id:id});
  const item=read.data;
  const [comment,set]=useState(false);
  const [gone,mark]=useState(false);
  const busy=useDesk(s=>s.busy);
  const decide=async(decision:string)=>{
    const r=await change("decide",{decision},{approval_id:id},item.rev,
      decision==="approved"?"已批准修改 · "+(item.target_title||item.summary):"已拒绝修改");
    if(r){advance();return}
    if(desk().locked||!read.data)return;
    const latest=await read.refetch();
    if(latest.data&&latest.data.status!=="pending"){
      mark(true);say("该申请已撤回，无需处理");
    }
  };
  useEffect(()=>{if(gone){const t=setTimeout(advance,2000);return()=>clearTimeout(t)}},[gone]);
  return <Result res={read}>{item&&<section className="memory-document approval-document">
    <small>修改审批 · {gone?"已撤回":"待处理申请"}</small>
    <h3>{item.target_title||item.summary}</h3>
    <p>申请人　{item.requested_by==="desktop_ui"?"桌面端本人":item.requested_by} · {time(item.created_at)}</p>
    {item.changes.map(c=><div className="approval-change" key={c.field}>
      <h4>{fields[c.field]||c.field}</h4>
      <small>当前内容</small><p>{c.before||"（空）"}</p>
      <small>申请改为</small><p>{c.after||"（空）"}</p>
    </div>)}
    <small>申请理由</small><p>{item.reason||item.summary}</p>
    {item.source?.state==="available"&&<Source value={item.source}/>}
    {item.decision_note&&<p>需补充　{item.decision_note}</p>}
    {!item.can_approve&&!gone&&<p className="warn">原文或申请状态已更新，请重新核对。</p>}
    {!gone&&<div className="actions">
      <button className="key blue" data-write disabled={busy||!item.can_approve||!item.changes.length} onClick={()=>void decide("approved")}>批准</button>
      <button className="key danger" data-write disabled={busy} onClick={()=>void decide("rejected")}>拒绝</button>
      <button className="key" data-write disabled={busy} onClick={()=>set(true)}>要求补充</button>
    </div>}
    {comment&&<Detail label="要求补充" close={()=>set(false)}>
      <h2>要求补充</h2><p>说明会留在本机，申请保持待处理。不会自动联系申请人。</p>
      <Form fields={[["note","需要补充什么","area",true]]} initial={{note:item.decision_note||""}}
        cancel={()=>set(false)} submit="记录补充要求"
        onSave={(b,key)=>change("supplement",b,{approval_id:id},item.rev,"已记录补充要求",key)}
        afterSave={()=>set(false)}/>
    </Detail>}
  </section>}</Result>
}
function Merge({r,close,done}){
  const [q,set]=useState("");
  const res=usePages("memories",{category:r.category,verification_status:r.verification_status,expiration_status:"active",query:useDelay(q)||undefined,limit:50});
  const [target,choose]=useState<Row>();
  const available=res.items.filter(x=>x.id!==r.id);
  const busy=useDesk(s=>s.busy);
  return <Detail label="合并记忆" close={close}>
    <h2>把「{r.title}」合并到哪条记忆？</h2>
    <p>只能合并同分类、同等级的活跃记忆。</p>
    <Filter placeholder="查找目标记忆" value={q} set={set}/>
    <Result res={res} allowEmpty>
      {!available.length&&<p>没有匹配的目标记忆</p>}
      {available.map(x=><button key={x.id} className="line" onClick={()=>choose(x)} aria-pressed={target?.id===x.id}>
        <Grade item={x}/><b>{x.title}</b><ChevronRight size={16}/></button>)}
      <More res={res}/>
    </Result>
    {target&&<section className="merge-note">
      <h3>合并到「{target.title}」</h3>
      <p>合并后保留目标记忆，本条标记为已合并并保留来源记录，可从目标的历史回退正文。</p>
      <button className="key blue" data-write disabled={busy} onClick={async()=>{
        const result=await change("merge",{primary_id:target.id,duplicates:[{id:r.id,rev:r.rev}],reason:"手动合并同类重复记忆"},
            {},target.rev,"已合并到「"+target.title+"」· 可从历史回退");
        if(result)done(target.id);
      }}>合并</button>
    </section>}
  </Detail>
}

function Evidence({r}){
  const s=r.source;
  return <section className="evidence-block">
    <h4>依据</h4>
    {s?.state==="available"&&s.source_id?<button className="evidence-link" data-focus-key={"source-"+s.source_id} onClick={()=>desk().go("source",s.source_id)}>
      <i/><span>来源笔记「{s.label}」</span><span className="text">打开原位置 <ChevronRight size={14}/></span></button>:
      <div className="evidence-empty">{s?.label==="没有附材料"?"还没有附来源笔记":"来源已不可用"}</div>}
    {s?.quote&&s.state==="available"&&<blockquote>{s.quote}</blockquote>}
    {[...r.evidence_assets,...r.impacted,...r.related].map(h=><button key={h.kind+h.id} className="evidence-link" data-focus-key={h.kind+"-"+h.id} onClick={()=>jump(h)}>
      <i/><span>{{asset:"素材",knowledge:"关联笔记",memory:"相关记忆"}[h.kind]}「{h.label}」</span>
      <span className="text">{h.kind==="asset"?"预览":"打开"}<ChevronRight size={14}/></span></button>)}
  </section>
}
function MemoryContent({r,advance,changeFocus}){
  const busy=useDesk(s=>s.busy);
  const [mode,stage]=useState("");
  const [editing,hold]=useState<Row>();
  const [error,fail]=useState("");
  const [seen,saw]=useState(r.rev);
  const [writing,start]=useState(false);
  const stale=seen!==r.rev&&!writing;
  const active=["active","expiring_soon"].includes(r.expiration_status);
  const path=pathOf(r);
  const reason="本人在记忆页逐条核实当前版本";
  async function act(op:string,body:Row,message:string,next=false){
    fail("");start(true);
    try{
      const result=await change(op,body,path,r.rev,message);
      if(!result){
        if(!desk().locked&&desk().msg!=="已取消确认，未做更改"){
          fail(desk().msg||"操作未完成，请重试");
          void db.invalidateQueries({queryKey:["memory",path]});
        }
        return;
      }
      if(result.approval_id){stage("");return}
      saw(result.rev);stage("");
      if(op==="retire_memory"){
        offerUndo(()=>change("review_memory",{action:"restore",reason:"撤销本次归档"},path,result.rev,"已撤销归档"));
      }
      if(next)advance();
    }finally{start(false)}
  }
  return <section className="memory-document">
    {stale&&<div className="revision-alert">这条记忆刚被更新过，请重新核对
      <button className="text" onClick={()=>saw(r.rev)}>已核对新版</button></div>}
    {error&&<p className="error" role="alert">{error} <button className="text" onClick={()=>{fail("");void db.invalidateQueries({queryKey:["memory",path]})}}>重试读取</button></p>}
    <div className="row"><h3>{r.title}</h3><Grade item={r}/></div>
    <div className="memory-meta"><span>{categories[r.category]}</span><span>{statusOf(r)}</span>
      <time>{time(r.updated_at)}</time>{r.expires_at&&<span>{date(r.expires_at)} 到期</span>}</div>
    <small>原文</small>
    {editing?<Form initial={editing} fields={[["title","名称"],["content","原文","area",true],["category","分类",categories,true],
      ...(r.verification_grade!=="A"?[["tags","标签","tags"]] as any:[]),["reason","修改理由","text",true]]}
      edit submit="保存修改" cancel={()=>hold(undefined)} onSave={(b,key)=>change("edit_memory",b,path,editing.rev,
        "已修改「"+(b.title||r.title)+"」"+(pending(editing)?"，仍待核实":""),key)}
      afterSave={v=>{saw(v.rev||r.rev);hold(undefined)}}/>:<p className="memory-original">{r.content}</p>}
    {!!r.tags?.length&&<div className="tags">{r.tags.map(t=><span key={t}>{t}</span>)}</div>}
    <Evidence r={r}/>
    {!editing&&<>
      {pending(r)&&<p className="review-policy">确认只核实本次修订。晋为 A 级须在原生窗口逐条确认。</p>}
      <div className="actions memory-actions">
        {pending(r)&&<button className="key blue" data-write disabled={busy||stale} onClick={()=>void act("review_memory",{action:"check",reason},
          "已确认「"+r.title+"」· 待核实还剩 "+Math.max(0,(db.getQueryData<Row>(["memory_counts",{},{}])?.unverified||1)-1),true)}>
          <Check size={16}/>{writing?"确认中…":"确认"}</button>}
        {active&&<button className="key" data-write disabled={busy||stale} onClick={()=>hold(r)}>改为…</button>}
        {active&&["B","C"].includes(r.verification_grade)&&<button className="key" data-write disabled={busy||stale}
          onClick={()=>stage("lower")}>降级</button>}
        {r.expiration_status==="active"&&r.verification_grade!=="A"&&<button className="key" data-write disabled={busy||stale} onClick={()=>stage("merge")}>合并到…</button>}
        {active&&<button className="key" data-write disabled={busy||stale} onClick={()=>stage("archive")}>归档</button>}
        {!active&&r.expiration_status!=="merged"&&r.verification_grade!=="A"&&<button className="key" data-write onClick={()=>void act("review_memory",{action:"restore",reason:"恢复归档记录"},"已恢复记忆")}>恢复记忆</button>}
      </div>
      <div className="actions memory-links">
        <History item={r} kind="memory"/>
        {active&&<button className="text" data-write disabled={busy||stale} onClick={()=>void act("confirm_memory",{intent:"confirm_this_memory",reason:"本人逐条确认所显示的原文"},"已在原生窗口确认「"+r.title+"」",pending(r))}>在原生窗口确认</button>}
      </div>
    </>}
    {mode==="merge"&&<Merge r={r} close={()=>stage("")} done={(id)=>{stage("");changeFocus(id)}}/>}
    {["archive","lower"].includes(mode)&&<div className="veil centered"><section className="paper confirm-leave" role="dialog" aria-modal="true" aria-label={mode==="lower"?"降级记忆":"归档记忆"}>
      <h3>{mode==="lower"?"降级":"归档"}「{r.title}」？</h3>
      <p>{mode==="lower"?"降为 D 级，保留原文和历史并加入待核实队列。":"归档后不进入待核实与检索默认结果，可在「含归档」中找回。"}</p>
      <div className="actions"><button className="key" autoFocus data-close onClick={()=>stage("")}>取消</button>
        <button className="key danger" disabled={busy} data-write onClick={()=>mode==="lower"?void act("review_memory",{action:"downgrade",reason:"本人要求重新核对"},"已降为 D 级"):
          void act("retire_memory",{mode:"archived",reason:"本人归档这条记忆"},"已归档「"+r.title+"」",true)}>{mode==="lower"?"降级":"归档"}</button>
      </div>
    </section></div>}
  </section>
}
function Reports({initial,close}){
  const list=usePages("reports",{limit:40});
  const [id,select]=useState(initial||"");
  const [kind,pick]=useState("");
  const items=kind?list.items.filter(r=>r.review_type===kind):list.items;
  const doc=items.find(r=>r.id===id)||items[0];
  const busy=useDesk(s=>s.busy);
  return <Detail label="日报与周报" className="report-sheet" close={close}>
    <small>复盘</small><h2>日报与周报</h2>
    <div className="actions">{["daily","weekly"].map(k=>
      <button className="key" data-write disabled={busy} key={k} onClick={async()=>{
        const r=await change(k,{save_to_vault:false},{},undefined,"已在本机生成"+(k==="weekly"?"周报":"日报"));
        if(r){pick(k);select(r.id)}
      }}>{k==="daily"?"生成今日日报":"生成近七天周报"}</button>)}</div>
    <div className="pills">{Object.entries({"":"全部",daily:"日报",weekly:"周报"}).map(([k,v])=>
      <button key={k} onClick={()=>{pick(k);select("")}} aria-pressed={k===kind}>{v}</button>)}</div>
    <Result res={list} allowEmpty>
      {!doc?<div className="empty"><FileText/><p>今天还没有可汇总的内容</p></div>:<>
        <select aria-label="查看历史报告" value={doc.id} onChange={e=>select(e.target.value)}>
          {items.map(r=><option value={r.id} key={r.id}>{r.title}</option>)}
        </select>
        <article><h3>{doc.title}</h3><p>{doc.summary}</p></article>
        <div className="actions"><button className="key" onClick={()=>native("copy-report:"+doc.id)}>复制摘要</button>
          <button className="text" disabled={!list.items.some(r=>r.review_type==="weekly"&&r.period_end<doc.period_end)} onClick={()=>{
            const last=list.items.find(r=>r.review_type==="weekly"&&r.period_end<doc.period_end);
            if(last){pick("weekly");select(last.id)}
          }}>查看上周</button>
        </div>
      </>}
      <More res={list}/>
    </Result>
  </Detail>
}
function MemoryRow({item,index,selected,choose,review}){
  const name=review?item.summary:item.title;
  return <button className="memory-row" data-row data-focus-key={(review?"approval-":"memory-")+item.id} onClick={choose}
      aria-pressed={selected}>
    <span className="num">{String(index+1).padStart(2,"0")}</span><i/>
    <span className="truncate" title={name}>{name}</span>
    {review?<small>待处理</small>:<><Grade item={item}/><small>{statusOf(item)}</small></>}
    <time>{time(review?item.created_at:item.updated_at).split(" ")[0]}</time>
  </button>
}
export function Memories(){
  const place=useDesk(s=>s.place);
  const start=place.state||{};
  const [scope,pick]=useState(start.scope||(["review","verify"].includes(place.tab||"")?place.tab:""));
  const [category,group]=useState(start.category||(["identity","goals","preferences","experiences","decisions"].includes(place.tab||"")?place.tab:""));
  const [search,query]=useState(start.search||"");
  const [inactive,include]=useState(!!start.inactive);
  const [sort,order]=useState(start.sort||"recent");
  const [selected,choose]=useState(place.selected||place.id||"");
  const [reports,show]=useState(place.tab==="reports");
  const [gone,removed]=useState("");
  const review=scope==="review";
  const verify=scope==="verify";
  const text=useDelay(search);
  const counts=useRead("memory_counts");
  const result=usePages("memories",{category:category||undefined,query:text||undefined,sort,
      needs_verification:verify||undefined,include_inactive:!verify&&inactive||undefined,limit:50},{},!review);
  const applications=usePages("approvals",{status:"pending",limit:50},{},review);
  const list=review?applications:result;
  const rows=review&&text?list.items.filter(x=>(x.summary+x.requested_by).toLowerCase().includes(text.toLowerCase())):list.items;
  const item=rows.find(x=>x.id===selected) || (!review&&place.id===selected&&selected?{id:selected}:rows[0]);
  const id=item?.id;
  const read=useRead("memory",{memory_id:id},{},!!id&&!review);
  const prevIds=useRef<string[]>([]);
  const own=useRef(false);
  useEffect(()=>{
    if(review&&selected&&prevIds.current.includes(selected)&&!rows.find(r=>r.id===selected)&&!own.current&&!list.isFetching&&!text&&!list.isPending){
      removed(selected);say("该申请已撤回，无需处理");
      const t=window.setTimeout(()=>removed(""),2000);
      return ()=>clearTimeout(t);
    }
    if(!list.isFetching){prevIds.current=rows.map(r=>r.id);own.current=false}
  },[list.dataUpdatedAt,review,selected]);
  useEffect(()=>{
    remember({state:{scope,category,search,inactive,sort},selected:id});
  },[scope,category,search,inactive,sort,id]);
  function selectQueue(s){
    protect(()=>{pick(s);query("");group("");choose("");include(false);remember({id:undefined,selected:undefined});removed("")});
  }
  function filter(updater:()=>void){
    protect(()=>{updater();choose("");remember({id:undefined,selected:undefined})});
  }
  function advance(){
    const i=rows.findIndex(r=>r.id===id);
    const next=rows[i+1]||rows[i-1];
    own.current=true;choose(next?.id||"");remember({id:undefined,selected:next?.id});
    requestAnimationFrame(()=>{
      const active=document.querySelector<HTMLElement>(".memory-row[aria-pressed=true]");
      active?.scrollIntoView({block:"nearest"});
    });
  }
  function openRow(key:string){
    protect(()=>{choose(key);remember({id:undefined,selected:key});removed("")});
  }
  function queues(){
    return <Queue scope={scope} select={selectQueue} counts={counts.data}/>
  }
  const none=review?"没有待处理的修改申请":verify?"没有待核实的记忆":"还没有记忆";
  const filtered=!!(text||category);
  return <main className="memory-page">
    <Head title="记忆" kicker="个人档案">
      <Filter value={search} set={s=>filter(()=>query(s))} placeholder={review?"查找申请":"查找记忆"}/>
      <Add onClick={()=>desk().modal("memory")}>记一笔</Add>
    </Head>
    <div className="memory-filters">
      <div className="pills">{Object.entries({"":"最近",...categories}).map(([k,v])=>
        <button key={k} onClick={()=>filter(()=>{group(k);pick("")})} aria-pressed={!scope&&category===k}>{v}</button>)}
      </div>
      <button className="text reports-action" title="复盘" onClick={()=>protect(()=>show(true))}>日报 / 周报</button>
      <button className="archive-switch" role="switch" aria-checked={inactive} disabled={!!scope}
        onClick={()=>filter(()=>include(!inactive))}>含归档 <i aria-hidden className="switch"/></button>
      <select aria-label="记忆排序" value={sort} disabled={review} onChange={e=>filter(()=>order(e.target.value))}>
        <option value="recent">最近更新</option><option value="earliest">最早更新</option><option value="title">名称顺序</option><option value="confidence">置信度</option>
      </select>
    </div>
    {!scope && category==="identity" && <section className="private-identity" aria-label="加密个人资料">
      <ShieldCheck size={23} aria-hidden="true"/>
      <div>
        <h3>加密个人资料</h3>
        <p>姓名、班级、学号、GitHub 用户名和匿名提交邮箱</p>
        <small>查看、修改和恢复时需验证 Windows 账户密码。已授权的 AI 可按需读取。</small>
      </div>
      <div className="actions">
        <button className="key small" title="从本机加密备份单独恢复个人资料" onClick={()=>protect(()=>native("private-identity:restore"))}><Recover size={15}/>从备份恢复</button>
        <button className="key small" onClick={()=>protect(()=>native("private-identity:edit"))}><Pencil size={15}/>修改</button>
        <button className="key blue small" onClick={()=>protect(()=>native("private-identity:view"))}><Eye size={15}/>查看</button>
      </div>
    </section>}
    {queues()}
    <div className="memory-grid">
      <section className="memory-list" data-scroll role="region" aria-label={review?"修改审批队列":verify?"待核实队列":"记忆列表"}>
        <Result res={list} allowEmpty>
          {gone&&<div className="memory-withdrawn">已撤回</div>}
          {rows.map((r,i)=><MemoryRow key={r.id} item={r} index={i} review={review} selected={id===r.id} choose={()=>openRow(r.id)}/>)}
          {!rows.length&&<div className="empty">
            <CircleCheck/><h3>{filtered?"没有符合筛选的记录":none}</h3>
            {filtered?<button className="text" onClick={()=>selectQueue(scope)}>清除筛选</button>:review?
              <p>外部工具目前是只读的，不能提交修改。</p>:verify?<p>C、D 级记忆在活跃或即将到期时会出现在这里。</p>:
              <><p>把重要的决定、偏好和经历留在本机。</p><Add onClick={()=>desk().modal("memory")}>记一笔</Add></>}
          </div>}
          <More res={list}/>
        </Result>
      </section>
      <section className="memory-pane" key={id||scope} data-scroll role="region" aria-label={review?"申请详情":"记忆详情"}>
        {id?review?<ReviewCard id={id} advance={advance}/>:<Result res={read}>
          {read.data&&<MemoryContent r={read.data} advance={advance} changeFocus={key=>{
            pick("");group("");query("");choose(key);remember({id:key,selected:key})
          }}/>}
        </Result>:<div className="empty"><FileText/><span>{review?"选择一条申请查看对照":"选择一条记忆查看原文与依据"}</span></div>}
      </section>
    </div>
    {reports&&<Reports initial={place.tab==="reports"?place.filters?.[0]:undefined} close={()=>{if(place.tab==="reports")desk().back();else show(false)}}/>}
  </main>
}
