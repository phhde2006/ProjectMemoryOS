import { useMemo, useRef, useState } from "react";
import { ChevronRight, Crosshair, Waypoints } from "lucide-react";
import { desk, jump, remember, useDesk, useRead, type Row } from "./bridge";
import { Result, kindNames, relations, useDiameter } from "./ui";

// 分层排出星轨，只在数据或容器宽度变化时计算。没有定时器或逐帧力模拟。
function constellation(data:Row, full:boolean, width:number) {
  const rank = new Map<string,number>();
  for (const edge of data.edges) {
    for (const id of [edge.source_id,edge.target_id]) rank.set(id,(rank.get(id)||0)+1);
  }
  const nodes:Row[] = data.nodes.filter(n=>rank.has(n.id)).sort((a,b)=>
    Number(b.kind==="knowledge")-Number(a.kind==="knowledge") || rank.get(b.id)!-rank.get(a.id)!);
  const byId = new Map(nodes.map(n=>[n.id,n]));
  const used = new Set<string>();
  const ordered:Row[] = [];
  const take = (n?:Row)=>{if(n && !used.has(n.id)){ordered.push(n);used.add(n.id)}};
  // 优先将有直接联系的节点放在同一视图，禁止绘制无落点的边。
  for (const n of nodes) {
    if(used.has(n.id))continue;
    take(n);
    for (const e of data.edges) {
      if (e.source_id===n.id)take(byId.get(e.target_id));
      if (e.target_id===n.id)take(byId.get(e.source_id));
    }
  }
  const shown = ordered.slice(0,full?64:32);
  const visible = new Set(shown.map(n=>n.id));
  const edges:Row[] = data.edges.filter(e=>visible.has(e.source_id)&&visible.has(e.target_id));
  const n=shown.length;
  const tracks = n<=6 ? [n-1] : n<=14 ? [5,n-6] : n<=32 ? [6,10,n-17] : [6,12,19,n-38];
  const coords=new Map<string,{x:number;y:number}>();
  const points=[{x:50,y:48}];
  const crowded = n>32;
  const factor = n<=3?.82:1;
  tracks.filter(v=>v>0).forEach((count,j,active)=>{
    const radius = factor*(j+1)/active.length;
    for(let i=0;i<count;i++){
      const angle=2*Math.PI*(i/count+.075*j)-.65;
      points.push({x:50+radius*39*Math.cos(angle),y:48+radius*38*Math.sin(angle)});
    }
  });
  const limit=Math.min(11,Math.max(4,Math.floor(width/(crowded?105:68))));
  shown.forEach((n,i)=>coords.set(n.id,points[i]));
  return {nodes:shown,edges,coords,limit,total:nodes.length};
}

const glyphs={knowledge:"笔记",source:"原始材料",memory:"记忆",project:"项目"};
export function Network({toList}){
  const state=useDesk(s=>s.place.state)||{};
  const type=state.relation||"";
  const [inspect,setEdge]=useState("");
  const [full,expand]=useState(false);
  const body=useRef<HTMLDivElement>(null);
  const width=useDiameter(body);
  const graph=useRead("graph",{},{
    max_nodes:64, relation_types:type?[type]:undefined, include_sources:true,
  });
  const {nodes,edges,coords,limit,total}=useMemo(
    ()=>constellation(graph.data||{nodes:[],edges:[]},full,width),[graph.data,full,width]);
  const focus=nodes.find(n=>n.id===state.node)||nodes[0];
  const linked=focus?edges.filter(e=>[e.source_id,e.target_id].includes(focus.id)):[];
  const near=nodes.filter(n=>n.id!==focus?.id&&linked.some(e=>e.source_id===n.id||e.target_id===n.id));
  const selected=linked.find(e=>e.id===inspect);
  const set=(patch:Row)=>{remember({state:{...state,...patch}});setEdge("")};
  const pick=(n:Row)=>set({node:n.id});
  function open(n:Row) {
    if(n.kind==="knowledge")desk().go("knowledge",n.entity_id,"list");
    else jump(n);
  }
  function arrows(e,n){
    if(e.nativeEvent.isComposing)return;
    if(e.key==="Enter"){e.preventDefault();open(n);return}
    const dir={ArrowUp:[0,-1],ArrowRight:[1,0],ArrowDown:[0,1],ArrowLeft:[-1,0]}[e.key];
    if(!dir)return;
    e.preventDefault();
    const a=coords.get(n.id)!;
    const candidates=near.length?near:nodes.filter(x=>x.id!==n.id);
    const target=candidates.map(t=>{
      const b=coords.get(t.id)!;
      const x=b.x-a.x,y=b.y-a.y;
      return {node:t, score:(dir[0]*x+dir[1]*y)/Math.max(1,Math.hypot(x,y))-.004*Math.hypot(x,y)};
    }).sort((a,b)=>b.score-a.score)[0]?.node;
    if(target){
      pick(target);
      body.current?.querySelector<HTMLButtonElement>('[data-key="'+target.id+'"]')?.focus({preventScroll:true});
    }
  }
  return <div className="knowledge-graph">
    <div className="map-inset" ref={body}>
      <div className="row">
        <select aria-label="关系类型" value={type} onChange={e=>set({node:"",relation:e.target.value})}>
          <option value="">全部有关系</option>
          {Object.entries(relations).map(([k,v])=><option key={k} value={k}>{v}</option>)}
        </select>
        <div className="actions">
          {total>32&&<button className="text" onClick={()=>expand(!full)}>{full?"收起":"显示全部 "+total}</button>}
          <button className="text" onClick={()=>{set({node:"",relation:""});expand(false)}}><Crosshair size={15}/>回到全景</button>
        </div>
      </div>
      <Result res={graph}>
        {focus?<div className="graph-field" role="group" aria-label="知识星轨">
          <svg viewBox="0 0 800 436" preserveAspectRatio="none" aria-hidden="true">
            <g className="graph-traces" fill="none" transform="rotate(-12 400 210)">
              {[.38,.72,1].map(r=><ellipse key={r} cx="400" cy="210" rx={330*r} ry={155*r}/>)}
            </g>
            {edges.map(e=>{
              const a=coords.get(e.source_id)!,b=coords.get(e.target_id)!;
              const ax=a.x*8, ay=a.y*4.36,bx=b.x*8,by=b.y*4.36;
              const path="M"+ax+","+ay+" Q"+((ax+bx)*.5+(by-ay)*.12)+","+((ay+by)*.5+(ax-bx)*.12)+" "+bx+","+by;
              return <g key={e.id} onClick={()=>{set({node:e.source_id});setEdge(e.id)}}>
                <path className={"strand "+(linked.includes(e)?"adjacent ":"")+(e.relation_type==="CONTRADICTS"?"opposed ":"")+(e===selected?"inspected":"")}
                  d={path} strokeDasharray={e.origin==="projection"?"5 5":undefined}/>
                <path d={path} fill="none" stroke="transparent" strokeWidth="12" cursor="pointer"/>
              </g>
            })}
          </svg>
          {nodes.map((n,i)=>{
            const p=coords.get(n.id)!,active=n.id===focus.id;
            const short=n.label.length>limit?n.label.slice(0,limit)+"…":n.label;
            return <button key={n.id} data-key={n.id} aria-pressed={active} title={n.label} aria-label={n.label+" · "+glyphs[n.kind]}
              data-focus-key={"graph-"+n.id} className={"map-node "+n.kind+(n.conflict_ids?.length?" disputed":"")+(i>12?" dense":"")}
              style={{left:p.x+"%",top:p.y+"%"}} tabIndex={active?0:-1}
              onClick={()=>pick(n)} onKeyDown={e=>arrows(e,n)} onDoubleClick={()=>open(n)}>
              <i/><span aria-hidden>{short}</span>
            </button>
          })}
        </div>:<div className="empty"><Waypoints size={32}/><b>还没有可展示的关系</b>
          <button className="key" onClick={toList}>去笔记目录</button></div>}
      </Result>
      <small className="graph-count">{nodes.length} 个节点　·　{edges.length} 条关系
        {!!graph.data?.missing_evidence_count&&"　·　"+graph.data.missing_evidence_count+" 条待补依据"}
        {graph.data?.truncated&&"　·　仅显示最近的关系"}</small>
    </div>
    <section className="paper graph-focus" data-scroll>
      <small>当前焦点{focus&&"　/　"+(glyphs[focus.kind]||kindNames[focus.kind])}</small>
      <h2>{focus?.label||"还没有选择笔记"}</h2>
      {focus?<><button className="key blue" data-focus-key="graph-open" onClick={()=>open(focus)}>翻开档案 <ChevronRight size={16}/></button>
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
        <button className="text graph-to-list" onClick={toList}>去笔记目录 <ChevronRight size={15}/></button></>:<p>在笔记中添加有据可查的关联，就能在这里查看相关笔记和材料。</p>}
    </section>
    <small className="map-help">点节点查看　·　双击翻开档案　·　方向键在相邻节点间移动</small>
  </div>
}
