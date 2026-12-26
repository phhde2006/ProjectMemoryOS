import { useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronRight, FilePenLine, Link2, NotebookPen, X } from "lucide-react";
import { change, desk, jump, protect, remember, time, useDelay, useDesk, usePages, useRead, type Row } from "./bridge";
import { Add, Detail, Filter, Form, Head, More, Result, Tabs, kindNames, relations, type Field } from "./ui";
import { History } from "./history";
import { Network } from "./knowledge-network";
import { Clashes, KnowledgeTools } from "./knowledge-tools";
import "./atlas.css";

const writing:Field[]=[
  ["title","标题","text",true],["content","正文","area",true],
  ["source_citations","引用来源，用逗号分开","tags",true],
];
const noteType={concept:"概念",draft:"手稿",method:"方法",fact:"事实",case:"案例",project:"项目",principle:"原理",tool:"工具",note:"笔记",summary:"摘要"};
function Material({id}){
  const read=useRead("material",{source_id:id});
  const data=read.data;
  return <main className="material-page">
    <Head title="原始材料" kicker="05 / 知识与手稿"/>
    <Result res={read}>{data&&<section className="paper">
      <small>{data.locator||"来源摘录"}</small><h2>{data.label}</h2>
      <p>{data.state==="redacted"?"材料含受保护的内容，已隐藏。":data.quote||"暂时没有可展示的引文。"}</p>
      <button className="text" onClick={()=>desk().back()}>返回原位置</button>
    </section>}</Result>
  </main>
}

function References({note}){
  const linked=new Set(note.references.map(h=>"pmos:"+h.kind+"/"+h.id+(h.version_id?"/version/"+h.version_id:"")));
  const plain=note.source_citations.filter(c=>!linked.has(c));
  return <section className="note-sources">
    <h4>引用来源</h4>
    {note.references.map(h=><button key={h.kind+h.id+(h.version_id||"")} className="line note-reference"
      data-focus-key={"ref-"+h.kind+"-"+h.id+(h.version_id||"")} onClick={e=>{
        e.currentTarget.focus({preventScroll:true});
        if(h.kind==="asset"&&h.version_id)desk().go("asset",h.id,undefined,[h.version_id]);
        else jump(h);
      }}>
      <small>{kindNames[h.kind]}</small><b>{h.label}</b>{h.version_id&&<code>{h.hint}</code>}<ChevronRight size={16}/></button>)}
    {note.sources.map((s,i)=>s.source_id?<button key={s.source_id} data-focus-key={"material-"+s.source_id} className="line" onClick={e=>{
      e.currentTarget.focus({preventScroll:true});desk().go("source",s.source_id);
    }}><small>材料</small><b>{s.label}</b><ChevronRight size={16}/></button>:<p key={i}>{s.label}</p>)}
    {plain.map((c,i)=><p key={i}>{c.startsWith("pmos:")?"该引用目前不可用":c}</p>)}
    {!plain.length&&!note.sources.length&&!note.references.length&&<p>这份笔记还没有引用来源。</p>}
  </section>;
}

function LinkForm({note,close}){
  const [q,set]=useState("");
  const list=usePages("articles",{query:useDelay(q)||undefined});
  const others=list.items.filter(m=>m.id!==note.id);
  return <Detail close={close} label="关联笔记" className="link-note">
    <h2>关联笔记</h2><p>{note.title}</p>
    <Filter value={q} set={set} placeholder="筛选目标笔记"/>
    <Result res={list} hint="没有符合条件的笔记">
      {others.length>0?<Form fields={[
        ["target_knowledge_id","目标笔记",Object.fromEntries(others.map(m=>[m.id,m.label])),true],
        ["relation_type","关系",relations,true],["evidence","具体依据，至少四个字","area",true]]}
        onSave={(b,key)=>change("link",{...b,source_knowledge_id:note.id},{},undefined,"已关联两篇笔记",key)}
        afterSave={close} cancel={close} submit="建立关联"/>:<p>请先写好另一篇笔记。</p>}
      <More res={list}/>
    </Result>
  </Detail>
}

function Note({id,editOnEntry}){
  const path={knowledge_id:id};
  const read=useRead("article",path);
  const note=read.data;
  const [link,setLink]=useState(false);
  // 编辑时冻结原始版本号，后来的刷新不能偷偷替换草稿的保存条件。
  const [editing,edit]=useState<Row|null>(null);
  const entered=useRef(false);
  useEffect(()=>{
    if(note&&editOnEntry&&!entered.current){entered.current=true;edit(note)}
  },[note,editOnEntry]);
  return <article className="paper note-reader" data-scroll aria-label="阅读笔记">
    <Result res={read}>{note&&<>
      <header className="row">
        <small>{noteType[note.knowledge_type]||note.knowledge_type}　·　第 {note.rev} 版</small>
        <div className="actions">
          {!editing&&<History item={note} kind="article"/>}
          <button className="icon" title="合上笔记" aria-label="合上笔记" onClick={()=>desk().back()}><X size={17}/></button>
        </div>
      </header>
      {editing?<div className="note-editor">
        <h2>编辑笔记</h2>
        {editing.rev!==note.rev&&<p className="warn">原笔记已经更新，当前草稿仍保留。请核对新版后再编辑。</p>}
        <Form fields={[...writing,["reason","修改说明","text",true]]} edit initial={editing}
          onSave={(body,key)=>change("edit_article",body,path,editing.rev,"已保存笔记 · "+new Date().toTimeString().slice(0,5),key)}
          afterSave={()=>edit(null)} cancel={()=>edit(null)}/>
      </div>:<>
        <h2>{note.title}</h2>
        <div className="actions note-actions">
          <button className="key" data-write onClick={()=>edit(note)}><FilePenLine size={15}/>编辑</button>
          <button className="text" data-write onClick={()=>setLink(true)}><Link2 size={15}/>关联笔记</button>
          {note.knowledge_type==="draft"&&<button className="text" data-write onClick={()=>
            change("edit_article",{knowledge_type:"concept",reason:"手稿定稿"},path,note.rev,"已移入笔记目录")}>完成手稿</button>}
          {note.conflict_ids.length>0&&<button className="text warn" data-focus-key="note-clash" onClick={()=>
            desk().go("knowledge",undefined,"clash",[note.conflict_ids[0]])}>有 {note.conflict_ids.length} 处分歧</button>}
        </div>
        <div className="note-text">{note.content}</div>
        {note.facts.length>0&&<><h4>原始事实</h4><p>{note.facts.join("\n")}</p></>}
        {note.inferred_notes.length>0&&<><h4>AI 推断 · 待核对</h4><p>{note.inferred_notes.join("\n")}</p></>}
        <References note={note}/>
        {note.relations.length>0&&<h4>关联依据</h4>}
        {note.relations.map(r=><blockquote key={r.id}><small>{relations[r.relation_type]}</small><p>{r.evidence}</p></blockquote>)}
        {link&&<LinkForm note={note} close={()=>setLink(false)}/>}
      </>}
    </>}</Result>
  </article>
}

function Catalog({id}){
  const place=useDesk(s=>s.place);
  const query=place.state?.query||"";
  const res=usePages("articles",{query:useDelay(query)||undefined});
  function choose(next){
    protect(()=>{
      const old=document.querySelector<HTMLElement>(".note-catalog")?.scrollTop||0;
      desk().go("knowledge",next,"list");
      remember({state:{query},scrolls:[old,0]});
    });
  }
  return <div className={"notes-index"+(id?" reading":"")}>
    <section className="note-catalog" data-scroll>
      <div className="row find-notes"><Filter value={query} set={query=>remember({state:{...place.state,query}})} placeholder="查找笔记"/>
        <small>共 {res.total??"…"} 篇</small></div>
      <Result res={res} hint={query?"没有符合条件的笔记":"还没有笔记。用「写笔记」记下第一条有出处的观察。"}>
        <div className="note-columns" aria-hidden><span>序号</span><span>标题</span><span>类型</span><span>最近更新</span><span>引用</span><i/></div>
        {res.items.map((n,i)=><button className="note-columns note-line" key={n.id} data-row aria-pressed={n.id===id}
          title={n.label} data-focus-key={"note-"+n.id} onClick={()=>n.id!==id&&choose(n.id)}>
          <span className="num">{String(i+1).padStart(2,"0")}</span><b>{n.label}</b><span>{noteType[n.hint]||n.hint}</span>
          <time>{time(n.updated_at)}</time><span className="num">{n.citation_count}</span><ChevronRight size={16}/>
        </button>)}
        <More res={res}/>
      </Result>
    </section>
    {id&&<Note key={id} id={id} editOnEntry={place.state?.edit}/>}
  </div>
}

function Drafts({create}){
  const drafts=usePages("articles",{knowledge_type:"draft"});
  return <section className="paper">
    <div className="row"><h2>手稿桌</h2><button data-write className="key" onClick={create}><NotebookPen size={16}/>新手稿</button></div>
    <Result res={drafts} hint="还没有保存的手稿。">
      <div className="draft-grid">{drafts.items.map(n=><article key={n.id}>
        <small>{time(n.updated_at)}</small><h3>{n.label}</h3><p>{n.lead}</p>
        <button className="text" data-write data-focus-key={"draft-"+n.id} onClick={()=>{
          desk().go("knowledge",n.id,"list");remember({state:{edit:true}});
        }}>继续写 <ChevronRight size={16}/></button>
      </article>)}</div><More res={drafts}/>
    </Result>
  </section>
}

function WriteDialog({draft,close}){
  return <Detail label={draft?"新手稿":"写笔记"} className="note-editor" close={close}>
    <h2>{draft?"新手稿":"写笔记"}</h2>
    <Form fields={writing} cancel={close} submit={draft?"保存手稿":"保存笔记"}
      onSave={(b,key)=>change("write_article",draft?{...b,knowledge_type:"draft"}:b,{},undefined,draft?"已保存手稿":"已保存笔记",key)}
      afterSave={r=>{
        close();
        if(!draft)desk().go("knowledge",r.id,"list");
      }}/>
  </Detail>
}

function AtlasPages(){
  const {id,tab}=useDesk(s=>s.place);
  const mode=id?"list":tab==="write"?"list":tab||"graph";
  const [add,set]=useState(tab==="write"?"note":"");
  const [menu,expand]=useState(false);
  const popover=useRef<HTMLDivElement>(null);
  const conflicts=usePages("conflicts");
  const inbox=usePages("inbox",{}, {}, menu||mode==="inbox");
  const candidates=usePages("articles",{validation_status:"candidate"},{},menu||mode==="candidates");
  const ignored=useDesk(s=>s.ignoredInbox);
  const main={graph:"星轨",list:"笔记目录",drafts:"手稿桌",clash:"分歧"+(conflicts.total?" "+conflicts.total:"")};
  const names={inbox:"收件箱",organize:"本机整理",tasks:"任务追踪",candidates:"候选核对",ai:"外部 AI"};
  const counts={inbox:inbox.total!=null?Math.max(0,inbox.total-inbox.items.filter(n=>ignored.includes(n.id)).length):null,candidates:candidates.total};
  useEffect(()=>{
    if(!menu)return;
    const hide=e=>{if(!popover.current?.contains(e.target))expand(false)};
    document.addEventListener("pointerdown",hide);
    return ()=>document.removeEventListener("pointerdown",hide);
  },[menu]);
  function pick(tab:string){
    protect(()=>{expand(false);remember({tab,id:undefined,filters:undefined,state:{},at:0,focus:undefined,index:undefined,scrolls:[]})});
  }
  function close(){
    set("");
    if(tab==="write")desk().back();
  }
  return <main className="atlas">
    <Head title="知识" kicker="05 / 知识与手稿">
      <Add onClick={()=>protect(()=>set("note"))}>写笔记</Add>
    </Head>
    <div className="atlas-nav">
      <Tabs items={main} value={mode} set={pick}/>
      <div ref={popover} className="atlas-more" onBlur={e=>{if(!e.currentTarget.contains(e.relatedTarget))expand(false)}}>
        <button className="text more-trigger" data-collapsible aria-expanded={menu} onClick={()=>expand(!menu)}
          onKeyDown={e=>{if(e.key==="ArrowDown"){e.preventDefault();expand(true);requestAnimationFrame(()=>popover.current?.querySelector<HTMLButtonElement>(".more-choices button")?.focus())}}}>
          {names[mode]||"更多"}<ChevronDown size={15}/></button>
        {menu&&<div className="paper more-choices">{Object.entries(names).map(([k,v])=>
          <button key={k} className="line" aria-pressed={k===mode} onClick={()=>pick(k)}>
            {v}{counts[k]!=null&&<span className="num">{counts[k]}</span>}
          </button>)}</div>}
      </div>
    </div>
    {mode==="graph"?<Network toList={()=>pick("list")}/>:mode==="list"?<Catalog id={id}/>:
      mode==="drafts"?<Drafts create={()=>set("draft")}/>:mode==="clash"?<Clashes query={conflicts}/>:
      <KnowledgeTools mode={mode} inbox={inbox} candidates={candidates} pick={pick}/>}
    {add&&<WriteDialog draft={add==="draft"} close={close}/>}
  </main>
}

export function Atlas(){
  const {id,space}=useDesk(s=>s.place);
  if(space==="source")return <Material id={id}/>;
  return <AtlasPages/>;
}
