import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import {
  Layers3, Box, Image, FileText, Presentation, PenTool, Copy, ScanEye, Film, Braces,
  Check, FolderOpen, Pencil, Plus, Star, X, RotateCcw, TriangleAlert, FileSearch,
  Maximize2, ArrowLeftRight, ChevronRight, ChevronDown, ShieldCheck, PackagePlus,
} from "lucide-react";
import {
  useRead, usePages, useDesk, desk, db, useDelay, remember, rememberEntity, call, change, protect,
  say, native, date, snapshot, type Row,
} from "./bridge";
import { Head, Result, More, Tabs, Filter, InlineEdit, Form, Hits, facets, statuses } from "./ui";
import "./lightbox.css";

const categories = Object.fromEntries(["skill_code","svg","image","model_3d","design_pack","slides","data_doc","video","paper_chart"].map(k => [k,facets[k]]));
const harnesses = {codex:"Codex",claude_code:"Claude Code",antigravity:"Antigravity"};
const proofNames = {
  rendered_image:"成图", python_test_result:"Python 测试", runtime_log:"运行记录",
  build_log:"构建记录", video_output:"视频", mcp_tool_call_result:"工具调用",
};
const proofResults = {partial:"部分通过", passed:"通过", failed:"未通过"};
const starLabels = ["未评","避雷弃用","慎用参考","普通可用","推荐复用","主力首选"];
const moods = ["喜欢","中性","不用"];

function sizeLabel(n?:number) {
  if(n == null) return "未记录";
  if(n < 1024) return n + " B";
  if(n < 1024**2) return (n/1024).toFixed(1)+" KB";
  return (n/1024**2).toFixed(1)+" MB";
}
function stamp(s:string) {
  return s ? new Date(s).toLocaleString("zh-CN",{year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit"}) : "未记录";
}
function aspect(w:number,h:number) {
  // 小图有一次像素取整。仅在半像素内还原常见比例，其他尺寸显示近似宽高比。
  if (!w || !h) return "";
  const common = [[1,1],[4,3],[16,9],[3,2],[5,4],[16,10],[2,1],[21,9],[3,1],[6,5],[5,3]];
  for (const [a,b] of common) {
    const [x,y]=w>=h ? [a,b] : [b,a];
    if(Math.abs(w*y-h*x)<=Math.max(x,y)*.51) return x+":"+y;
  }
  return w>=h ? "≈"+(w/h).toFixed(2)+":1" : "≈1:"+(h/w).toFixed(2);
}
function KindIcon({facet, size=38}) {
  const Icon = ({model_3d:Box,model:Box,image:Image,paper_chart:Image,skill_code:Braces,skill:Braces,
    svg:PenTool,slides:Presentation,video:Film,data_doc:FileText})[facet] || Layers3;
  return <Icon size={size} strokeWidth={1.35} aria-hidden="true"/>;
}

function skillIntro(item:Row) {
  return item.skill_intro || "点开查看技能用途";
}

function skillDescription(item:Row) {
  const text=item.description || "";
  return item.skill_intro && text.startsWith(item.skill_intro+"\n")
    ? text.slice(item.skill_intro.length+1).trim() : text;
}

function tileName(item:Row) {
  const [tool, skill, ...rest] = item.name.split(":");
  return item.skill_scope && skill?.toLowerCase() === tool.toLowerCase() && !rest.length ? skill : item.name;
}

function Thumbnail({item, changed}) {
  const el=useRef<HTMLDivElement>(null);
  const [visible,show]=useState(false), [ratio,setRatio]=useState("");
  useEffect(()=>{
    let timer=0;
    const obs=new IntersectionObserver(([entry])=>{
      clearTimeout(timer);
      if(entry.isIntersecting) timer=window.setTimeout(()=>show(true),75);
    },{root:el.current?.closest(".tray"),rootMargin:"0px 260px"});
    obs.observe(el.current!);
    return ()=>{obs.disconnect();clearTimeout(timer)};
  },[]);
  const thumb=useRead("thumbnail",{asset_id:item.id},{version_id:item.version_id,size:256},visible && item.preview==="raster");
  const drift=changed ?? (thumb.error as any)?.code==="source_drift";
  return <div className={"plate "+item.facet+(item.skill_scope?" lb-skill-card":"")} ref={el}>
    {thumb.data?.url ? <img src={thumb.data.url} alt="" decoding="async"
      onLoad={e=>setRatio(aspect(e.currentTarget.naturalWidth,e.currentTarget.naturalHeight))}/> :
      item.skill_scope ? <><span className="lb-skill-intro">{skillIntro(item)}</span>
        <span className="lb-skill-label">{item.skill_scope}</span></> :
      <><KindIcon facet={item.facet}/><span className="lb-kind">{facets[item.facet]}</span></>}
    {ratio && item.facet!=="model_3d" && <span className="lb-ratio">{ratio}</span>}
    {drift && <span role="img" aria-label="文件内容在导入后有变化" title="文件内容在导入后有变化" className="lb-drift"/>}
    {item.version_number>1 && <span className="lb-version">v{item.version_number}</span>}
  </div>;
}

function Strip({res,id,choose,changes}) {
  const tray=useRef<HTMLDivElement>(null);
  const [width,measure]=useState(168);
  useLayoutEffect(()=>{
    const observer=new ResizeObserver(([entry])=>{
      const size=entry.contentRect.width;
      const n=innerWidth<900 ? 2 : innerWidth<1024 ? 3 : innerWidth<1152 ? 4 : 0;
      measure(n ? Math.floor((size-(n-1)*10)/n) : 168);
    });
    observer.observe(tray.current!);
    return ()=>observer.disconnect();
  },[]);
  const count=res.items.length;
  const virtual=useVirtualizer({
    horizontal:true,count,getScrollElement:()=>tray.current,
    estimateSize:()=>width+10,overscan:3,getItemKey:i=>res.items[i].id,
  });
  useLayoutEffect(()=>virtual.measure(),[virtual,width]);
  const cards=virtual.getVirtualItems(), last=cards.at(-1)?.index;
  const index=res.items.findIndex(it=>it.id===id);
  useEffect(()=>{
    if(index>=0) virtual.scrollToIndex(index,{align:"auto"});
  },[index,id,virtual,width]);
  useEffect(()=>{
    if(last!==undefined && last+3>=count && res.hasNextPage && !res.isFetching && !res.isError)
      void res.fetchNextPage();
  },[last,count,res.hasNextPage,res.isFetching,res.isError]);
  return <div className="tray" ref={tray} role="group" aria-label="素材缩略图带"
    onWheel={e=>{
      const node=e.currentTarget;
      if(!e.deltaX && !e.ctrlKey && node.scrollWidth>node.clientWidth &&
         ((e.deltaY>0 && node.scrollLeft+node.clientWidth<node.scrollWidth-1) || (e.deltaY<0 && node.scrollLeft>0))){
        node.scrollLeft+=e.deltaY;
      }
    }}>
    <div className="lb-film" style={{width:Math.max(0,virtual.getTotalSize()-10)}}>
      {cards.map(card=>{
        const item=res.items[card.index];
        const label=item.skill_scope ? skillIntro(item)+" · "+item.skill_scope : facets[item.facet];
        return <button className="tile" key={item.id} style={{width,left:card.start}}
          title={item.name+" · "+label+" · "+statuses[item.validation_status]+(item.user_rating?" · "+item.user_rating+" 星":"")}
          data-focus-key={"tile-"+item.id} aria-pressed={id===item.id} aria-label={item.name+"，"+label+"，预览 v"+item.version_number}
          onClick={()=>choose(item.id)}
          onKeyDown={e=>{
            if(!["ArrowLeft","ArrowRight","Home","End"].includes(e.key)) return;
            e.preventDefault();
            const next=e.key==="Home"?0:e.key==="End"?count-1:card.index+(e.key==="ArrowLeft"?-1:1);
            if(!res.items[next]) return;
            const nextId=res.items[next].id;
            choose(nextId);
            virtual.scrollToIndex(next,{align:"auto"});
            requestAnimationFrame(()=>tray.current?.querySelector<HTMLButtonElement>('[data-focus-key="tile-'+CSS.escape(nextId)+'"]')?.focus({preventScroll:true}));
          }}>
          <Thumbnail key={item.version_id} item={item} changed={changes[item.version_id]}/>
          <b>{tileName(item)}</b>
        </button>;
      })}
    </div>
    {res.isFetchNextPageError && <button className="key small" onClick={()=>void res.refetch()}>列表已变化，重新加载</button>}
  </div>;
}

function FolderButton({src,act}) {
  return <button className="key small" disabled={!src.can_folder} onClick={()=>act("folder")}
    title={src.can_folder?"只打开登记目录":"未记录可访问的本机目录"}><FolderOpen size={15}/>打开所在文件夹</button>;
}

function FilePlate({item,version,other,source,act,refresh}) {
  const [view,angle]=useState("1"), [compare,toggle]=useState(false), [x,move]=useState(50);
  const [useArchive,archive]=useState(false);
  const src=source.data||{};
  const unreadable=["missing","unavailable","changed"].includes(src.state);
  const archiveAvailable=unreadable && src.archived_copy && src.reason!=="archive" && item.preview!=="none";
  const display=!!src.state && (!unreadable || (archiveAvailable && useArchive));
  const raster=item.preview==="raster";
  const path={asset_id:item.id};
  const img=useRead("preview",path,{version_id:version.id,size:1280,view},display && item.preview!=="none");
  const before=useRead("preview",path,{version_id:other?.id,size:1280,view},display && raster && !!other && compare);
  const reason={
    missing:"文件已被移动或删除",blocked:"当前没有访问该文件的权限",large:"文件超过安全校验大小上限",
    busy:"文件正在被修改，请稍后重试",archive:"归档副本缺失或与登记记录不符",failed:"文件暂时不可访问",
  }[src.reason] || (src.state==="changed"?"原件内容与登记版本不一致":"格式暂不支持预览");
  const failed=unreadable && !display || item.preview==="none" || img.isError;
  const isChanged=src.state==="changed";
  const comparing=compare && other && raster && !failed && display;
  return <section className="lb-plate" aria-label="素材预览">
    <Result res={source}>
      {item.skill_scope ? <div className="lb-skill">
        <span className="lb-skill-label"><Braces size={16}/>技能 · {item.skill_scope}</span>
        <h3>{item.name}</h3>
        <p>{skillDescription(item) || item.usage_instructions || "尚未填写用途说明。"}</p>
        {unreadable && <small role="status">{reason}</small>}
        <div className="actions">
          <FolderButton src={src} act={act}/>
          {src.can_locate && <button className="key small" data-write onClick={()=>act("locate")}>
            <FileSearch size={15}/>重新定位原件</button>}
          {unreadable && <button className="text" disabled={source.isFetching} onClick={refresh}>重新校验</button>}
        </div>
      </div> : failed ? <div className="lb-placeholder">
        <KindIcon facet={item.facet} size={52}/>
        <h3>{unreadable ? "无法读取原件":item.name}</h3>
        <p>{unreadable ? reason : (img.error as Error)?.message || "格式暂不支持预览"}</p>
        <div className="actions">
          {unreadable && <button className="key small" data-write disabled={!src.can_locate}
            title={src.can_locate?"只允许选择校验和相同的原件":"当前版本或类型不支持重新定位"}
            onClick={()=>act("locate")}><FileSearch size={15}/>重新定位原件</button>}
          <FolderButton src={src} act={act}/>
        </div>
        {archiveAvailable && !useArchive && <button className="text" onClick={()=>archive(true)}>查看归档副本</button>}
        {unreadable && !isChanged && <button className="text" disabled={source.isFetching} onClick={refresh}>重新校验</button>}
        {!unreadable && <small>可在文件夹中核对原件。工作台不会自动运行文件。</small>}
      </div> :
      <div className="lb-stage">
        <Result res={img}>
          {img.data?.url ? <img className="lb-original" src={img.data.url} alt={item.name} /> :
          <pre>{img.data?.text}{img.data?.truncated ? "\n\n… 仅显示开头片段" : ""}</pre>}
        </Result>
        {comparing && <div className="lb-before" style={{clipPath:"inset(0 "+(100-x)+"% 0 0)"}}>
          <Result res={before}>{before.data?.url && <img src={before.data.url} alt="对照版"/>}</Result>
        </div>}
        {comparing && <i className="lb-split" style={{left:x+"%"}}/>}
      </div>}
      {!failed && (useArchive && unreadable || version.views===3 || raster && other) &&
        <div className="lb-tools">
          {useArchive && unreadable && <button className="text" onClick={()=>archive(false)}>归档副本 · 返回原件状态</button>}
          {version.views===3 && <Tabs items={{1:"轴测",2:"正视",3:"俯视"}} value={view} set={angle}/>}
          {other && raster && <button className="key small" aria-pressed={compare} onClick={()=>toggle(!compare)}>
            <ArrowLeftRight size={15}/>{compare?"合上对照":"对照 v"+other.version_number}</button>}
          {comparing && <label className="lb-slider">左 v{other.version_number}
            <input type="range" aria-label="对照分界" value={x} onChange={e=>move(+e.target.value)}/>右 v{version.version_number}
          </label>}
        </div>}
    </Result>
  </section>;
}

function Differences({src,version}) {
  return <div className="lb-diff">
    <div><small>项目</small><small>登记时</small><small>本次校验</small></div>
    <div><small>大小</small><span>{sizeLabel(version.file_size)}</span><span>{sizeLabel(src.current_size)}</span></div>
    <div><small>修改时间</small><span>未记录</span><span>{stamp(src.modified_at)}</span></div>
    <div><small>SHA-256</small><code>{src.initial_hash}</code><code>{src.current_hash || "未取得"}</code></div>
    <small>登记时间为 {stamp(version.created_at)}。原件的修改时间未随导入保存。</small>
  </div>;
}

function CitationList({item,links}) {
  const [kept,keep]=useState<Record<string,boolean>>({});
  return <div className="lb-links" id="lb-citations">
    <Result res={links} hint="还没有被引用">
      {links.items.map(ref=>{
        const key=[ref.knowledge_id,ref.knowledge_rev,ref.position,ref.version_id,item.version_id].join("/");
        const old=!!ref.version_id && ref.version_id!==item.version_id;
        return <section key={key}>
          <button className="lb-link" data-focus-key={"cite-"+key}
            onClick={e=>{e.currentTarget.focus({preventScroll:true});desk().go("knowledge",ref.knowledge_id)}}>
            <i/><span>用于「{ref.title}」</span><ChevronRight size={14}/>
          </button>
          <small>{date(ref.updated_at)} · {ref.version_id?"引用版本 v"+ref.version_number:"未指定版本"}
            {old && " ≠ 当前 v"+item.version_number}</small>
          {old && !kept[key] && <div className="actions">
            <button className="text" data-write onClick={()=>protect(()=>void change("repin_asset",{
              knowledge_id:ref.knowledge_id,knowledge_rev:ref.knowledge_rev,
              position:ref.position,from_version_id:ref.version_id,
            },{asset_id:item.id,version_id:item.version_id},item.rev,"已更新这一处引用，原修订已保留"))}>
              把引用更新到 v{item.version_number}</button>
            <button className="text" onClick={()=>keep(prev=>({...prev,[key]:true}))}>保持 v{ref.version_number}</button>
          </div>}
          {old && kept[key] && <button className="text" onClick={()=>keep(prev=>({...prev,[key]:false}))}>
            已保持 v{ref.version_number} · 重新选择</button>}
        </section>;
      })}
      <More res={links}/>
    </Result>
  </div>;
}

function ProofList({item,version}) {
  const [adding,add]=useState(false);
  const path={asset_id:item.id};
  const proof=usePages("evidence",{},{...path,version_id:version.id});
  return <div className="lb-proofs">
    <div className="row"><h3>验证依据 <small>v{version.version_number} · {proof.total??"—"} 条</small></h3>
      {!adding && <button className="text" data-write onClick={()=>add(true)}><ScanEye size={15}/>添加依据</button>}
    </div>
    {adding && <Form fields={[
      ["validation_type","依据",proofNames],["result","结果",proofResults],["details","观察到什么","area",true],
    ]} onSave={(b,requestId)=>change("validate_asset",{...b,asset_version_id:version.id},path,item.rev,
                      "已保存此版本的验证依据",requestId)}
      afterSave={()=>add(false)} cancel={()=>add(false)}/>}
    <Result res={proof} allowEmpty>
      {!proof.items.length && <small>还没有这版的验证记录。</small>}
      {proof.items.map(p=><blockquote key={p.id}>
        <small>{date(p.created_at)} · {proofNames[p.validation_type] || p.validation_type} · {proofResults[p.result] || p.result}</small>
        <p>{p.details}</p>
      </blockquote>)}
      <More res={proof}/>
    </Result>
  </div>;
}

function TagField({item,save}) {
  const [adding,add]=useState(false);
  const tags:Row[]=item.tag_items?.length?item.tag_items:(item.tags||[]).map(label=>({label}));
  return <div className="lb-field"><span>标签</span>
    <div className="lb-tags">
      {tags.map(tag=><button key={tag.id||tag.label} data-write className="lb-tag"
        aria-label={"移除标签 "+tag.label} title={"移除标签 "+tag.label}
        onClick={()=>void save(tag.id?{remove_tag_ids:[tag.id]}:{remove_tags:[tag.label]},"已移除标签")}>
        <span>{tag.label}</span><X size={13}/></button>)}
      {adding ? <Form fields={[["add_tags","添加分类标签（用逗号分隔，支持“项目:名称”）","tags",true]]}
        submit="添加" cancel={()=>add(false)} afterSave={()=>add(false)}
        onSave={(b,requestId)=>{
          if(!b.add_tags?.length) {say("请输入标签");return Promise.resolve(undefined)}
          const parts=b.add_tags.flatMap((tag:string)=>tag.split(/[；;]/)).map((t:string)=>t.trim()).filter(Boolean);
          if(!parts.length || parts.length>12){say("请输入 1 至 12 个标签");return Promise.resolve(undefined)}
          return save({add_tags:parts},"标签已保存",item.rev,requestId);
        }}/> :
        <button className="text" data-write disabled={tags.length>=12} onClick={()=>add(true)}>
          <Plus size={14}/>{tags.length>=12?"已达 12 个":"加标签"}</button>}
    </div>
  </div>;
}

function Preferences({item,save}) {
  const [hover,preview]=useState(0);
  const note:string=item.user_attitude_note || "";
  const first=note.split("\n",1)[0];
  const selected=moods.includes(first)?first:"";
  const comment=selected ? note.slice(first.length).replace(/^\n/,"") : note;
  const protectedNote=item.protected_fields?.includes("user_attitude_note") || note==="内容已隐藏" ||
    (!item.protected_fields && note.includes("本地文件"));
  const blocked=useDesk(s=>s.offline || s.busy);
  const rate=useCallback((n:number)=>{
    if(blocked || n===(item.user_rating||0))return;
    void save(n?{user_rating:n}:{clear_user_rating:true},n?"已评 "+n+" 星":"已清除评分");
  },[blocked,item.user_rating,save]);
  useEffect(()=>{
    function keys(e:KeyboardEvent) {
      const s=desk();
      if(e.defaultPrevented||e.repeat||e.isComposing||e.altKey||e.ctrlKey||e.metaKey||e.shiftKey||
        s.pop||s.locked||s.search||s.leave||s.offline||s.busy||!/^[0-5]$/.test(e.key))return;
      if((e.target as HTMLElement)?.closest?.("input,textarea,select,[contenteditable=true],[role=dialog]"))return;
      e.preventDefault();rate(+e.key);
    }
    window.addEventListener("keydown",keys);
    return ()=>window.removeEventListener("keydown",keys);
  },[rate]);
  return <>
    <div className="lb-field"><span>评分</span>
      <div className="lb-rating" role="group" aria-label="评分，按 1 至 5 设置，按 0 清除" onMouseLeave={()=>preview(0)}>
        {[1,2,3,4,5].map(n=><button key={n} data-write aria-label={n+" 星"} aria-pressed={item.user_rating===n}
          disabled={blocked} title={n+" 星 · "+starLabels[n]} onClick={()=>rate(n)} onMouseEnter={()=>preview(n)}
          className={(hover || item.user_rating || 0)>=n?"filled":""}><Star size={19}/></button>)}
        <button className="text" data-write disabled={blocked || !item.user_rating} onClick={()=>rate(0)}>清除评分</button>
      </div>
    </div>
    <div className="lb-field"><span>态度</span><div className="lb-mood" role="group" aria-label="我的态度">
      {moods.map(m=><button key={m} data-write className="lb-pill" aria-pressed={selected===m}
        disabled={blocked || protectedNote} title={protectedNote?"评语含受保护内容，已保留原文":selected===m?"再次点击取消":m}
        onClick={()=>void save({user_attitude_note:[m===selected?"":m,comment].filter(Boolean).join("\n")},"态度已保存")}>{m}</button>)}
    </div></div>
    {comment && <p className="lb-comment">{protectedNote?"评语受保护，已保留原文":comment}</p>}
  </>;
}

function CopyField({item,version,src}) {
  const [copied,show]=useState(false);
  const waiting=useRef(false);
  useEffect(()=>{
    let timer=0;
    const copied=()=>{
      if(!waiting.current) return;
      waiting.current=false;show(true);clearTimeout(timer);
      timer=window.setTimeout(()=>show(false),1500);
    };
    window.addEventListener("pmos-copied",copied);
    return ()=>{window.removeEventListener("pmos-copied",copied);clearTimeout(timer)};
  },[]);
  async function copy(){
    try {
      const ref=await call("reference",{path:{asset_id:item.id},q:{version_id:version.id}});
      if(desk().locked || desk().place.space!=="asset")return;
      waiting.current=true;
      native((src.state==="changed"?"copy-changed:":["missing","unavailable"].includes(src.state)?"copy-missing:":"copy:")+ref.text);
    }catch(e){say((e as Error).message,true)}
  }
  return <div className="lb-field"><span>引用</span><div className="actions">
    <button className="key small lb-copy" onClick={()=>void copy()} data-focus-key="lb-copy">
      {copied ? <><Check size={15}/>已复制</> : <><Copy size={15}/>复制引用</>}</button>
    {src.state==="changed"?<em>引用可能已过期</em>:
      ["missing","unavailable"].includes(src.state)?<em>将标明原件不可读</em>:<small>原生确认后复制</small>}
  </div></div>;
}

function Inspector({item,version,list,select,source,refresh,act}) {
  const [renaming,rename]=useState(false), [diff,showDiff]=useState(false);
  const [ignored,ignore]=useState("");
  const [showLinks,setLinks]=useState(()=>desk().place.state?.citations===version.id);
  function expand(show:boolean){
    setLinks(show);
    remember({state:{...desk().place.state,citations:show?version.id:undefined}});
  }
  const path={asset_id:item.id};
  const links=usePages("asset_citations",{},path,!!item.citation_count);
  const src=source.data||{};
  const current=version.id===item.version_id;
  const changed=src.state==="changed";
  const missing=["missing","unavailable"].includes(src.state);
  const status=version.validation_status || item.validation_status;
  const mismatch=item.outdated_count>0;
  const save=useCallback(async (body:Row,message?:string,rev=item.rev,requestId?:string)=>{
    const result=await change("edit_asset",body,{asset_id:item.id},rev,message,requestId);
    if(result?.id===item.id && !desk().locked) db.setQueryData(["asset",{asset_id:item.id},{}],result);
    return result;
  },[item.id,item.rev]);
  const first=links.items[0];
  const protectedName=item.protected_fields?.includes("name") || item.name==="内容已隐藏";
  return <section className="lb-info" aria-label="素材信息">
    <div className="lb-fields" data-scroll>
      {!current && <div className="lb-notice lb-history">
        <span>正在查看历史版本 v{version.version_number} · 当前 v{item.version_number}</span>
        <button className="text" onClick={()=>select(item.version_id)}>回到当前版本</button>
      </div>}
      {changed && ignored!==src.current_hash && <div className="lb-notice lb-warning" role="status">
        <strong><TriangleAlert size={15}/>文件内容在导入后有变化</strong>
        <div className="actions">
          <button className="text" disabled={source.isFetching} onClick={refresh}>重新校验</button>
          <button className="text" aria-expanded={diff} onClick={()=>showDiff(!diff)}>{diff?"收起差异":"查看差异"}</button>
          <button className="text" title="仅隐藏本次校验的提示，已有记录和引用保留"
            onClick={()=>ignore(src.current_hash)}>忽略</button>
        </div>
        {diff && <Differences src={src} version={version}/>}
      </div>}
      {missing && <div className="lb-notice lb-warning" role="status">
        <strong><TriangleAlert size={15}/>原件不可读</strong><span>仍可整理信息和复制引用</span>
      </div>}
      {mismatch && <div className="lb-notice lb-warning">
        <span>有 {item.outdated_count} 处引用指向 {item.outdated_versions.map(n=>"v"+n).join("、")}</span>
        <button className="text" aria-expanded={showLinks} onClick={()=>expand(!showLinks)}>
          {showLinks?"收起引用":"查看引用"}</button>
      </div>}
      {showLinks && mismatch && <CitationList item={item} links={links}/>}
      {renaming ? <Form fields={[["name","名称","text",true]]} edit initial={item}
        cancel={()=>rename(false)} afterSave={()=>rename(false)} onSave={(b,r)=>save(b,"名称已保存",item.rev,r)}/> :
        <h2><button className="lb-title" disabled={protectedName} title={protectedName?"受保护的名称":item.name+" · 点击重命名"}
          data-write onClick={()=>rename(true)}><span>{item.name}</span><Pencil size={15}/></button></h2>}
      <div className="lb-meta">
        <span>{facets[item.facet]}</span><span className={"lb-badge "+status}
          title={status==="unverified"?"尚未校验文件内容":"本版本的验证状态"}>{statuses[status]||status}</span>
        <small>{sizeLabel(version.file_size)}</small>
      </div>
      <div className="lb-sections">
      <div className="lb-organize">
      <div className="lb-field"><span>版本</span>
        <div>
          <select aria-label="版本" value={version.id} data-focus-key="lb-version" onChange={e=>select(e.target.value)}>
            {(list.items.length ? list.items : [version]).map(v=>
              <option key={v.id} value={v.id}>v{v.version_number}{v.id===item.version_id?"（当前）":""}
                {v.created_at ? " · "+stamp(v.created_at)+" · "+sizeLabel(v.file_size):""}</option>)}
          </select>
          <More res={list}/>
        </div>
      </div>
      <TagField item={item} save={save}/>
      <Preferences item={item} save={save}/>
      <div className="lb-field"><span>证据</span>
        <div className="lb-evidence">
          {item.project_id && item.project_name && <button className="lb-link"
            data-focus-key="lb-project" onClick={()=>desk().go("project",item.project_id)}>
            <i/><span>用于「{item.project_name}」</span><ChevronRight size={14}/>
          </button>}
          {!!first && !showLinks && <button className="lb-link" data-focus-key={"first-cite-"+first.knowledge_id}
            onClick={e=>{e.currentTarget.focus({preventScroll:true});desk().go("knowledge",first.knowledge_id)}}>
            <i/><span>用于「{first.title}」</span><small>{date(first.updated_at)}</small>
          </button>}
          {!item.project_name && !item.citation_count && <small>还没有被引用</small>}
          {!!item.citation_count && <button className="text" aria-expanded={showLinks}
            onClick={()=>{expand(!showLinks);if(mismatch && !showLinks)requestAnimationFrame(()=>document.getElementById("lb-citations")?.scrollIntoView({block:"nearest"}))}}>
            {showLinks ? "收起引用" : "查看 "+item.citation_count+" 处引用"}<ChevronDown size={13}/></button>}
        </div>
      </div>
      {showLinks && !mismatch && !!item.citation_count && <CitationList item={item} links={links}/>}
      <CopyField item={item} version={version} src={src}/>
      </div>
      <div className="lb-support">
      <section className="lb-extra">
        <div className="row"><h3>版本信息</h3><button className="text" disabled={source.isFetching} onClick={refresh}>
          <RotateCcw size={14}/>{source.isFetching?"核对中…":"重新校验"}</button></div>
        <small>{stamp(version.created_at)} · {version.archived_copy?"本机已有归档":"只读引用"}</small>
        {version.change_description && <p>{version.change_description==="Initial import"?"首次导入":version.change_description}</p>}
        {src.state==="archive" && <small>仅有归档副本，未登记独立原件。</small>}
        {src.state==="ok" && <div className="lb-verified"><ShieldCheck size={15}/>原件与登记校验和一致</div>}
        <div className="actions">
          {src.can_folder && <FolderButton src={src} act={act}/>}
          {src.can_locate && <button className="key small" data-write onClick={()=>act("locate")}>重新定位原件</button>}
        </div>
      </section>
      <section className="lb-extra">
        <h3>说明与用途</h3>
        {item.description || item.usage_instructions ? <>
          {item.description && <p className="lb-description">{item.description}</p>}
          {item.usage_instructions && <p>{item.usage_instructions}</p>}</> : <small>尚未填写说明或使用方式。</small>}
        <InlineEdit label="整理标本" fields={[["name","名称"],["description","说明","area"],
          ["usage_instructions","使用方式","area"],["user_attitude_note","态度与评语（首行可填写喜欢、中性或不用）","area"]]}
          initial={item} revision={item.rev} onSave={(b,r)=>save(b,"标本信息已保存",r)}/>
      </section>
      <ProofList key={version.id} item={item} version={version}/>
      {!!item.related?.length && <section className="lb-extra"><h3>关联素材</h3><Hits items={item.related}/></section>}
      </div>
      </div>
      <small className="lb-safe-hint">原件只以安全图像方式打开。当前未提供可撤销删除，素材与原件均保留。</small>
    </div>
    <div className="lb-footer">
      <button className="key" disabled={!src.can_open} title={src.can_open?"以只读大图查看已校验的原件":"当前原件不支持安全打开"}
        onClick={()=>act("open")}><Maximize2 size={14}/>打开原件</button>
      <button className="key" data-write disabled={!src.can_version} title={current?"添加新版本，旧版本记录和引用保留":"请先回到当前版本"}
        onClick={()=>act("version")}>替换版本</button>
      <button className="key danger" disabled title="当前没有可撤销的删除操作" aria-label="删除，当前不可用">删除</button>
    </div>
  </section>;
}

function Editions({item,requested,select,markChange}) {
  const path={asset_id:item.id};
  const list=usePages("versions",{limit:100},path);
  const vid=requested || item.version_id;
  const edition=list.items.find(v=>v.id===vid);
  const missingVersion=!!requested && !edition;
  const source=useRead("asset_source",{...path,version_id:vid},{},!!edition || !requested);
  const sourceState=source.data?.state;
  const other=list.items.find(v=>v.id!==vid);
  useEffect(()=>{
    if(!missingVersion || list.isFetching || !list.hasNextPage || list.isError)return;
    void list.fetchNextPage();
  },[missingVersion,list.isFetching,list.hasNextPage,list.isError]);
  useEffect(()=>{
    if(sourceState) markChange(vid,sourceState==="changed");
  },[sourceState,vid,markChange]);
  useEffect(()=>{
    if(!edition)return;
    // 快速返回素材时即使有缓存，也要复核原件，防止把刚移走的文件显示成可用。
    if(source.data && !source.isFetching)void source.refetch();
    const onFocus=()=>{if(!document.hidden && !desk().locked)void source.refetch()};
    window.addEventListener("focus",onFocus);
    return ()=>window.removeEventListener("focus",onFocus);
  },[vid,!!edition,source.refetch]);
  async function refresh(){
    const result=await source.refetch();
    if(desk().locked)return;
    if(result.isError) return say("重新校验未完成，请稍后重试",true);
    const state=result.data?.state;
    if(state==="ok" || state==="archive"){
      for(const type of ["thumbnail","preview"])void db.invalidateQueries({queryKey:[type,path,{version_id:vid}]});
    }
    say(({ok:"原件校验通过",archive:"归档副本校验通过",changed:"文件仍与登记版本不同",missing:"仍无法找到原件"})[state]||"暂时无法校验原件",
      state!=="ok" && state!=="archive");
  }
  function act(op:string){
    const exec=()=>native("asset-"+op+":pmos:asset/"+item.id+"/version/"+vid);
    if(op==="locate"||op==="version")protect(exec);else exec();
  }
  const version=edition || {id:item.version_id,version_number:item.version_number,validation_status:item.validation_status};
  return <Result res={list} allowEmpty>
    {missingVersion ? <div className="empty">
      {list.isFetchNextPageError?<><TriangleAlert/>未能读取全部版本。<button className="key" onClick={()=>void list.refetch()}>重试</button></>:
        list.hasNextPage?<><FileSearch/>正在查找指定版本…</>:<><TriangleAlert/>指定版本已失效或不属于这件素材。
          <button className="key" onClick={()=>select(item.version_id)}>查看当前版本 v{item.version_number}</button></>}
    </div>:<div className="lb-workspace">
      <Inspector key={"info-"+vid} item={item} version={version} list={list} select={select} source={source} refresh={refresh} act={act}/>
      <FilePlate key={"preview-"+vid} item={item} version={version} other={other} source={source} refresh={refresh} act={act}/>
    </div>}
  </Result>;
}

export function Lightbox() {
  const place=useDesk(s=>s.place);
  const allowDrop=useDesk(s=>!s.locked && !s.offline && !s.nativePanel && !s.pop && !s.search && !s.leave);
  const [dragging, showDrop]=useState(false);
  useEffect(()=>{
    if(!allowDrop){showDrop(false);return}
    const start=()=>showDrop(true), end=()=>showDrop(false);
    window.addEventListener("skill-drag-start",start);
    window.addEventListener("skill-drag-end",end);
    native("skill-drop-on");
    return ()=>{
      native("skill-drop-off");
      window.removeEventListener("skill-drag-start",start);
      window.removeEventListener("skill-drag-end",end);
    };
  },[allowDrop]);
  const {id,filters,tab}=place;
  const project=tab==="project"?filters?.[0]:undefined;
  // 星仪分组携带分类；从笔记进入时，带素材 ID 的第一项只代表指定的版本。
  const group=!id && !project?filters?.join(",")||"":"";
  const query=place.state?.query??"";
  const facet=place.state?.facet??group;
  const scope=place.state?.scope??(project?"all":"curated");
  const skillCategory=facet==="skill_code" || facet==="skill";
  const skillScope=skillCategory ? place.state?.skillScope || "" : "";
  const requested=place.state?.version??(id && !project?filters?.[0]:undefined);
  const q=useDelay(query);
  const res=usePages("assets",{q:q||undefined,scope,facet:facet?facet.split(","):undefined,project_id:project,skill_scope:skillScope||undefined});
  const focus=id || res.items[0]?.id;
  const read=useRead("asset",{asset_id:focus},{},!!focus);
  const [changes,showChanges]=useState<Record<string,boolean>>({});
  const markChange=useCallback((vid:string,changed:boolean)=>showChanges(prev=>prev[vid]===changed?prev:{...prev,[vid]:changed}),[]);
  const context={query,facet,scope,skillScope};
  function update(values:Row){
    // 退出选卡状态时让全局焦点恢复落在当前筛选控件，避免中断连续输入。
    remember({id:undefined,filters:project?[project]:[],state:{...context,...values},selected:undefined,
      focus:undefined,index:id?snapshot(place).index:undefined});
  }
  function choose(next:string){
    protect(()=>{
      if(next===focus)void db.invalidateQueries({queryKey:["asset_source",{asset_id:next}]});
      if(!id)desk().go("asset",next,tab,project?[project]:[]);
      remember({id:next,filters:project?[project]:[],state:context,selected:next,focus:"tile-"+next,index:undefined});
    });
  }
  function select(next:string){
    protect(()=>remember({id:focus,filters:project?[project]:[],state:{...context,version:next===read.data?.version_id?undefined:next}}));
  }
  useEffect(()=>{
    if(id && id===read.data?.id) rememberEntity("asset",id,read.data.name);
  },[read.data?.id,read.data?.name,id]);
  const tabs={"":"全部",...categories};
  if(facet && !(facet in tabs)) tabs[facet]="当前分组";
  return <main className="lightbox">
    {dragging && <div className="lb-drop" role="status">
      <PackagePlus size={32}/><strong>松开以预览技能</strong>
      <span>选择执行 Agent，核对适用范围后一次部署</span>
    </div>}
    <Head title="灯箱" kicker={"04 / "+(res.total??"—")+" 件标本"}>
      <Filter value={query} set={value=>protect(()=>update({query:value}))} placeholder="名称、标签或用途"/>
      <button className="key" onClick={()=>protect(()=>native("github"))}>来源<ChevronRight size={15}/></button>
      <button className="key lb-install" data-write title="可直接拖入 GitHub、skills.sh 链接或本地 Skill 文件夹"
        onClick={()=>protect(()=>native("skill-import"))}><PackagePlus size={17}/>安装技能</button>
      <button className="key blue" data-write onClick={()=>protect(()=>native("import-asset"))}><Plus size={18}/>上传素材</button>
    </Head>
    <div className="lb-categories">
      <Tabs items={tabs} value={facet} set={value=>update({facet:value,skillScope:""})}/>
      <select aria-label="素材范围" value={scope} onChange={e=>{const value=e.target.value;protect(()=>update({scope:value}))}}>
        <option value="curated">精选</option><option value="all">全库</option><option value="ppt_library">演示文稿库</option>
      </select>
    </div>
    {skillCategory && <div className="lb-skill-filter">
      <label>适用范围
        <select value={skillScope} onChange={e=>{const value=e.target.value;protect(()=>update({skillScope:value}))}}>
          <option value="">全部技能与脚本</option>
          <option value="skills">全部技能</option>
          <option value="universal">通用技能</option>
          <optgroup label="按工具筛选">
            {Object.entries(harnesses).map(([key,name])=><option key={key} value={key}>{name} 可用</option>)}
          </optgroup>
          <optgroup label="仅限单个工具">
            {Object.entries(harnesses).map(([key,name])=><option key={key} value={key+"_only"}>{name} 专用</option>)}
          </optgroup>
          <option value="other">脚本及其他</option>
        </select>
      </label>
      <small>拖入 GitHub、skills.sh 链接或本地 Skill 文件夹，通用技能可一次部署到所有适用工具。</small>
    </div>}
    {project && <div className="lb-context"><span>当前项目的素材</span><button className="text"
      onClick={()=>protect(()=>remember({id:undefined,filters:[],tab:undefined,state:{...context,scope:"all"}}))}>查看全部项目</button></div>}
    <Result res={res} allowEmpty={!!id} hint={skillScope ? "没有匹配的素材。试试切换适用范围或修改搜索词。" : scope==="all"
      ?"全库中没有匹配的素材。试试切换分类、修改搜索词或上传素材。"
      :"没有匹配的素材。试试切换分类、选择全库或上传素材。"}>
      {res.items.length>0 && <Strip res={res} id={focus} choose={choose} changes={changes}/>}
    </Result>
    {focus && <Result res={read}>
      {read.data && <Editions key={read.data.id} item={read.data} requested={requested} select={select} markChange={markChange}/>}
    </Result>}
  </main>;
}
