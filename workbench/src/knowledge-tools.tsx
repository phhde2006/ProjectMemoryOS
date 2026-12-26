import { useState } from "react";
import { ChevronRight, Check, ClipboardList } from "lucide-react";
import { usePages, useRead, useDesk, desk, protect, change, jump, time, say, type Row } from "./bridge";
import { Result, Form, More } from "./ui";
import { NoteDiff } from "./history";

const stages=["读入原稿","检查敏感内容","登记出处","提取要点","写入笔记","关联知识","核对分歧","候选记忆","写入笔记库"];
const status={waiting:"等待",running:"进行中",done:"完成",skipped:"跳过",blocked:"已拦截",failed:"中断",warning:"本机提取"};

function Run({id}){
  const run=useRead("wiki_run",{job_id:id},{},!!id, false);
  const r=run.data;
  return <Result res={run}>{r&&<>
    <div className="run-steps">
      {stages.map((label,i)=>{
        const s=r.stages[i];
        return <div key={label} className={s.state}><span className="num">0{i+1}</span>
          <span>{label}</span><small>{status[s.state]||"等待"}</small></div>
      })}
    </div>
    {r.knowledge_id&&<button className="key blue" onClick={()=>desk().go("knowledge", r.knowledge_id,"list")}>读整理好的笔记</button>}
    {r.candidate_memory_ids.map(k=><button key={k} className="line" onClick={()=>desk().go("memory",k)}>核对候选记忆 <ChevronRight size={15}/></button>)}
    {r.status==="failed"&&<button className="text" onClick={()=>desk().go("ops",undefined,"jobs")}>查看任务记录</button>}
  </>}</Result>
}

function Wiki({inbox,showInbox,pick}){
  const [job,set]=useState("");
  const [ai,online]=useState(false);
  const ignored=useDesk(s=>s.ignoredInbox);
  const busy=useDesk(s=>s.busy);
  const archive=usePages("materials",{}, {}, !showInbox);
  const jobs=usePages("jobs",{job_type:"wiki_ingest",limit:12});
  const id=job||jobs.items[0]?.id;
  const visible=inbox.items.filter(r=>!ignored.includes(r.id));
  const sys=useRead("system");
  const providers=sys.data?.models.filter(m=>m.enabled&&m.configured)||[];
  async function start(b,key?:string) {
    const useAI=ai&&!!providers.length;
    const r=await change("run_wiki",{...b,use_ai:useAI,extract_memories:useAI},{},undefined,"已提交整理任务",key);
    if(r)set(r.job_id);
    return r;
  }
  return <div className="knowledge-tools">
    <section className="paper">
      <div className="row"><h2>{showInbox?"收件箱":"本机整理"}</h2>
        <button className="text" onClick={()=>pick(showInbox?"organize":"inbox")}>{showInbox?"粘贴原文":"查看收件箱"} <ChevronRight size={15}/></button></div>
      <details><summary>查看规则</summary><p>原稿留在原处。先检查敏感内容，再提取要点并登记来源。默认仅用本机规则，重复提交相同材料会复用整理记录。</p></details>
      {providers.length>0?<label className="enable-ai"><input checked={ai} onChange={e=>online(e.target.checked)} type="checkbox"/>外部 AI 辅助整理并提议记忆，每次发送前确认</label>:
        <p>仅在本机整理。<button className="text" onClick={()=>pick("ai")}>外部 AI 授权</button></p>}
      {showInbox?<><Result res={inbox} hint="收件箱里暂时没有新材料。可将剪藏放入 00-Inbox。">
        {visible.map(m=><div className="know-row" key={m.id} data-row>
          <div><small>{m.source_type.toUpperCase()}　·　{time(m.updated_at)}</small><h3>{m.title}</h3></div>
          <div className="actions"><button className="key" data-write disabled={busy} onClick={()=>start({inbox_id:m.id})}>转为笔记</button>
            <button className="text" title="本次解锁期间隐藏，保留原稿" onClick={()=>{
              useDesk.setState({ignoredInbox:[...ignored,m.id]});say("本次解锁期间已忽略，原稿保留");
            }}>忽略</button></div>
        </div>)}
      </Result>
      {!!ignored.length&&<button className="text" onClick={()=>useDesk.setState({ignoredInbox:[]})}>显示本次忽略的条目（{ignored.length}）</button>}
      <More res={inbox}/></>:<>
        <Form fields={[["title","手稿标题","text",true],["text","粘贴原文","area",true]]} submit={ai?"核对并交给 AI":"开始整理"} onSave={start}/>
        <h4>已经整理的材料</h4>
        <Result res={archive} hint="还没有已整理的材料。">
          {archive.items.map(m=><button key={m.id} className="line" data-focus-key={"source-"+m.id} onClick={()=>desk().go("source",m.id)}>
            <b>{m.title}</b><small>{time(m.updated_at)}</small><ChevronRight size={15}/></button>)}</Result>
        <More res={archive}/>
      </>}
    </section>
    <section className="paper">
      <div className="row"><h3>整理进度</h3><button className="text" onClick={()=>desk().go("ops",undefined,"jobs")}>任务记录</button></div>
      {id?<><select aria-label="整理任务" value={id} onChange={e=>set(e.target.value)}>
        {job&&!jobs.items.some(j=>j.id===job)&&<option value={job}>刚提交的任务</option>}
        {jobs.items.map(j=><option key={j.id} value={j.id}>{time(j.updated_at)} · {j.message||"整理手稿"}</option>)}
      </select><Run id={id}/></>:<p>还没有运行过整理任务。</p>}
    </section>
  </div>
}

function Tasks(){
  const tasks=usePages("article_tasks");
  const busy=useDesk(s=>s.busy);
  const [all,show]=useState(false);
  const visible=tasks.items.filter(r=>all||r.state==="open");
  const update=(r,action)=>change("task_choice",{action,line:r.line},{knowledge_id:r.id},r.rev,"已更新来源笔记的待办状态");
  return <section className="paper">
    <div className="row"><h2>任务追踪</h2><button className="text" onClick={()=>show(!all)}>{all?"只看待办":"包括已完成和已忽略"}</button></div>
    <p>读取笔记中的 Markdown 待办，例如 <code>- [ ] 校对图例</code>。更改状态会在来源笔记中保留新版本。</p>
    <Result res={tasks} allowEmpty>
      {!visible.length&&<div className="empty"><ClipboardList/>没有待办事项</div>}
      {visible.map(t=><div className="know-row" key={t.id+"-"+t.line} data-row>
        <div><h3>{t.text}</h3><button className="text" data-focus-key={"task-"+t.id+"-"+t.line} onClick={()=>desk().go("knowledge",t.id,"list")}>{t.title}<ChevronRight size={15}/></button></div>
        <div className="actions">
          {t.state==="open"?<><button className="key" disabled={busy} data-write onClick={()=>update(t,"done")}><Check size={15}/>完成</button>
            <button className="text" disabled={busy} data-write onClick={()=>update(t,"ignored")}>忽略</button></>:
            <><small>{t.state==="done"?"已完成":"已忽略"}</small><button className="text" disabled={busy} data-write onClick={()=>update(t,"open")}>重新打开</button></>}
        </div></div>)}
    </Result><More res={tasks}/>
  </section>
}

function AI(){
  const system=useRead("system"),usage=useRead("usage");
  const models=system.data?.models.filter(m=>m.configured&&m.enabled)||[];
  const cost=usage.data;
  return <div className="knowledge-tools"><section className="paper">
    <Result res={system}><h2>{models.length?"可用的外部 AI":"还没有授权任何外部 AI"}</h2>
      <p>外部整理仅在你选择后使用，每份材料发送前会弹出原生确认窗口。</p>
      {models.map(m=><div className="know-row" key={m.provider}><h3>{m.provider==="openai"?"OpenAI":"Gemini"}</h3><code>{m.current_model}</code></div>)}
      {models.length>0&&<p>本机没有记录授权时间。</p>}
      {models.length===0&&<small>需要外部整理时，在「设置 → 本机状态 → API 配置」中添加凭据。</small>}
      <div className="actions"><button className="text" onClick={()=>system.refetch()}>重新检测</button></div>
    </Result>
  </section><section className="paper"><h3>本次运行的预算</h3>
    <Result res={usage}>{cost&&<>
      {["daily","monthly"].map((k,i)=><div className="know-row" key={k}><span>{i?"本月":"今天"}</span><code>$ {cost[k+"_spend_usd"].toFixed(4)} / $ {cost[k+"_limit_usd"].toFixed(2)}</code></div>)}
      <p>单次最多 {cost.per_task_max_tokens} 个词元。{cost.budget_paused?"已暂停。":""}</p>
      <button className="text" onClick={()=>desk().go("ops",undefined,"usage")}>查看预算规则 <ChevronRight size={16}/></button>
    </>}</Result>
  </section></div>
}

function Candidate({query}){
  const busy=useDesk(s=>s.busy);
  return <section className="paper"><h2>候选核对</h2><p>这里仅列出标为候选的知识。先翻开笔记核对来源，再决定是否确认。</p>
    <Result res={query} hint="目前没有待核对的候选知识。">{query.items.map(n=><div className="know-row" key={n.id} data-row>
      <button className="text" onClick={()=>desk().go("knowledge",n.id,"list")}>{n.label}<ChevronRight size={15}/></button>
      <div className="actions">{["verified","rejected"].map((decision,i)=>
        <button key={decision} className={i?"text":"key"} data-write disabled={busy} onClick={()=>
          change("check_candidate",{decision},{knowledge_id:n.id},n.rev,i?"已忽略候选知识":"已确认候选知识")}>{i?"忽略":"确认"}</button>)}</div>
    </div>)}</Result><More res={query}/>
  </section>
}

function useSide({row}){
  const note=row.kind==="knowledge";
  return useRead(note?"article":"memory",{[note?"knowledge_id":"memory_id"]:row.id});
}
function Compare({c,after}){
  const a=useSide({row:c.a}),b=useSide({row:c.b});
  const [merge,edit]=useState(false);
  const busy=useDesk(s=>s.busy);
  const text=(q)=>q.data?.content||"";
  const stale=a.data?.rev!==c.a_rev||b.data?.rev!==c.b_rev;
  const canReplace=c.a.kind==="knowledge"&&c.b.kind==="knowledge"&&![a,b].some(x=>!text(x)||text(x)==="内容已隐藏");
  async function decide(choice,extra:Row={},key?:string){
    const label={keep:"保留当前版本",source:"采用来源版本",merge:"手工合并",explain:"不构成分歧"}[choice];
    const body={a_rev:c.a_rev,b_rev:c.b_rev,choice,status:choice==="explain"?"dismissed":"resolved",
      resolution_note:label,...extra};
    const res=await change("resolve",body,{conflict_id:c.id},c.rev,"已"+label,key);
    if(res&&!merge)after();
    return res;
  }
  return <div className="clash-compare">
    <p>{c.evidence||"没有附加依据，请核对两侧原文。"}</p>
    <Result res={a}><Result res={b}>
      <div className="compare-notes">{[c.a,c.b].map((h,i)=><article key={i}>
        <small>{i?"来源":"当前"}　·　第 {i?c.b_rev:c.a_rev} 版</small>
        <button className="text" onClick={()=>jump(h)}>{h.label}<ChevronRight size={16}/></button>
        <p>{text(i?b:a)}</p></article>)}</div>
      {stale?<p className="warn">有一侧已经更新，请刷新后核对。</p>:
      <>{canReplace?<details><summary>查看行级差异</summary><NoteDiff left={text(a)} right={text(b)}/></details>:
        <p>这条分歧涉及记忆或受保护的内容。请打开原档案逐条核对，不能直接替换。</p>}
        {merge?<Form fields={[["merged_content","手动合并后的正文","area",true]]} initial={{merged_content:text(a)}}
           cancel={()=>edit(false)} submit="保存合并" onSave={(body,key)=>decide("merge",body,key)} afterSave={after}/>:
          <div className="actions"><button className="key" data-write disabled={busy} onClick={()=>decide("keep")}>保留当前</button>
            {canReplace&&<><button className="key blue" data-write disabled={busy} onClick={()=>decide("source")}>采用来源</button>
              <button className="key" data-write onClick={()=>edit(true)}>合并</button></>}
            <button className="text" data-write disabled={busy} onClick={()=>decide("explain")}>不构成分歧</button></div>}
      </>}
    </Result></Result>
  </div>
}

export function Clashes({query}){
  const wanted=useDesk(s=>s.place.filters?.[0]);
  const [expanded,toggle]=useState(wanted||"");
  const prev=useDesk(s=>s.trail.at(-1));
  function after(){
    toggle("");
    if(wanted&&prev?.space==="knowledge"&&prev.id)desk().back();
  }
  return <section className="paper clashes">
    <h2>待处理的分歧 · {query.total??"…"}</h2>
    <Result res={query} hint="目前没有待处理的知识分歧。">{query.items.map(c=>
      <article key={c.id}><button className="line" data-collapsible data-focus-key={"clash-"+c.id} aria-expanded={expanded===c.id}
        onClick={()=>protect(()=>toggle(expanded===c.id?"":c.id))}>
        <b>{c.summary}</b><small>{c.severity==="high"?"优先核对":"待核对"}</small><ChevronRight size={16}/></button>
        {expanded===c.id&&<Compare c={c} after={after}/>}
      </article>)}</Result><More res={query}/>
  </section>
}
export function KnowledgeTools({mode,inbox,candidates,pick}){
  if(mode==="ai")return <AI/>;
  if(mode==="tasks")return <Tasks/>;
  if(mode==="candidates")return <Candidate query={candidates}/>;
  return <Wiki inbox={inbox} showInbox={mode==="inbox"} pick={pick}/>;
}
