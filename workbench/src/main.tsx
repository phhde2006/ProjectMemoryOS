import "./ui.css";
import { useEffect, useLayoutEffect, Component } from "react";
import { createRoot } from "react-dom/client";
import { QueryClientProvider } from "@tanstack/react-query";
import { ArrowLeft, Plus, LockKeyhole, Search, PanelLeft, CircleCheck, OctagonAlert, X, LoaderCircle, Sparkles } from "lucide-react";
import { desk, useDesk, db, connect, native, open, goPage, setSimple, reconnect, bindWindowDrag,
  cancelLeave, dismissToast, pauseToast, resumeToast, useRead, rememberEntity } from "./bridge";
import { Home } from "./home";
import { Compose } from "./records";
import { People } from "./people";
import { Memories } from "./memory";
import { Projects, ProjectDialog } from "./projects";
import { ProgressDrawer } from "./progress";
import { Atlas } from "./atlas";
import { Lightbox } from "./lightbox";
import { Signals, Operations, Sync } from "./console";
import { LiveClock } from "./ui";
import { pages, pageOf } from "./navigation";
import { Dial } from "./commands";
import { TerminalMenu } from "./terminal";
import { RailResize } from "./rail-resize";
import { useFirstFrame } from "./ready";
import { useInteraction, useMotionPreference } from "./interaction";
import brand from "../../app/desktop/resources/pmos_256.png?no-inline";

const views = {home:Home, project:Projects, memory:Memories, asset:Lightbox, person:People, knowledge:Atlas,
  source:Atlas, signals:Signals, sync:Sync, ops:Operations};

class Guard extends Component<any,{error:boolean}> {
  state = { error:false };
  static getDerivedStateFromError(){return {error:true}}
  componentDidCatch(){if(desk().place.space==="home")native("first-frame-failed")}
  render(){return this.state.error ? <main className="empty">
    <h2>无法显示{pageOf(desk().place.space).title}</h2>
    <button className="key" onClick={()=>this.setState({error:false})}>重试</button>
    <button className="key" onClick={()=>goPage("home")}>回到星仪</button><button className="key" onClick={()=>goPage("ops")}>打开设置</button>
  </main> : this.props.children}
}
function Rail({mobile=false}:{mobile?:boolean}){
  const {place, simple, version}=useDesk();
  const current=pageOf(place.space);
  return <aside id={mobile?undefined:"workbench-rail"} className={"rail"+(mobile?" mobile-rail":"")} role={mobile?"dialog":undefined} aria-label="工作台目录" aria-modal={mobile||undefined}>
    <div className="brand">
      <img width={40} height={40} alt="" src={brand}/>
      <div><b>记忆工坊</b><span>PROJECT MEMORY OS</span></div>
      {mobile&&<button className="icon" data-close aria-label="关闭目录" onClick={desk().back}><X size={16}/></button>}
    </div>
    <nav aria-label="主导航" onKeyDown={e=>{
      if(e.nativeEvent.isComposing || !["ArrowUp","ArrowDown","Home","End"].includes(e.key))return;
      e.preventDefault();
      const buttons=Array.from(e.currentTarget.querySelectorAll("button"));
      const i=buttons.indexOf(e.target as HTMLButtonElement);
      buttons[e.key==="Home"?0:e.key==="End"?buttons.length-1:(i+buttons.length+(e.key==="ArrowUp"?-1:1))%buttons.length]?.focus();
    }}>
      {pages.map(({key,name,icon:Icon,number})=><button type="button" key={key} data-page={key} aria-label={name} data-tip={number+" / "+name}
         tabIndex={current.key===key?0:-1} aria-current={current.key===key?"page":undefined}
         onClick={()=>goPage(key)}>
        <span className="num">{number}</span><Icon size={18} strokeWidth={1.65}/><span className="nav-title">{name}</span>
      </button>)}
    </nav>
    <div className="rail-tools">
      <button role="switch" aria-checked={simple} aria-label="精简动效" data-tip={"精简动效 · "+(simple?"开":"关")} onClick={()=>setSimple(!simple)}>
        <Sparkles size={17}/><span>精简动效</span><i className="switch" aria-hidden/><small>{simple?"开":"关"}</small>
      </button>
      <span className="version num" title={"版本 "+version}>{version}</span>
    </div>
    {!mobile&&<RailResize/>}
  </aside>
}
function Breadcrumb(){
  const {space,id,tab}=useDesk(s=>s.place);
  const meta=pageOf(space);
  const op=({knowledge:"article",source:"material"} as Record<string,string>)[space]||space;
  const canRead=!!id&&["project","asset","memory","person","knowledge","source"].includes(space)&&tab!=="approval";
  const item=useRead(op,{[space+"_id"]:id},{},canRead);
  const d=canRead&&item.data;
  const label=d&&(d.display_name||d.name||d.title||d.label||d.person?.name||d.memory?.title||d.asset?.name||d.card?.name);
  useEffect(()=>{if(label&&id)rememberEntity(space,id,label)},[space,id,label]);
  return <div className="crumb"><span className="num">{meta.number}</span><span>/</span><b>{meta.title}</b>
    {label&&<><span>/</span><span title={label}>{label}</span></>}
  </div>
}
function Topbar(){
  useLayoutEffect(bindWindowDrag, []);
  const {trail,modal,back,place,nativePanel}=useDesk();
  return <header className="topbar">
    <button className="small-menu" aria-label="目录" onClick={()=>modal("menu")}><PanelLeft size={18}/>目录</button>
    <button className="icon back" aria-label="返回" title="返回 · Alt + ←" disabled={!nativePanel&&!trail.length&&!place.id} onClick={back}><ArrowLeft size={18}/></button>
    <Breadcrumb/>
    <button className="command" aria-label="搜索，或输入命令" aria-keyshortcuts="Control+k" onClick={()=>modal("search")}>
      <Search size={17}/><span>搜索，或输入命令</span><kbd>Ctrl K</kbd>
    </button>
    <TerminalMenu/>
    <button className="key quick-create" aria-label="新建" data-write onClick={()=>modal("quick")}><Plus size={17}/>新建</button>
    <LiveClock/>
  </header>
}
function Workbench(){
  const {place, pop, search, msg,busy,locked, simple,leave,saveLeave,opening,expired,offline,lastRead,errors,undo}=useDesk();
  useInteraction();useMotionPreference();
  useFirstFrame(locked&&!opening&&!msg&&!expired,false);
  const View=views[place.space]||Home;
  const panel=useDesk(s=>s.nativePanel);
  return <div className={"app"+(simple?" simple":"")+(offline?" offline":"")}>
    {locked ? <div className="locked">
      {!opening&&<><img alt="" src={brand}/><h1>记忆工坊</h1>
        <p>{expired?"会话已过期，请重新解锁":msg||"工作台已锁定"}</p>
        <button className="key blue" autoFocus onClick={open}><LockKeyhole size={16}/>解锁工作台</button>
      </>}
    </div>:<>
      <button className="skip" onClick={()=>document.querySelector<HTMLElement>(".continue,.viewport main button:enabled,.viewport main input:enabled")?.focus()}>跳到主要内容</button>
      <Rail/><Topbar/>
      <div className="content">
        {offline&&<div className="connection" role="alert">○ 与工作台服务的连接中断，显示的是 {new Date(lastRead).toTimeString().slice(0,5)} 的内容<button className="text" onClick={reconnect}>重试</button></div>}
        <div className="viewport" id="content" data-space={place.space} tabIndex={-1} inert={!!panel}>
          <Guard key={[place.space,place.tab].join("/")}><View/></Guard>
        </div>
      </div>
      {pop==="quick"?<Dial quick/>:pop==="menu"?<div className="veil directory" onMouseDown={e=>{if(e.target===e.currentTarget)desk().back()}}><Rail mobile/></div>:pop==="project"?<ProjectDialog/>:pop==="progress"?<ProgressDrawer/>:pop&&!["node-list","identity"].includes(pop)?<Compose kind={pop}/>:null}
      {search&&<Dial/>}
    </>}
    {leave&&!locked&&<div className="veil centered leave">
      <section className="paper confirm-leave" role="dialog" aria-modal="true" aria-labelledby="leave-title">
        <h3 id="leave-title">有未保存的更改</h3>
        <p>离开后，未保存的内容会丢失。</p>
        <div className="actions">
          <button className="key danger" onClick={leave}>放弃更改</button>
          <button autoFocus data-initial className="key" onClick={cancelLeave}>继续编辑</button>
          {saveLeave&&<button className="key blue" data-write onClick={saveLeave}>保存并离开</button>}
        </div>
      </section>
    </div>}
    {!locked&&(busy||msg)&&<div role="status" aria-live="polite" className={"toast"+(errors?" bad":"")} onMouseEnter={pauseToast} onMouseLeave={resumeToast}>
      {busy?<LoaderCircle className="spinner" size={17}/>:errors?<OctagonAlert size={17}/>:<CircleCheck size={17}/>}
      {busy?"正在核对…":msg}
      {!busy&&undo&&<button className="text" data-write onClick={undo}>撤销</button>}
      {!busy&&<button className="icon" aria-label="关闭回执" onClick={dismissToast}><X size={15}/></button>}
    </div>}
  </div>
}
// 字体来自工作台只读资源。加载完再切换字族，星环可同步重算标注宽度。
async function prepareFont(role:"display"|"grotesk"|"rounded",name:string,source:string,weight:string){
  try{
    const font=await new FontFace(name,source,{weight,display:"swap"}).load();
    document.fonts.add(font);
    document.documentElement.dataset[role]="true";
  }catch{document.documentElement.dataset[role]="false"}
}
void prepareFont("display","PMOS Display",'url("./SmileySans-Oblique.ttf") format("truetype")',"400");
void prepareFont("grotesk","PMOS Grotesk",'url("./SpaceGrotesk.ttf") format("truetype")',"300 700");
void prepareFont("rounded","PMOS Text",'local("Noto Sans SC"), local("NotoSansSC-Thin")',"100 900");
createRoot(document.getElementById("root")!).render(<QueryClientProvider client={db}><Workbench/></QueryClientProvider>);
connect();
