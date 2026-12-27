import { useEffect, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight, Search, X } from "lucide-react";
import { call, desk, jump, native, protect, requestLock, setSimple, useDelay, useDesk, useRead } from "./bridge";
import { kindNames } from "./ui";
import { pages } from "./navigation";
import { terminalChoices } from "./terminal";

type Choice = { label:string; group:string; hint?:string; action:()=>void; write?:boolean };
function highlight(label:string, term:string):ReactNode {
  const idx=label.toLocaleLowerCase().indexOf(term.toLocaleLowerCase());
  if(!term || idx<0)return label;
  return <>{label.slice(0,idx)}<strong>{label.slice(idx,idx+term.length)}</strong>{label.slice(idx+term.length)}</>;
}
export function Dial({quick=false}:{quick?:boolean}){
  const {place,recent,simple,offline}=useDesk();
  const [s,set]=useState(""), [idx,pick]=useState(0);
  const [composing,compose]=useState(false);
  const [enter,queue]=useState<string|null>(null);
  const delayed=useDelay(composing?"":s);
  const term=s.trim(),text=enter??delayed;
  const res=useQuery({queryKey:["find",text],queryFn:()=>call("find",{body:{text,limit:20}}),enabled:!quick && !!text && !composing,gcTime:0});
  const home=useRead("orrery",{}, {},!quick);
  const pid=(place.space==="project"?place.id:place.space==="home"?place.selected:null)||home.data?.recent_work?.[0]?.id;
  const create:Choice[]=[
    {label:"新建项目",action:()=>desk().modal("project")},
    {label:"记一笔记忆",action:()=>desk().modal("memory")},
    {label:"写笔记",action:()=>desk().go("knowledge",undefined,"write")},
    {label:"上传素材",action:()=>protect(()=>native("import-asset"))},
    {label:"新建联系人",action:()=>desk().modal("person")},
  ].map(x=>({...x,group:"命令",write:true}));
  const commands:Choice[]=[...create,
    ...(pid?[{label:"续写进展",write:true,group:"命令",action:()=>desk().go("project",pid,"progress")}]:[]),
    {label:"锁定",group:"命令",action:requestLock},
    {label:"切换精简动效",group:"命令",action:()=>setSimple(!simple)},
    {label:"智能检索",group:"命令",action:()=>protect(()=>native("search"))},
    {label:"数据源与 GitHub",group:"命令",action:()=>protect(()=>native("github"))},
    {label:"Google 云端硬盘备份",group:"命令",action:()=>desk().go("sync")},
    {label:"管理备份方式",group:"命令",action:()=>desk().go("ops",undefined,"channels")},
  ];
  const menus=pages.map(p=>({label:p.title,group:"页面",hint:p.number,action:()=>desk().go(p.key)}));
  const waiting=!quick && (term!==text || (!!term && (res.isFetching||composing)));
  const choices:Choice[]=[];
  if(quick) choices.push(...create);
  else if(!term){
    choices.push(...recent.map(h=>({label:h.label,group:"最近打开",hint:kindNames[h.kind],action:()=>jump(h)})),...menus);
  } else if(!waiting){
    choices.push(...terminalChoices(term));
    const matches=(item:Choice)=>[item.label,item.hint].some(v=>v?.toLocaleLowerCase().includes(term.toLocaleLowerCase()));
    choices.push(...menus.filter(matches).slice(0,5),...commands.filter(matches).slice(0,5));
    for(const kind of ["project","memory","asset","person","knowledge","source"]){
      choices.push(...(res.data||[]).filter(h=>h.kind===kind).slice(0,5).map(h=>({
        label:h.label,group:kindNames[kind],hint:h.hint===h.label?"":h.hint,action:()=>jump(h),
      })));
    }
  }
  const close=()=>useDesk.setState(quick?{pop:""}:{search:false});
  function execute(i:number){
    const opt=choices[i];
    if(!opt || opt.write && offline)return;
    close();opt.action();
  }
  useEffect(()=>{
    if(enter===null || enter!==term || waiting || composing)return;
    queue(null);execute(idx);
  },[enter,term,waiting,res.dataUpdatedAt,res.isError,idx,composing]);
  return <div className={"veil centered commands"+(quick?" fast":"")} onMouseDown={e=>{if(e.target===e.currentTarget)close()}}>
    <section className="dial" role="dialog" aria-label={quick?"快速新建":"命令搜索"} aria-modal="true">
      <div className="search-box">
        {quick?<b>快速新建</b>:<><Search size={19}/>
          <input autoFocus role="combobox" aria-label="搜索，或输入命令" aria-controls="command-results" aria-expanded="true" aria-activedescendant={choices.length?"cmd"+idx:undefined}
            placeholder="搜索，或输入命令" value={s} maxLength={120} autoComplete="off"
            onChange={e=>{queue(null);set(e.target.value);pick(0)}}
            onCompositionStart={()=>{compose(true);queue(null)}} onCompositionEnd={e=>{compose(false);set(e.currentTarget.value)}}
            onKeyDown={e=>{
              if(composing||e.nativeEvent.isComposing||e.nativeEvent.keyCode===229)return;
              if(e.key==="Enter"){
                e.preventDefault();
                if(e.repeat||enter!==null)return;
                const q=e.currentTarget.value.trim();
                if(q!==text||waiting)queue(q);else execute(idx);
              }else if(["ArrowUp","ArrowDown"].includes(e.key)){
                e.preventDefault();
                const next=(idx+(e.key==="ArrowDown"?1:-1)+choices.length)%(choices.length||1);
                pick(next);document.getElementById("cmd"+next)?.scrollIntoView({block:"nearest"});
              }
            }}/></>}
        <button data-close aria-label="关闭" className="icon" onClick={close}><X size={18}/></button>
      </div>
      <div className="choices" role="listbox" id="command-results">
        {choices.map((r,i)=><div key={r.group+i}>
          {!quick && r.group!==choices[i-1]?.group && <small>{r.group}</small>}
          <button id={"cmd"+i} data-initial={quick && i===0 ? true:undefined} data-write={r.write||undefined}
            role="option" aria-selected={i===idx} className="line" aria-pressed={i===idx} disabled={offline&&r.write}
            onMouseMove={()=>pick(i)} onClick={()=>execute(i)}>
            {r.group==="页面" && <small className="num">{r.hint}</small>}
            <span>{highlight(r.label,term)}</span>
            {r.hint&&r.group!=="页面"&&<small>{r.hint}</small>}
            <ArrowUpRight size={15}/></button>
        </div>)}
        {!choices.length && !waiting && <div className="empty">
          {res.isError?<><span>无法读取搜索结果</span><button className="key" onClick={()=>res.refetch()}>重试</button></>:
            <><span>没有找到「{term}」</span><button className="key" onClick={()=>{close();protect(()=>native("search"))}}>搜索全部内容</button></>}
        </div>}
      </div>
      {!quick && <small className="cmd-help">↑↓ 选择　·　Enter 执行　·　Esc 关闭</small>}
    </section>
  </div>
}
