import { useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronRight, FilePenLine, FileText, Link2, NotebookPen, Search, X } from "lucide-react";
import { change, desk, focusSelector, jump, protect, remember, time, useDelay, useDesk, usePages, useRead, type Row } from "./bridge";
import { Add, Detail, Filter, Form, Head, More, Result, Tabs, kindNames, relations, statuses, type Field } from "./ui";
import { History } from "./history";
import { Network } from "./knowledge-network";
import { Clashes, KnowledgeTools } from "./knowledge-tools";
import "./atlas.css";

const writing:Field[]=[
  ["title","标题","text",true],["content","正文","area",true],
  ["source_citations","引用来源，用逗号分开","tags",true],
];
const categories={concept:"概念",method:"方法",fact:"事实",experience:"经验",architecture:"架构",troubleshooting:"排错",summary:"摘要",case:"案例",project:"项目",principle:"原理",tool:"工具",note:"笔记"};
const noteType={...categories,draft:"手稿"};
const reviewStates=["candidate","unverified","partially_verified","verified","deprecated","rejected"];

function ProjectPages({projects}){
  if(projects.isError)return <button type="button" className="text" onClick={()=>projects.refetch()}>重新加载项目</button>;
  return projects.hasNextPage?<button type="button" className="text" disabled={projects.isFetchingNextPage}
    onClick={()=>projects.fetchNextPage()}>加载更多项目（{projects.items.length} / {projects.total}）</button>:null;
}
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
        <small>{noteType[note.knowledge_type]||note.knowledge_type}　·　{statuses[note.validation_status]||note.validation_status}　·　第 {note.rev} 版</small>
        <div className="actions">
          {!editing&&<History item={note} kind="article"/>}
          <button className="icon" data-focus-key="note-close" title="合上笔记" aria-label="合上笔记" onClick={()=>desk().back()}><X size={17}/></button>
        </div>
      </header>
      {editing?<div className="note-editor">
        <h2>编辑笔记</h2>
        {editing.rev!==note.rev&&<p className="warn">原笔记已经更新，当前草稿仍保留。请核对新版后再编辑。</p>}
        <Form fields={[...writing,...(editing.knowledge_type==="draft"?[]:[
          ["knowledge_type","笔记类型",{...categories,[editing.knowledge_type]:noteType[editing.knowledge_type]||editing.knowledge_type}] as Field
        ]),["reason","修改说明","text",true]]} edit initial={editing}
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

function Catalog({id,create,organize}){
  const place=useDesk(s=>s.place);
  const {query="",type="",project="",status=""}=place.state||{};
  const delayed=useDelay(query);
  const projects=usePages("projects",{limit:100});
  const res=usePages("articles",{
    query:delayed||undefined,knowledge_type:type||undefined,source_project_id:project||undefined,validation_status:status||undefined,
  });
  const filtered=!!(query.trim()||type||project||status);
  const catalog=useRef<HTMLElement>(null);
  function filter(patch:Row){
    remember({state:{...place.state,...patch}});
    if(catalog.current)catalog.current.scrollTop=0;
  }
  const clear=()=>{
    filter({query:"",type:"",project:"",status:""});
    catalog.current?.querySelector("input")?.focus();
  };
  function choose(next){
    protect(()=>{
      const old=catalog.current?.scrollTop||0;
      desk().go("knowledge",next,"list");
      remember({state:{query,type,project,status},scrolls:[old,0],focus:"note-close"});
    });
  }
  return <div className={"notes-index"+(id?" reading":"")}>
    <section className="note-catalog" data-scroll ref={catalog} aria-label="笔记目录">
      <div className="find-notes">
        <Filter value={query} set={query=>filter({query})} placeholder="搜索标题、正文或核心概念"/>
        <select aria-label="来源项目" value={project} onChange={e=>filter({project:e.target.value})}>
          <option value="">全部项目</option>
          {project&&!projects.items.some(p=>p.id===project)&&<option value={project}>已选项目</option>}
          {projects.items.map(p=><option key={p.id} value={p.id}>{p.label}</option>)}
        </select>
        <select aria-label="笔记类型" value={type} onChange={e=>filter({type:e.target.value})}>
          <option value="">全部类型</option>
          {Object.entries(noteType).map(([k,label])=><option key={k} value={k}>{label}</option>)}
        </select>
        <select aria-label="验证状态" value={status} onChange={e=>filter({status:e.target.value})}>
          <option value="">全部状态</option>
          {reviewStates.map(k=><option key={k} value={k}>{statuses[k]}</option>)}
        </select>
        <div className="catalog-summary">
          <ProjectPages projects={projects}/>
          {filtered&&<button className="text" onClick={clear}>清除筛选</button>}
          <small role="status">{delayed!==query.trim()||res.isPending?"搜索中…":res.total!=null?"共 "+res.total+" 篇":""}</small>
        </div>
      </div>
      <Result res={res} allowEmpty>
        {!res.items.length?(delayed===query.trim()&&<div className="empty catalog-empty">
          {filtered?<><Search/><strong>没有符合条件的笔记</strong><span>换个关键词，或减少筛选条件。</span>
            <button className="key" onClick={clear}>查看全部笔记</button></>:
            <><NotebookPen/><h2>写下第一篇笔记</h2><span>记录想法和出处，也可以粘贴原文，在本机整理成笔记。</span>
              <div className="actions"><button className="key" data-write onClick={create}><FilePenLine size={16}/>新建笔记</button>
                <button className="text" onClick={organize}>粘贴原文 <ChevronRight size={15}/></button></div></>}
        </div>):<>
        <div className="note-columns" aria-hidden><span>笔记标题</span><span>来源项目</span><span>类型</span><span>验证状态</span><span>引用</span><span>最近更新</span><i/></div>
        {res.items.map(n=><button className="note-columns note-line" key={n.id} data-row aria-pressed={n.id===id}
          title={n.label} data-focus-key={"note-"+n.id} onClick={()=>n.id!==id&&choose(n.id)}>
          <b>{n.hint==="draft"?<FilePenLine size={17}/>:<FileText size={17}/>}<span>{n.label}</span></b>
          <span title={n.source_project_name||undefined}>{n.source_project_name||(n.source_project_id?"项目不可用":"—")}</span>
          <span>{noteType[n.hint]||n.hint}</span>
          <span className="note-status" data-status={n.validation_status}>{statuses[n.validation_status]||n.validation_status}</span>
          <span className="num">{n.citation_count}<span className="sr-only"> 条引用</span></span>
          <time dateTime={n.updated_at}>{time(n.updated_at)}</time><ChevronRight size={16}/>
        </button>)}
        <More res={res}/></>}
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
  const projects=usePages("projects",{limit:100});
  const fields:Field[]=[...writing];
  if(!draft)fields.push(["knowledge_type","笔记类型",categories]);
  fields.push(["source_project_id","来源项目",{"":"不关联项目",...Object.fromEntries(projects.items.map(p=>[p.id,p.label]))}]);
  return <Detail label={draft?"新手稿":"写笔记"} className="note-editor" close={close}>
    <h2>{draft?"新手稿":"写笔记"}</h2>
    <ProjectPages projects={projects}/>
    <Form fields={fields} cancel={close} submit={draft?"保存手稿":"保存笔记"}
      onSave={(b,key)=>change("write_article",draft?{...b,knowledge_type:"draft"}:b,{},undefined,draft?"已保存手稿":"已保存笔记",key)}
      afterSave={r=>{
        close();
        if(!draft)desk().go("knowledge",r.id,"list");
      }}/>
  </Detail>
}

function AtlasPages(){
  const {id,tab}=useDesk(s=>s.place);
  const mode=id||tab==="write"?"list":tab||"list";
  const [add,set]=useState(tab==="write"?"note":"");
  const [menu,expand]=useState(false);
  const popover=useRef<HTMLDivElement>(null);
  const conflicts=usePages("conflicts");
  const inbox=usePages("inbox",{}, {}, menu||mode==="inbox");
  const candidates=usePages("articles",{validation_status:"candidate"},{},menu||mode==="candidates");
  const ignored=useDesk(s=>s.ignoredInbox);
  const main={list:"笔记目录",drafts:"手稿桌",graph:"星轨",clash:"分歧"+(conflicts.total?" "+conflicts.total:"")};
  const names={inbox:"收件箱",organize:"本机整理",tasks:"任务追踪",candidates:"候选核对",ai:"外部 AI"};
  const counts={inbox:inbox.total!=null?Math.max(0,inbox.total-inbox.items.filter(n=>ignored.includes(n.id)).length):null,candidates:candidates.total};
  useEffect(()=>{
    if(!menu)return;
    const hide=e=>{if(!popover.current?.contains(e.target))expand(false)};
    document.addEventListener("pointerdown",hide);
    return ()=>document.removeEventListener("pointerdown",hide);
  },[menu]);
  function pick(tab:string){
    protect(()=>{
      expand(false);
      // 切换标签会重新挂载页面，保留键盘焦点以便继续用方向键切换。
      const target=document.querySelectorAll(".atlas-nav .tabs button")[Object.keys(main).indexOf(tab)]||popover.current?.querySelector(".more-trigger");
      const viewport=document.querySelector(".viewport");
      const index=target&&viewport?Array.from(viewport.querySelectorAll(focusSelector)).indexOf(target):-1;
      remember({tab,id:undefined,filters:undefined,state:{},at:0,focus:undefined,index:index>=0?index:undefined,scrolls:[]});
    });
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
    {mode==="graph"?<Network toList={()=>pick("list")}/>:mode==="list"?<Catalog id={id}
      create={()=>protect(()=>set("note"))} organize={()=>pick("organize")}/>:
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
