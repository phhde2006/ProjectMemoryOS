import { useLayoutEffect, useMemo, useRef, useState, useEffect, type PointerEvent, type CSSProperties } from "react";
import { ChevronRight, MoveHorizontal } from "lucide-react";
import { desk, time, useDesk } from "./bridge";
import { fitField, leader, measureLabels, phaseAt, phaseDelta, placeNodes, projectStates } from "./orbit-layout";
import { cpuDisc, width as particleWidth } from "./orbit-particles";
import { gpuDisc } from "./orbit-gpu";
import sky from "./art/sky.webp";
import far from "./art/far.webp";
import planet from "./art/planet.webp";
import near from "./art/near.webp";
import orbit from "./art/orbit.json";

const degreesPerSecond=1.5;
// 移动星点和文字时只更新合成位置，避免每帧重新排版。
const translate=(x:number,y:number)=>"translate3d("+x+"px,"+y+"px,0)";
const textures=[sky,far,planet,near];

type Hold={id:number;last:number;phase:number;x:number;y:number;dead:number};

export function Orrery({items,active,select,open,touched,related,loaded,pending=false}){
  const root=useRef<HTMLElement>(null);
  const footer=useRef<HTMLDivElement>(null);
  const [box,setSize]=useState({w:700,h:784,bottom:68,family:'"Noto Sans SC","Microsoft YaHei UI",sans-serif'});
  const [press,drag]=useState(false);
  const [angle,setAngle]=useState(desk().angle);
  const [focused,focus]=useState(false);
  const [hovered,hover]=useState(false);
  const [asleep,sleep]=useState(()=>document.hidden||!document.hasFocus());
  const [visible,show]=useState(false);
  const covered=useDesk(s=>!!(s.pop||s.search||s.nativePanel||s.leave||s.locked));
  const releaseAt=useRef(0);
  const latest=useRef(angle);
  const [reduced,reduce]=useState(matchMedia("(prefers-reduced-motion: reduce)").matches);
  const [cpuFailed,failCpu]=useState(false);
  const simple=useDesk(s=>s.simple||s.offline)||reduced||cpuFailed;
  const held=useRef<Hold|null>(null);
  const grains=useRef<HTMLCanvasElement>(null);
  const breath=useRef<HTMLDivElement>(null);
  const beacon=useRef<HTMLElement>(null);
  const pulseTime=useRef(0);
  const preferGpu=useDesk(s=>s.preferGpu);
  const [gpuFailed,failGpu]=useState(false);
  const mode=cpuFailed?"static":simple?"paused":preferGpu&&!gpuFailed?"gpu":"cpu";
  const paint=useRef<((angle:number)=>boolean)|null>(null);
  const populated=!!items.length;
  useLayoutEffect(()=>{
    const el=root.current;
    if(!el)return;
    const update=()=>{
      const w=el.clientWidth,h=el.clientHeight;
      show(!!w&&!!h);
      if(!w||!h)return;
      const bottom=footer.current?h-footer.current.offsetTop:0;
      const family=getComputedStyle(el).fontFamily;
      setSize(b=>b.w===w&&b.h===h&&b.bottom===bottom&&b.family===family?b:{w,h,bottom,family});
    };
    const ro=new ResizeObserver(update);
    ro.observe(el);if(footer.current)ro.observe(footer.current);
    const mo=new MutationObserver(update);
    mo.observe(document.documentElement,{attributes:true,attributeFilter:["data-rounded","data-display","data-grotesk"]});
    update();
    return ()=>{ro.disconnect();mo.disconnect()};
  },[populated]);
  useEffect(()=>{
    const media=matchMedia("(prefers-reduced-motion: reduce)");
    const update=()=>reduce(media.matches);
    media.addEventListener("change",update);return()=>media.removeEventListener("change",update);
  },[]);
  useEffect(()=>{
    if(simple&&held.current){
      const h=held.current;
      held.current=null;drag(false);
      useDesk.setState({angle:h.phase});
    }
  },[simple]);
  useEffect(()=>{
    const update=()=>sleep(document.hidden||!document.hasFocus());
    update();
    document.addEventListener("visibilitychange",update);
    window.addEventListener("focus",update);window.addEventListener("blur",update);
    return ()=>{document.removeEventListener("visibilitychange",update);
      window.removeEventListener("focus",update);window.removeEventListener("blur",update)};
  },[]);
  const awake=!simple&&!asleep&&!covered&&visible&&!pending;
  const running=awake&&!press&&!hovered&&!focused;
  const frameInterval=1000/(mode==="gpu"?24:12);
  // 呼吸和旋转共用帧时钟，避免高刷屏单独为光晕反复合成。移入节点只暂停公转。
  useEffect(()=>{
    if(!awake)return;
    let last=performance.now(),request=0;
    function tick(now:number){
      request=requestAnimationFrame(tick);
      if(now-last<frameInterval)return;
      const delta=Math.min(1000,now-last);
      last=now;
      pulseTime.current=(pulseTime.current+delta)%6400;
      const pulse=(1-Math.cos(pulseTime.current*Math.PI/3200))/2;
      if(breath.current)breath.current.style.opacity=String(.025+.195*pulse);
      beacon.current?.style.setProperty("--beacon",String(.15+.77*pulse));
      if(running&&!held.current&&now>=releaseAt.current)
        setAngle(v=>(v+delta*degreesPerSecond/1000)%360);
    }
    request=requestAnimationFrame(tick);
    return ()=>cancelAnimationFrame(request);
  },[awake,running,frameInterval]);
  useLayoutEffect(()=>{latest.current=angle},[angle]);
  useEffect(()=>()=>{if(!desk().locked)useDesk.setState({angle:latest.current})},[]);
  const field=useMemo(()=>fitField(box.w,box.h,box.bottom),[box]);
  const captions=useMemo(()=>measureLabels(items,field,box.family),[items,field,box.family]);
  const descriptions=useMemo(()=>items.map(item=>item.label+"，"+projectStates[item.status]+
    (item.updated_at?"，最近更新 "+time(item.updated_at):"")),[items]);
  const placed=placeNodes(items,captions,field,angle,active);
  // GPU 与 CPU 使用不同的画布。显卡不可用或重置时立即切回二维画布，无需重启。
  useLayoutEffect(()=>{
    const el=root.current,canvas=grains.current;
    if(!el||!canvas||!visible)return;
    const lost=()=>failGpu(true);
    const gpu=mode==="gpu"?gpuDisc(canvas,lost):null;
    if(mode==="gpu"&&!gpu){
      lost();
      return;
    }
    // 内存紧张或驱动重置时，连二维画布也可能创建失败，保留原图与项目操作。
    try {
      paint.current=gpu?.draw??(mode==="cpu"?cpuDisc(canvas):null);
      // 精简动效只画一次，再释放绘制缓冲区。二维画布也不可用时仍有离线底图。
      if(mode==="paused")el.classList.toggle("still-grains",!!cpuDisc(canvas)?.(latest.current));
    } catch {
      paint.current=null;
    }
    if(mode==="cpu"&&!paint.current)failCpu(true);
    const backend=mode==="paused"?"paused":paint.current?mode:"static";
    el.dataset.renderer=backend;
    el.dataset.device=gpu?.adapter??"";
    useDesk.setState({effects:{backend,adapter:gpu?.adapter,fallback:preferGpu&&gpuFailed}});
    return ()=>{
      gpu?.dispose();
      paint.current=null;
      el.classList.remove("with-grains","still-grains");
    };
  },[visible,mode,preferGpu,gpuFailed]);
  // 星点、引线与环带共用同一帧的相位。静止时不重绘，画布不可用时保留完整的离线底图。
  useLayoutEffect(()=>{
    const el=root.current;
    if(!el||!visible||!paint.current)return;
    let ok=false;
    try {ok=paint.current(angle)} catch {paint.current=null}
    el.classList.toggle("with-grains",ok);
    if(!ok){
      if(mode==="gpu")failGpu(true);
      else failCpu(true);
    }
  },[angle,visible,mode]);
  const start=(e:PointerEvent<HTMLDivElement>)=>{
    if(simple||e.button!==0||held.current||(e.target as Element).closest("button"))return;
    const r=e.currentTarget.getBoundingClientRect();
    const x=r.left+r.width/2,y=r.top+r.height/2;
    const dx=e.clientX-x,dy=e.clientY-y,dead=Math.max(12,22*field.scale);
    if(Math.hypot(dx,dy)<dead)return;
    held.current={id:e.pointerId,last:phaseAt(dx,dy),phase:angle,x,y,dead};
    e.currentTarget.setPointerCapture(e.pointerId);drag(true);
  };
  const move=(e:PointerEvent)=>{
    const h=held.current;
    if(!h||h.id!==e.pointerId||simple)return;
    const points=e.nativeEvent.getCoalescedEvents?.()||[];
    for(const p of points.length?points:[e.nativeEvent]){
      const dx=p.clientX-h.x,dy=p.clientY-h.y;
      if(Math.hypot(dx,dy)<h.dead)continue;
      const next=phaseAt(dx,dy);
      h.phase+=phaseDelta(next,h.last);
      h.last=next;
    }
    setAngle(h.phase);
  };
  const end=(e:PointerEvent)=>{
    const h=held.current;
    if(!h||h.id!==e.pointerId)return;
    held.current=null;drag(false);
    // 读取最后一个指针事件的相位，松手后保持当前位置，不抢占选中项。
    releaseAt.current=performance.now()+2000;
    const final=h.phase%360;
    setAngle(final);useDesk.setState({angle:final});
  };
  function layerReady(){
    const layers=Array.from(root.current?.querySelectorAll<HTMLImageElement>(".orbit-field>img")||[]);
    if(layers.length===4&&layers.every(l=>l.complete))loaded(layers.every(l=>!!l.naturalWidth));
  }
  useEffect(()=>{layerReady()},[]);
  // 旧底图的球心并不在图片中心。只平移底图以对准新投影，不拉伸行星和光晕。
  const sizing={"--star-unit":field.unit+"px","--label-size":field.size+"px","--label-line":field.line+"px",
    "--art-left":field.width/2-orbit.cx*field.scale+"px","--art-top":field.height/2-orbit.cy*field.scale+"px",
    "--art-width":700*field.scale+"px","--art-height":784*field.scale+"px",
    "--dust-width":particleWidth/2*field.scale+"px"} as CSSProperties;
  return <section className={"orrery"+(press?" dragging":"")+(simple?" static":"")+(awake?" awake":"")} ref={root} aria-label="项目星仪"
      data-angle={angle} data-running={running} style={sizing}>
    <div className="orbit-field" style={{width:field.width,height:field.height,top:field.top,left:field.left}}
        onPointerDown={start} onPointerMove={move} onPointerUp={end} onLostPointerCapture={end} onPointerCancel={end}>
      {textures.map((src,i)=><img key={src} alt="" aria-hidden="true" src={src} draggable={false}
          onLoad={layerReady} onError={layerReady} className={i===1||i===3?"orbit-dust":undefined}/>)}
      {visible&&<div className="orbit-aperture" aria-hidden="true">
        <canvas key={mode} ref={grains} className="orbit-grains"/>
      </div>}
      <div ref={breath} className="orbit-breath" aria-hidden="true"/>
      {pending&&<div className="orbit-loading" aria-hidden><i/><i/><i/></div>}
      <svg className="leaders" aria-hidden="true">
        {placed.map((node,i)=>{
          const {label,item}=node;
          if(!label)return null;
          const {a,b}=leader(node,label);
          return <line key={item.kind+item.id} x1={a.x} y1={a.y} x2={b.x} y2={b.y} className={active===i?"current":""}/>;
        })}
      </svg>
      {!!placed.length&&<div role="listbox" aria-label="星轨节点" aria-orientation="horizontal" className="nodes"
          onFocus={e=>focus(e.target.matches(":focus-visible"))} onBlur={e=>{if(!e.currentTarget.contains(e.relatedTarget))focus(false)}}>
        {placed.map(({x,y,item,label,tip,caption,w},i)=>{
          const status=projectStates[item.status],selected=i===active;
          const position=label||tip!;
          return <button role="option" key={item.kind+item.id} aria-selected={selected} aria-label={descriptions[i]}
              tabIndex={selected?0:-1} data-focus-key={"star-"+item.id} title={item.label+" · "+status}
              className={"star-node project "+item.status} style={{transform:translate(x-w/2,y-w/2),width:w,height:w}} onClick={()=>select(i)}
              onPointerEnter={e=>{if(e.pointerType==="mouse"&&!held.current)hover(true)}} onPointerLeave={()=>hover(false)}
              onDoubleClick={()=>open(item)}
              onKeyDown={e=>{if(e.key==="Enter"){e.preventDefault();open(item)}else if(e.key===" "){e.preventDefault();select(i)}}}>
            <i ref={selected?beacon:null} className="node-ring" aria-hidden="true"><i className="node-core"/></i>
            <span className={label?"node-label":"node-tip"} style={{width:position.w,
                transform:translate(position.x-x+(w-position.w)/2,position.y-y+(w-position.h)/2)}}>
              {caption.lines.map((line,n)=><span key={n} className="node-line">{line}</span>)}
            </span>
          </button>
        })}
      </div>}
      {focused&&<div role="listbox" className="sr-only" aria-label="按项目列表浏览">
        {items.map((it,i)=>it.kind==="project"&&<div key={it.id} role="option" aria-selected={active===i}>{it.label}</div>)}
      </div>}
    </div>
    {!!placed.length&&<div className="orbit-foot" ref={footer}>
      <div className="gesture">{!simple&&!touched&&!focused?<><MoveHorizontal size={15}/>拖动环带 · 单击选中</>:<>Enter 打开 · ← → 切换</>}
        {!!related&&<button className="text" onClick={()=>desk().modal("node-list")}>星仪目录 <ChevronRight size={13}/></button>}
      </div>
      <div className="legend">{Object.entries(projectStates).map(([key,label])=>{
        const count=items.filter(i=>i.status===key).length;
        return count?<span key={key} className={key}><i className="node-core"/>{label} {count}</span>:null;
      })}</div>
    </div>}
  </section>
}
