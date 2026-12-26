import { useEffect, useState, type KeyboardEvent } from "react";
import { ArrowRight, NotebookPen, CircleAlert, Focus } from "lucide-react";
import { desk, useDesk, useRead, jump, remember, time, type Row } from "./bridge";
import { Detail, Hits, Result } from "./ui";
import { useFirstFrame } from "./ready";
import { Orrery } from "./orrery";
import { projectStates } from "./orbit-layout";
import "./home.css";

const number=(n:number)=>String(n).padStart(2,"0");
export const projectType=(type?:string)=>!type||type==="general"?"常规项目":type;
export function driveStatus(drive?:Row){
  if(!drive)return {text:"…",tone:""};
  if(!drive.connected)return {text:"未连接",tone:"muted"};
  if(drive.active_job_id)return {text:"进行中",tone:"link"};
  if(drive.last_status==="failed")return {text:"失败",tone:"error"};
  if(drive.last_status==="completed" && drive.latest?.stage==="uploaded")return {text:"已备份",tone:"good"};
  return {text:drive.enabled?"待运行":"已连接",tone:"link"};
}
export function Counts({data,drive}:{data?:Row;drive?:Row}) {
  const sync=driveStatus(drive);
  return <div className="pending" aria-label="需要关注">
    <button data-focus-key="verify" onClick={()=>desk().go("memory",undefined,"verify")}>待核实<b className={data?.unverified?"gold":""}>{data?.unverified??"…"}</b></button>
    <button data-focus-key="review" onClick={()=>desk().go("memory",undefined,"review")}>修改审批<b>{data?.approvals??"…"}</b></button>
    <button data-focus-key="clash" onClick={()=>desk().go("knowledge",undefined,"clash")}>知识分歧<b className={data?.conflicts?"warn":""}>{data?.conflicts??"…"}</b></button>
    <button data-focus-key="sync" title={"Google 云端硬盘 · "+sync.text} onClick={()=>desk().go("sync")}>备份<b className={"sync-label "+sync.tone}>{sync.text}</b></button>
  </div>
}
export function Identity({data,close}:{data:Row;close?:()=>void}){
  return <section className="identity">
    <h3>身份与目标</h3>
    {["identity","goal"].map(k=><div key={k}>
      <small>{k==="identity"?"关于我":"当前目标"}</small>
      <p>{data[k]?.hint||data[k]?.label||(k==="identity"?"还没有核实过的身份信息":"还没有核实过的目标")}</p>
      <button className="text" onClick={()=>{
        close?.();if(data[k])jump(data[k]);else desk().modal(k==="identity"?"memory":"goal")
      }}>{k==="goal"?"编辑目标":data[k]?"查看记忆":"记一笔"}</button>
    </div>)}
  </section>
}
export function Home(){
  const place=useDesk(s=>s.place);
  const pop=useDesk(s=>s.pop);
  const res=useRead("orrery"),d=res.data;
  const drive=useRead("drive");
  const [ready,loaded]=useState<boolean|undefined>();
  const [touched,touch]=useState(false);
  const items:Row[]=d?.orbit_projects||[];
  const related:Row[]=(d?.marks||[]).filter(m=>m.kind!=="project");
  const rows=items;
  const caption=d?.orbit_from_history?"最近打开":"最近工作";
  const active=Math.max(0,items.findIndex(r=>r.id===place.selected));
  const current=items[active];
  useFirstFrame(res.isSuccess && ready!==undefined,res.isError&&!d);
  useEffect(()=>{
    if(d && place.selected && place.selected!==current?.id){
      remember({selected:current?.id});
    }
  },[d,place.selected,current?.id]);
  const select=(i:number,focus?:string)=>{
    const item=items[i];if(!item)return;
    touch(true);
    remember({selected:item.id});
    const list=document.querySelector<HTMLElement>(".recent-list");
    const el=list?.querySelectorAll<HTMLElement>(".recent-row")[i];
    if(el&&list){
      const r=el.getBoundingClientRect(),frame=list.getBoundingClientRect();
      if(r.top<frame.top)list.scrollTop+=r.top-frame.top;
      else if(r.bottom>frame.bottom)list.scrollTop+=r.bottom-frame.bottom;
    }
    if(focus)document.querySelectorAll<HTMLElement>(focus)[i]?.focus({preventScroll:true});
  };
  const open=(item?:Row)=>{if(item)jump(item)};
  const progress=()=>desk().go("project",current.id,"progress");
  const onKeys=(e:KeyboardEvent)=>{
    if(e.defaultPrevented || e.nativeEvent.isComposing || e.altKey || e.ctrlKey || !items.length)return;
    const target=e.target as HTMLElement;
    if(target.closest("input,select,textarea,[role=dialog]"))return;
    const star=target.closest(".star-node"),recent=target.closest(".recent-list");
    if(["ArrowRight","ArrowLeft"].includes(e.key) || star && ["ArrowUp","ArrowDown"].includes(e.key)){
      e.preventDefault();
      const count=items.length;
      select((active+count+(["ArrowRight","ArrowDown"].includes(e.key)?1:-1))%count,star?".star-node":undefined);
    }else if(recent && ["ArrowDown","ArrowUp"].includes(e.key)){
      e.preventDefault();
      const pos=rows.findIndex(r=>r.id===target.closest<HTMLElement>(".recent-row")?.dataset.id);
      select((pos+rows.length+(e.key==="ArrowDown"?1:-1))%rows.length,".recent-pick");
    }else if(e.key==="Enter"&&(target.matches(".continue")||star||recent)){
      e.preventDefault();
      const id=target.closest<HTMLElement>(".recent-row")?.dataset.id;
      open(id?items.find(r=>r.id===id):items[active]);
    }
  };
  return <main className="home" onKeyDown={onKeys}>
    <div className="home-grid">
      <section className="summary" aria-label="最近工作摘要">
        {res.isError&&!d?<div className="empty home-empty"><CircleAlert/><h2>无法读取最近工作</h2>
          <button className="key" onClick={()=>res.refetch()}>重试</button><button className="text" onClick={()=>desk().go("project")}>打开项目册</button></div>:!d?<Result res={res}/>:<>
          <div className="home-eyebrow"><i/>星仪 · {caption} <span className="num">{items.length?number(active+1)+" / "+number(items.length):"0 / 0"}</span></div>
          {!current?<div className="home-empty">
              <h1>暂无项目</h1>
              <p>从项目册开始，记录进展和下一步。</p>
              <button className="key blue" onClick={()=>desk().go("project")}>查看全部项目 <ArrowRight size={16}/></button>
              <button className="text" data-write onClick={()=>desk().modal("project")}>新建项目</button>
            </div>:<>
            <div className="work-actions">
              <button className="key blue continue" data-focus-key="continue" onClick={()=>open(current)}>{current.status==="active"?"继续项目":"查看项目"} <ArrowRight size={18}/></button>
              <button data-write data-focus-key="progress" className="key write-progress" onClick={progress}><NotebookPen size={16}/>续写进展</button>
            </div>
            <div className={"work-copy"+(touched?" swap":"")} key={current.id} aria-live="polite">
              <h1 title={current.label}>{current.label.split(/(?<= · )/).map((part,i)=>
                <span className="title-part" key={i}>{part}</span>)}</h1>
              <div className="work-meta">
                <button onClick={()=>desk().go("project",undefined,undefined,[current.status])}>{projectStates[current.status]}</button>
                <i>·</i><span>{projectType(current.project_type)}</span><i>·</i>
                <span>更新于 <time>{time(current.updated_at)}</time></span>
              </div>
              <div className="work-step"><small>上次进展</small>
                <p title={current.progress}>{current.progress||<>还没有记录进展 <button className="text" onClick={progress}>记下进展</button></>}</p>
              </div>
              <div className="work-step next"><small>下一步</small>
                <p title={current.next_action}>{current.next_action||<>还没有写下一步 <button className="text" onClick={progress}>写下一步</button></>}</p>
              </div>
            </div>
          </>}
          <Counts data={d} drive={drive.data}/>
          <div className="recent-heading"><h3>{caption}</h3>
            <button className="text" onClick={()=>desk().modal("identity")}><Focus size={14}/>身份与目标</button>
          </div>
          <div className="recent-list" data-scroll>
            {rows.map((r,i)=><div key={r.id} data-id={r.id} className={"recent-row"+(i===active?" selected":"")}>
              <button aria-pressed={i===active} className="recent-pick" data-focus-key={"recent-"+r.id} onClick={()=>select(i)} onDoubleClick={()=>open(items[i])}>
                <span className="num">{number(i+1)}</span><i/><span className="project-label" title={r.label}>{r.label}</span><small>{projectStates[r.status]}</small>
              </button>
              <button className="text recent-open" aria-label={(r.status==="active"?"继续项目 ":"查看项目 ")+r.label} onClick={()=>open(r)}>{r.status==="active"?"继续项目":"查看项目"} <ArrowRight size={14}/></button>
            </div>)}
            {!rows.length&&<p>新建的项目会出现在这里。</p>}
          </div>
          <button className="text all-projects" data-focus-key="all-projects" onClick={()=>desk().go("project")}>查看全部项目 · <span className="num">{d.project_total}</span> <ArrowRight size={15}/></button>
        </>}
      </section>
      <Orrery items={items} active={active} select={select} open={open} touched={touched} related={related.length}
        loaded={loaded} pending={res.isPending}/>
      {pop==="identity"&&<Detail label="身份与目标"><Identity data={d} close={desk().back}/></Detail>}
      {pop==="node-list"&&<Detail label="星仪目录"><h2>星仪目录</h2><Hits items={items}/>{!!related.length&&<><h3>记忆、素材与人脉</h3><Hits items={related}/></>}</Detail>}
    </div>
  </main>
}
