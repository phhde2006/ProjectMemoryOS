import { useLayoutEffect, useRef, useState } from "react";
import { AlertCircle, LoaderCircle, ArrowRight } from "lucide-react";
import { call, cancelLeave, db, desk, finishDraft, markDraft, protect, requestNumber, say, time, useDesk, useRead, type Row } from "./bridge";
import { Detail, Result } from "./ui";

const fields = { progress_summary:"进展", plan_summary:"下一步" };
export type Key = keyof typeof fields;
const keys = Object.keys(fields) as Key[];
function clock(){return new Date().toTimeString().slice(0,5)}

export function ProgressDrawer(){
  const id=useDesk(s=>s.editingId);
  const res=useRead("project",{project_id:id},{},!!id);
  return <Detail className="progress-drawer" label="续写进展">
    <small>项目 · 续写进展</small>
    <Result res={res}>{res.data&&<>
      <h2>{res.data.name}</h2>
      <section className="prior"><small>上次进展</small><p>{res.data.progress_summary||"还没有记录进展"}</p></section>
      <ProgressEditor key={id} project={res.data} close={desk().back}/>
    </>}</Result>
  </Detail>
}

export function ProgressEditor({project,only,close}:{project:Row;only?:Key;close:()=>void}){
  const [initial]=useState(project);
  const [values,set]=useState<Record<Key,string>>({progress_summary:initial.progress_summary||"",plan_summary:initial.plan_summary||""});
  const [stage,show]=useState<"idle"|"saving"|"checking"|"unknown">("idle");
  const [error,fail]=useState("");
  const [conflict,compare]=useState<Row>();
  const [later,defer]=useState(false);
  const ref=useRef<HTMLFormElement>(null);
  const sending=useRef(false);
  const request=useRef<{body:string; id:string}|null>(null);
  const busy=useDesk(s=>s.busy), offline=useDesk(s=>s.offline);
  const fieldsShown=only?[only]:keys;
  const changed=fieldsShown.filter(k=>!initial.protected_fields?.includes(k)&&values[k].trim()!==(initial[k]||""));
  const what=changed.map(k=>fields[k]).join("与");
  const dirty=fieldsShown.some(k=>values[k] !== (initial[k]||""));
  const path={project_id:initial.id};
  const validating=stage==="checking"||stage==="saving";
  useLayoutEffect(()=>{
    const form=ref.current!;
    const target=form.querySelector("textarea:enabled") as HTMLTextAreaElement;
    if(target){target.focus();target.setSelectionRange(target.value.length,target.value.length)}
    return ()=>markDraft(form);
  },[]);
  useLayoutEffect(()=>{
    const form=ref.current!;
    markDraft(form,dirty?()=>{
      set({progress_summary:initial.progress_summary,plan_summary:initial.plan_summary});
      compare(undefined);fail("");defer(false);
    }:undefined);
  },[dirty]);
  function clear(){
    if(ref.current)markDraft(ref.current);
  }
  function success(result?:Row,checked=false,mine=false){
    if(desk().locked||!ref.current)return;
    clear();
    if(result)db.setQueryData(["project",path,{}],result);
    void db.invalidateQueries({predicate:q=>["project","orrery","directory","projects","find","suite"].includes(String(q.queryKey[0]))});
    const message=mine?"已用你的改动更新"+what:"已保存"+what;
    say(message+" · "+clock()+(checked?"（已核对）":""));
    if(!finishDraft(ref.current))close();
  }
  async function inspect(id:string,mine=false){
    show("checking");
    const receipt=await call("receipt",{path:{request_id:id}},undefined,6500);
    if(!ref.current||desk().locked)return;
    if(receipt.state==="committed"&&receipt.target_id===initial.id){
      const current=await call("project",{path},undefined,5000).catch(()=>undefined);
      return success(current,true,mine);
    }
    const latest=await call("project",{path},undefined,6500);
    if(latest.rev!==initial.rev){
      compare(latest);show("idle");return;
    }
    show("unknown");
    fail("未查到写入回执，已保留草稿。可继续核对，或用同一请求号重试。");
  }
  async function submit(rebase?:Row,checkOnly=false){
    if(sending.current||desk().busy||desk().locked||!changed.length)return;
    if(offline){fail("保存失败，连接中断，内容还在");cancelLeave();return}
    const delta=Object.fromEntries(changed.map(k=>[k,values[k].trim()]));
    if(changed.some(k=>rebase?.protected_fields?.includes(k))){
      fail("本机已保护这个字段，请在原生窗口核对");cancelLeave();return;
    }
    if(rebase && changed.every(k=>rebase[k]===delta[k])){
      success(rebase,true);return;
    }
    const rev=rebase?.rev||initial.rev;
    const signature=JSON.stringify([rev,delta]);
    if(request.current?.body!==signature)request.current={body:signature,id:requestNumber()};
    const id=request.current.id;
    sending.current=true;show("saving");fail("");compare(undefined);defer(false);
    useDesk.setState({busy:true});
    try{
      if(checkOnly){await inspect(id);return}
      let result;
      try{
        result=await call("edit_project",{path,rev,body:delta},id,10000);
      }catch(e){
        if(!ref.current||desk().locked)return;
        const err=e as any;
        if(err.code==="timeout"||err.code==="already_committed"){
          await inspect(id,!!rebase);
          return;
        }
        if([409,412].includes(err.status)){
          const current=await call("project",{path},undefined,6500);
          compare(current);show("idle");return;
        }
        throw err;
      }
      success(result,false,!!rebase);
    }catch(e){
      if(!ref.current||desk().locked)return;
      const err=e as any;
      show("idle");
      fail(err.code==="timeout"?"回执核对未完成，内容还在，请重新核对。": "保存失败，"+(err.message||"连接中断")+"，内容还在");
    }finally{
      sending.current=false;
      if(!desk().locked){useDesk.setState({busy:false});cancelLeave()}
    }
  }
  const postpone=()=>{compare(undefined);defer(true)};
  return <form ref={ref} className={"form progress-form"+(only?" inline-progress":"")} aria-busy={validating}
    onSubmit={e=>{e.preventDefault();if(!conflict)void submit()}}
    onKeyDown={e=>{
      if(e.key!=="Escape"||e.nativeEvent.isComposing)return;
      e.preventDefault();
      if(conflict)postpone();else protect(close,ref.current)
    }}>
    {conflict&&<div className="edit-conflict" role="alert">
      <h3>这项内容刚被更新过</h3>
      <p>你的改动还在这里，没有被保存。</p>
      {changed.map(k=><div className="conflict-fields" key={k}>
        {changed.length>1&&<h4>{fields[k]}</h4>}
        <small>本机已保存</small><p>{conflict[k]||"（空）"}</p>
        <small>你刚才的改动</small><p>{values[k]||"（空）"}</p>
      </div>)}
      <small>谁改的</small><p>{conflict.timeline?.[0]?.actor==="user"?"另一窗口":conflict.timeline?.length?"其他操作":"来源未记录"} · {time(conflict.updated_at)}</p>
      <div className="actions">
        <button type="button" data-write className="key blue" onClick={()=>void submit(conflict)}>保留我的改动</button>
        <button type="button" className="key" onClick={()=>{
          clear(); db.setQueryData(["project",path,{}],conflict);void db.invalidateQueries();say("已采用已保存的版本");close();
        }}>采用已保存的版本</button>
        <button type="button" className="text" onClick={postpone}>先不处理</button>
      </div>
    </div>}
    {error&&<div className="save-error" role="alert"><AlertCircle size={17}/><span>{error}</span>
      {stage==="unknown"&&<button type="button" className="text" onClick={()=>void submit(undefined,true)}>再核对</button>}
      <button type="button" data-write className="text" onClick={()=>void submit()}>重试</button></div>}
    {fieldsShown.map(k=><label key={k}>{fields[k]} {later&&<small className="gold">• 草稿待处理</small>}
      <textarea name={k} rows={only?3:k==="progress_summary"?5:3} autoComplete="off"
        aria-label={fields[k]} maxLength={k==="progress_summary"?2000:500}
        value={values[k]} readOnly={validating} disabled={initial.protected_fields?.includes(k)}
        onChange={e=>{set({...values,[k]:e.target.value});if(!conflict){fail("");show("idle")}}}/>
      <small className="field-count">{initial.protected_fields?.includes(k)?"受保护，保留原文":values[k].length+" / "+(k==="progress_summary"?"2000":"500")}</small>
    </label>)}
    {stage==="checking"&&<div className="receipt-note">上次保存请求未及时返回，正在核对回执…</div>}
    {!only&&<small className={dirty?"ink-draft":""}>{changed.length?"将只保存　"+what:"没有改动"}</small>}
    <div className="actions">
      <button type="button" disabled={validating} className="key" onClick={()=>protect(close,ref.current)}>取消</button>
      <button type="submit" className="key blue" disabled={!changed.length||!!conflict||!!error||busy||validating||offline}>
        {validating&&<LoaderCircle className="spinner" size={15}/>}
        {stage==="saving"?"保存中…":stage==="checking"?"正在核对回执…":only?"保存"+fields[only]:"保存更改"}
      </button>
    </div>
  </form>
}
