import { useEffect, useLayoutEffect, useMemo, useRef, useState, type PointerEvent } from "react";
import { ChevronRight, Crosshair, Minus, Plus, RotateCcw, RotateCw, Waypoints } from "lucide-react";
import { desk, jump, remember, useDesk, useRead, type Row } from "./bridge";
import { Result, kindNames, relations } from "./ui";

type Point={x:number;y:number};
type Camera=Point & {scale:number;angle:number};
type Drag=Point & {id:number;turn:boolean;origin:Camera};
const initial:Camera={x:0,y:0,scale:1,angle:0};
const glyphs={knowledge:"笔记",source:"原始材料",memory:"记忆",project:"项目"};
const clamp=(v:number,lo:number,hi:number)=>Math.max(lo,Math.min(hi,v));

// 仅在关系或可用尺寸改变时布局。固定初值和有限次迭代，拖动时只变换坐标。
function constellation(data:Row,width:number,height:number){
  const all=new Set(data.nodes.map(n=>n.id));
  const edges:Row[]=data.edges.filter(e=>all.has(e.source_id)&&all.has(e.target_id));
  const degree=new Map<string,number>();
  for(const e of edges)for(const id of [e.source_id,e.target_id])degree.set(id,(degree.get(id)||0)+1);
  const nodes:Row[]=data.nodes.filter(n=>degree.has(n.id)).sort((a,b)=>
    Number(b.kind==="knowledge")-Number(a.kind==="knowledge")||degree.get(b.id)!-degree.get(a.id)!);
  const size=nodes.length;
  const halfW=Math.max(60,width*.5-Math.min(62,width*.09));
  const halfH=Math.max(55,height*.5-Math.min(46,height*.12));
  const points=nodes.map((n,i)=>{
    const radius=Math.sqrt((i+.45)/size),theta=i*2.4-.52;
    return {x:halfW*radius*Math.cos(theta),y:halfH*radius*Math.sin(theta),dx:0,dy:0};
  });
  const byId=new Map(nodes.map((n,i)=>[n.id,points[i]]));
  const spacing=Math.sqrt(halfW*halfH*3/Math.max(6,size));
  for(let pass=0;pass<88;pass++){
    for(const a of points){
      const rim=Math.max(0,Math.hypot(a.x/halfW,a.y/halfH)-.75);
      a.dx=-a.x*(.018+rim*.14);a.dy=-a.y*(.018+rim*.14);
    }
    for(let i=0;i<size;i++)for(let j=0;j<i;j++){
      const a=points[i],b=points[j],x=a.x-b.x,y=a.y-b.y,d=Math.max(1,Math.hypot(x,y));
      const force=(spacing*spacing*.06/d+Math.max(0,spacing*.8-d)*.35)/d;
      a.dx+=x*force;a.dy+=y*force;b.dx-=x*force;b.dy-=y*force;
    }
    for(const e of edges){
      const a=byId.get(e.source_id)!,b=byId.get(e.target_id)!;
      const x=a.x-b.x,y=a.y-b.y,d=Math.max(1,Math.hypot(x,y)),pull=.052*(d-spacing*1.15)/d;
      a.dx-=x*pull;a.dy-=y*pull;b.dx+=x*pull;b.dy+=y*pull;
    }
    for(const p of points){
      const damp=(1-pass/90)*Math.min(1,spacing*.22/Math.max(1,Math.hypot(p.dx,p.dy)));
      p.x+=p.dx*damp;p.y+=p.dy*damp;
    }
  }
  // 先居中再按两轴收放至视口，稀疏星图保留边缘空间。
  for(const axis of ["x","y"] as const){
    const values=points.map(p=>p[axis]),lo=Math.min(...values),hi=Math.max(...values);
    const radius=(axis==="x"?halfW:halfH)*(size<=3?.59:size<8?.84:1);
    for(const p of points)p[axis]=(p[axis]-(lo+hi)/2)*2*radius/Math.max(hi-lo,1);
  }
  // 小窗口下给星点留出命中空间，避免挤在同一位置。
  for(let pass=0;pass<12;pass++){
    let changed=false;
    for(let i=0;i<size;i++)for(let j=0;j<i;j++){
      const a=points[i],b=points[j],x=a.x-b.x,y=a.y-b.y,d=Math.hypot(x,y);
      if(d>=25)continue;
      const dx=d?(26-d)*x/(2*d):13,dy=d?(26-d)*y/(2*d):0;
      a.x=clamp(a.x+dx,-halfW,halfW);b.x=clamp(b.x-dx,-halfW,halfW);
      a.y=clamp(a.y+dy,-halfH,halfH);b.y=clamp(b.y-dy,-halfH,halfH);
      changed=true;
    }
    if(!changed)break;
  }
  if(size===2){
    points[0].x=-halfW*.5;points[0].y=halfH*.22;
    points[1].x=halfW*.5;points[1].y=-halfH*.22;
  }
  return {nodes,edges,byId,degree};
}

function transform(p:Point,c:Camera):Point{
  const cos=Math.cos(c.angle)*c.scale,sin=Math.sin(c.angle)*c.scale;
  return {x:p.x*cos-p.y*sin+c.x,y:p.x*sin+p.y*cos+c.y};
}

function labels(nodes:Row[],screen:Map<string,Point>,width:number,height:number,active:string,hover:string){
  const boxes:{left:number;top:number;right:number;bottom:number}[]=[];
  const result=new Map<string,{left:number;top:number;maxWidth:number}>();
  const priority=(n:Row)=>n.id===hover?2:n.id===active?1:0;
  const stars=[...screen.values()];
  const budget=Math.max(8,Math.ceil(width*height/14500));
  for(const n of [...nodes].sort((a,b)=>priority(b)-priority(a))){
    if(result.size>=budget)break;
    const {x,y}=screen.get(n.id)!;
    if(x<0||x>width||y<0||y>height)continue;
    const estimated=Array.from(n.label as string).reduce((sum,ch)=>sum+(ch.charCodeAt(0)>255?14:9),12);
    const max=priority(n)?224:nodes.length>22?104:158;
    const gap=priority(n)?18:14;
    for(const limit of priority(n)?[max,144,94,65]:[max]){
      const w=Math.min(estimated,limit,width-12);
      const mid=clamp(x-w/2,5,width-w-5);
      const tries=[[mid,y+gap],[mid,y-gap-22],[x+gap,y-11],[x-gap-w,y-11]];
      if(priority(n))for(const left of [x-10,x+10-w])tries.push([left,y+gap],[left,y-gap-22]);
      for(const [left,top] of tries){
        const right=left+w,bottom=top+22;
        if(left<4||right>width-4||top<4||bottom>height-4)continue;
        if(boxes.some(b=>left<b.right+4&&right>b.left-4&&top<b.bottom+3&&bottom>b.top-3))continue;
        const pad=priority(n)?7:11;
        if(stars.some(p=>p.x>left-pad&&p.x<right+pad&&p.y>top-pad&&p.y<bottom+pad))continue;
        boxes.push({left,top,right,bottom});
        result.set(n.id,{left:left-x+16,top:top-y+16,maxWidth:w});
        break;
      }
      if(result.has(n.id))break;
    }
  }
  return result;
}

// 恒定星尘只绘制一次，不参与点选，也不表示任何数据关系。
function StarDust({width,height}:{width:number;height:number}){
  const layer=useRef<HTMLCanvasElement>(null);
  useLayoutEffect(()=>{
    const el=layer.current!,ctx=el.getContext("2d");
    if(!ctx||!width||!height)return;
    let seed=3471;
    const rand=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296);
    const ratio=Math.min(window.devicePixelRatio||1,2,3600/width);
    el.width=width*ratio;el.height=height*ratio;ctx.scale(ratio,ratio);
    const count=Math.min(5600,Math.ceil(width*height/670));
    for(let i=0;i<count;i++){
      const x=rand(),y=i%3?rand():.77-.53*x+(rand()+rand()+rand()-1.5)*.24;
      const d=rand()**4;
      ctx.globalAlpha=.18+d*.47;
      ctx.fillStyle=i%7?"#adceff":"#fff1cd";
      ctx.beginPath();ctx.arc(x*width,y*height,.35+.68*d,0,Math.PI*2);ctx.fill();
    }
  },[width,height]);
  return <canvas ref={layer} className="graph-dust" aria-hidden/>;
}

export function Network({toList}){
  const state=useDesk(s=>s.place.state)||{};
  const type=state.relation||"";
  const [inspect,setEdge]=useState("");
  const [hover,setHover]=useState("");
  const [view,setView]=useState<Camera>(state.camera||initial);
  const camera=useRef(view);
  const frame=useRef(0);
  const field=useRef<HTMLDivElement>(null);
  const drag=useRef<Drag|null>(null);
  const moved=useRef(false);
  const [{width,height},measure]=useState({width:0,height:0});
  const graph=useRead("graph",{},{max_nodes:64,relation_types:type?[type]:undefined,include_sources:true});
  const {nodes,edges,byId,degree}=useMemo(()=>constellation(graph.data||{nodes:[],edges:[]},width,height),
    [graph.data,width,height]);
  const focus=nodes.find(n=>n.id===state.node)||nodes[0];
  const linked=edges.filter(e=>focus&&(e.source_id===focus.id||e.target_id===focus.id));
  const adjacent=new Set(linked.flatMap(e=>[e.source_id,e.target_id]));
  const near=nodes.filter(n=>n!==focus&&adjacent.has(n.id));
  const selected=linked.find(e=>e.id===inspect);
  const screen=new Map(nodes.map(n=>{
    const p=transform(byId.get(n.id)!,view);
    return [n.id,{x:p.x+width/2,y:p.y+height/2}];
  }));
  const places=labels(nodes,screen,width,height,focus?.id,hover);

  function move(next:Camera){
    camera.current=next;
    if(!frame.current)frame.current=requestAnimationFrame(()=>{frame.current=0;setView(camera.current)});
  }
  function zoom(factor:number,x=0,y=0){
    const prev=camera.current,scale=clamp(prev.scale*factor,.4,5),ratio=scale/prev.scale;
    move({...prev,scale,x:x+(prev.x-x)*ratio,y:y+(prev.y-y)*ratio});
  }
  function rotate(delta:number,base=camera.current){
    const offset=transform(base,{...initial,angle:delta});
    move({...base,...offset,angle:base.angle+delta});
  }
  useLayoutEffect(()=>{
    const el=field.current;
    if(!el)return;
    const resize=()=>measure({width:el.clientWidth,height:el.clientHeight});
    const wheel=(e:WheelEvent)=>{
      if(!e.deltaY)return;
      e.preventDefault();
      const box=el.getBoundingClientRect();
      const delta=e.deltaY*(e.deltaMode===1?16:e.deltaMode===2?el.clientHeight:1);
      zoom(Math.exp(-clamp(delta,-320,320)*.0016),e.clientX-box.left-box.width/2,e.clientY-box.top-box.height/2);
    };
    resize();
    const observer=new ResizeObserver(resize);observer.observe(el);
    el.addEventListener("wheel",wheel,{passive:false});
    return ()=>{observer.disconnect();el.removeEventListener("wheel",wheel);drag.current=null};
  },[!!focus]);
  useEffect(()=>()=>cancelAnimationFrame(frame.current),[]);
  function start(e:PointerEvent<HTMLDivElement>){
    if(!e.isPrimary||![0,2].includes(e.button))return;
    moved.current=false;
    drag.current={id:e.pointerId,x:e.clientX,y:e.clientY,turn:e.button===2||e.shiftKey,origin:camera.current};
    // 将捕获留在实际命中元素上，未拖动时保留浏览器原生的单击和双击。
    (e.target as Element).setPointerCapture(e.pointerId);
  }
  function pan(e:PointerEvent<HTMLDivElement>){
    const d=drag.current;
    if(!d||d.id!==e.pointerId)return;
    const dx=e.clientX-d.x,dy=e.clientY-d.y;
    if(!moved.current&&Math.hypot(dx,dy)<4)return;
    moved.current=true;
    e.currentTarget.dataset.drag=d.turn?"turn":"pan";
    if(d.turn)rotate((dx-dy)*.008,d.origin);
    else move({...d.origin,x:d.origin.x+dx,y:d.origin.y+dy});
  }
  function finish(e:PointerEvent<HTMLDivElement>){
    if(drag.current?.id!==e.pointerId)return;
    drag.current=null;
    delete e.currentTarget.dataset.drag;
    if(moved.current)setHover("");
  }
  function reset(relation=""){
    move(initial);setHover("");setEdge("");
    remember({state:{...state,relation,node:"",camera:initial}});
  }
  function pick(n:Row,edge=""){
    const p=transform(byId.get(n.id)!,camera.current);
    if(Math.abs(p.x)>width/2-22||Math.abs(p.y)>height/2-22)
      move({...camera.current,x:camera.current.x-p.x,y:camera.current.y-p.y});
    remember({state:{...state,node:n.id,camera:camera.current}});
    setEdge(edge);
  }
  function open(n:Row){
    remember({state:{...state,camera:camera.current}});
    if(n.kind==="knowledge")desk().go("knowledge",n.entity_id,"list");
    else jump(n);
  }
  function arrows(e,n){
    if(e.nativeEvent.isComposing||e.altKey||e.ctrlKey||e.metaKey)return;
    const pin=transform(byId.get(n.id)!,camera.current);
    const shortcut={"Enter":()=>open(n),"+":()=>zoom(1.25,pin.x,pin.y),"=":()=>zoom(1.25,pin.x,pin.y),
      "-":()=>zoom(.8,pin.x,pin.y),"[":()=>rotate(-Math.PI/12),"]":()=>rotate(Math.PI/12),
      "0":()=>{reset(type);field.current?.querySelector<HTMLButtonElement>(".map-node")?.focus({preventScroll:true})}};
    if(shortcut[e.key]){
      e.preventDefault();shortcut[e.key]();
      if(!["Enter","0"].includes(e.key))pick(n);
      return;
    }
    const dir={ArrowUp:[0,-1],ArrowRight:[1,0],ArrowDown:[0,1],ArrowLeft:[-1,0]}[e.key];
    if(!dir)return;
    e.preventDefault();
    const a=screen.get(n.id)!;
    const target=nodes.filter(t=>t!==n).map(t=>{
      const p=screen.get(t.id)!,x=p.x-a.x,y=p.y-a.y,dist=Math.max(1,Math.hypot(x,y));
      const dot=(dir[0]*x+dir[1]*y)/dist;
      return {node:t,score:dot-.65*dist/(Math.max(width,height)*view.scale)+(adjacent.has(t.id)?.12:0)};
    }).sort((a,b)=>b.score-a.score)[0]?.node;
    if(target){
      pick(target);
      field.current?.querySelectorAll<HTMLButtonElement>(".map-node")[nodes.indexOf(target)]?.focus({preventScroll:true});
    }
  }
  return <div className={"knowledge-graph"+(focus?"":" graph-unfocused")}>
    <div className="map-inset">
      <div className="row graph-tools">
        <select aria-label="关系类型" value={type} onChange={e=>reset(e.target.value)}>
          <option value="">全部关系</option>
          {Object.entries(relations).map(([k,v])=><option key={k} value={k}>{v}</option>)}
        </select>
        {focus&&<div className="actions">
          <button className="icon" aria-label="缩小" title="缩小（−）" disabled={view.scale<=.4} onClick={()=>zoom(.8)}><Minus size={16}/></button>
          <output aria-label="缩放比例">{Math.round(view.scale*100)}%</output>
          <button className="icon" aria-label="放大" title="放大（+）" disabled={view.scale>=5} onClick={()=>zoom(1.25)}><Plus size={16}/></button>
          <button className="icon" aria-label="逆时针旋转" title="逆时针旋转（[）" onClick={()=>rotate(-Math.PI/12)}><RotateCcw size={16}/></button>
          <button className="icon" aria-label="顺时针旋转" title="顺时针旋转（]）" onClick={()=>rotate(Math.PI/12)}><RotateCw size={16}/></button>
          <button className="text" title="回到全景（0）" onClick={()=>reset(type)}><Crosshair size={15}/>回到全景</button>
        </div>}
      </div>
      <Result res={graph}>
        {focus?<div className="graph-field" role="group" aria-label="知识星轨" aria-describedby="map-how" ref={field}
          onPointerDown={start} onPointerMove={pan} onPointerUp={finish} onPointerCancel={finish} onLostPointerCapture={finish}
          onContextMenu={e=>e.preventDefault()}
          onClickCapture={e=>{if(moved.current&&e.detail){e.preventDefault();e.stopPropagation()}}}
          onDoubleClickCapture={e=>{if(moved.current)e.stopPropagation()}}>
          <StarDust width={width} height={height}/>
          <svg width={width} height={height} aria-hidden="true">
            {edges.map(e=>{
              const a=screen.get(e.source_id)!,b=screen.get(e.target_id)!;
              const path="M"+a.x+","+a.y+" L"+b.x+","+b.y;
              return <g key={e.id} onClick={()=>pick(nodes.find(n=>n.id===e.source_id)!,e.id)}>
                <path className={"strand "+(e.source_id===focus.id||e.target_id===focus.id?"adjacent ":"")+
                  (e.relation_type==="CONTRADICTS"?"opposed ":"")+(e===selected?"inspected":"")}
                  d={path} strokeDasharray={e.origin==="projection"?"4 5":undefined}/>
                <path d={path} fill="none" stroke="transparent" strokeWidth="10" cursor="pointer"/>
              </g>
            })}
          </svg>
          {nodes.map(n=>{
            const p=screen.get(n.id)!,active=n===focus,place=places.get(n.id);
            const size=Math.min(11,5+Math.sqrt(degree.get(n.id)!)*1.7);
            return <button key={n.id} data-key={n.id} aria-pressed={active} title={n.label} aria-label={n.label+" · "+glyphs[n.kind]}
              data-focus-key={"graph-"+n.id} className={"map-node "+n.kind+(n.conflict_ids?.length?" disputed":"")+(adjacent.has(n.id)?" adjacent":"")}
              style={{left:p.x,top:p.y}} tabIndex={active?0:-1}
              onPointerEnter={()=>{if(!drag.current)setHover(n.id)}} onPointerLeave={()=>setHover("")}
              onFocus={e=>{if(e.currentTarget.matches(":focus-visible")&&!drag.current)pick(n)}}
              onClick={()=>pick(n)} onKeyDown={e=>arrows(e,n)} onDoubleClick={()=>open(n)}>
              <i style={{width:size,height:size}}/>{place&&<span aria-hidden style={place}>{n.label}</span>}
            </button>
          })}
        </div>:<div className="empty"><Waypoints size={32}/>
          {type?<><strong>没有符合条件的关系</strong>
            <button className="key" onClick={()=>reset()}>查看全部关系</button></>:
            <><strong>还没有可展示的关系</strong><span>打开一篇笔记，选择「关联笔记」，再填写两篇笔记之间的关系和依据。</span>
              <button className="key" onClick={toList}>去笔记目录</button></>}</div>}
      </Result>
      {graph.data&&(focus||graph.data.missing_evidence_count>0)&&<small className="graph-count">{nodes.length} 个节点　·　{edges.length} 条关系
        {!!graph.data?.missing_evidence_count&&"　·　"+graph.data.missing_evidence_count+" 条待补依据"}
        {graph.data?.truncated&&"　·　仅显示最近的关系"}</small>}
    </div>
    {focus&&<><section className="paper graph-focus" data-scroll>
      <small>当前焦点　/　{glyphs[focus.kind]||kindNames[focus.kind]}</small>
      <h2>{focus.label}</h2>
      <button className="key blue" data-focus-key="graph-open" onClick={()=>open(focus)}>翻开档案 <ChevronRight size={16}/></button>
        <details open={!!selected||undefined} key={focus.id+"-"+inspect}><summary>查看依据 · {linked.length}</summary>
          {(selected?[selected]:linked).map(e=><blockquote key={e.id}><small>{relations[e.relation_type]||"关联"} · {e.origin==="record"?"原始关系":"档案关联"}</small><p>{e.evidence}</p></blockquote>)}
          {selected&&<button className="text" onClick={()=>setEdge("")}>查看全部依据</button>}
        </details>
        <h4>星轨目录 <small>{near.length} 个相邻节点</small></h4>
        {near.map(n=><button className="line" key={n.id} data-focus-key={"link-"+n.id} onClick={()=>pick(n)} onDoubleClick={()=>open(n)}>
          <span>{n.label}</span><ChevronRight size={15}/></button>)}
        {nodes.length>near.length+1&&<details><summary>全部节点 · {nodes.length}</summary>
          {nodes.map(n=><button className="line" key={n.id} aria-pressed={n===focus} onClick={()=>pick(n)}>{n.label}</button>)}
        </details>}
        <button className="text graph-to-list" onClick={toList}>去笔记目录 <ChevronRight size={15}/></button>
    </section>
    <small id="map-how" className="map-help">
      <span>滚轮缩放</span><span>拖动平移</span><span>右键或 Shift 拖动旋转</span>
      <span>方向键选星</span><span>双击或回车打开</span>
    </small></>}
  </div>
}
