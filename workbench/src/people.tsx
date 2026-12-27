import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ArrowRight, ChevronDown, ChevronLeft, ChevronRight, Eye, EyeOff, Plus, UsersRound, X } from "lucide-react";
import { call, change, desk, protect, remember, rememberEntity, say, snapshot, useDelay, useDesk, usePages, useRead, type Row } from "./bridge";
import { Add, Filter, Form, Head, More, Result, Tabs, relationships, type Field } from "./ui";
import "./people.css";
import { orbitField, useOrbitMotion } from "./people-orbit";
import sky from "./art/sky.webp";
import planet from "./art/planet.webp";
import far from "./art/far.webp";
import near from "./art/near.webp";

const personFields: Field[] = [
  ["name", "姓名", "text", true],
  ["nickname", "怎么称呼"],
  ["relationship_type", "关系", relationships],
  ["closeness", "亲密度 · 5 最近", "number", true],
  ["organization", "单位或学校"],
  ["role", "角色"],
  ["relationship", "圈子"],
  ["how_met", "怎么认识的"],
  ["birthday", "生日 · 月-日"],
  ["likes", "喜欢什么"],
  ["dislikes", "需要避开"],
  ["traits", "特点"],
  ["work_preferences", "合作偏好"],
  ["communication_style", "沟通习惯"],
  ["notes", "我想记住的", "area"],
];
const meeting: Field[] = [
  ["interaction_date", "哪一天", "date", true],
  ["channel", "通过什么方式"],
  ["summary", "聊了些什么", "area", true],
  ["follow_up", "下次别忘了"],
];
const views = { ring: "按亲密度", group: "按圈子", list: "名册与归档" };
const circles = { ...relationships, wechat:"微信联系人" };
const local = (p?: Row) => p?.relationship_type === "wechat";
const relation = (p: Row) => circles[p.relationship_type] || relationships.other;
const label = (p: Row) => p.name && p.name !== p.display_name ? p.display_name + "（" + p.name + "）" : p.display_name;
const initial = (p: Row) => Array.from(String(p.display_name))[0];
function shortName(p: Row) {
  const chars = Array.from(String(p.display_name));
  return chars.length > 4 ? chars.slice(0, 4).join("") + "…" : p.display_name;
}

type Pin = { key: string; title: string; phase: number; scale: number; members: Row[] };
const fullTurn = 2 * Math.PI;

function layout(items: Row[], grouped: boolean, width: number, height: number) {
  const groups = grouped ? Object.entries(circles)
    .map(([key, title]) => ({ key, title, members: items.filter(p => p.relationship_type === key) }))
    .filter(g => g.members.length) : [];
  const single = groups.length === 1;
  const field = orbitField(width, height, single, grouped);
  if (grouped) {
    const pins = groups.map((g,i) => ({...g, phase: -.36 + fullTurn * i / groups.length, scale: 1}));
    return { field, pins, rings: single ? [.74, 1, 1.13] : [.64, 1], single };
  }
  const pins: Pin[] = [];
  const rings = [5,4,3,2,1].map(level => {
    const inner = Math.min(.8, 84 / field.ry);
    return inner + (5 - level) * (1 - inner) / 4;
  });
  const rows = rings.map((scale,i) => ({ scale, members: items.filter(p => p.closeness === 5 - i) }))
    .filter(r => r.members.length);
  // 每个实际亲密度至少保留一颗卫星。按短轴上的最小间距分配额外位置，
  // 让标签在完整公转周期内始终可以点选，拥挤时只合并同一亲密度的名片。
  rows.forEach(({scale},i) => pins.push({
    key:"",title:"",scale,phase:-.45 + i * fullTurn / rows.length,members:[],
  }));
  rows.forEach(({scale,members},i) => {
    const own = [pins[i]];
    for(let n=1; n<72 && own.length<members.length; n++){
      const phase=pins[i].phase+n*fullTurn/72;
      if(pins.some(p=>field.ry*Math.hypot(
        scale*Math.cos(phase)-p.scale*Math.cos(p.phase),
        scale*Math.sin(phase)-p.scale*Math.sin(p.phase))<94)) continue;
      const satellite:Pin={key:"",title:"",scale,phase,members:[]};
      own.push(satellite);
      pins.push(satellite);
    }
    members.forEach((person,j)=>own[j%own.length].members.push(person));
    own.forEach(pin=>{
      const p=pin.members[0];
      pin.key=p.id;
      pin.title=pin.members.length===1 ? label(p) : "亲密度 "+p.closeness;
    });
  });
  return { field, pins, rings, single };
}

function Compass({ items, total, grouped, selected, group, onOpen, onClear }: {
  items: Row[]; total: number; grouped: boolean; selected?: string; group?: string;
  onOpen: (p: Pin, keyboard: boolean) => void; onClear: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [size, resize] = useState([680, 540]);
  useLayoutEffect(() => {
    const node = ref.current!;
    const update = () => resize([node.clientWidth, node.clientHeight]);
    const observer = new ResizeObserver(update);
    update();
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  // 只有尚未标注关系的名片时，用来源分组，避免把它们放进任何亲密度刻度。
  const onlyLocal=items.length>0 && items.every(local);
  const byCircle=grouped || onlyLocal;
  const { pins, rings, field, single } = useMemo(() => layout(items, byCircle, size[0], size[1]), [items, byCircle, size]);
  useOrbitMotion(ref, field, pins);
  const unranked = byCircle ? [] : items.filter(local);
  function navigate(key: string, current: Pin) {
    const [dx, dy] = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[key]!;
    const positions = Array.from(ref.current!.querySelectorAll<HTMLButtonElement>(".people-node"), button => {
      const rect=button.getBoundingClientRect();
      return { button, x:rect.left+rect.width/2, y:rect.top+rect.height/2 };
    });
    const origin=positions[pins.indexOf(current)];
    const others = positions.filter(p => p !== origin);
    if (!others.length) return;
    const forward = (p: typeof origin) => (p.x - origin.x) * dx + (p.y - origin.y) * dy;
    const cost = (p: typeof origin) => Math.hypot(p.x - origin.x,p.y - origin.y) + Math.abs((p.x - origin.x) * dy - (p.y - origin.y) * dx);
    const next = others.filter(p => forward(p) > 1).sort((a, b) => cost(a) - cost(b))[0] ||
      others.sort((a, b) => forward(a) - forward(b))[0];
    next?.button.focus();
  }
  return <div className={"people-map compass"+(single?" people-single":"")} ref={ref} role="group" aria-label={(grouped ? "关系圈" : "亲疏图") + "，共 " + total + " 人"}
    onClick={e => { if (e.target === e.currentTarget) onClear(); }}>
    <img className="people-sky" src={sky} alt="" draggable={false}/>
    <svg className="people-orbits" aria-hidden="true" width="100%" height="100%">
      <defs>
        <linearGradient id="people-track" x1="0" x2=".1" y1="0" y2="1">
          <stop stopColor="#5199de" stopOpacity=".33"/><stop offset=".5" stopColor="#8abfff" stopOpacity=".5"/>
          <stop offset="1" stopColor="#78dfed" stopOpacity=".9"/>
        </linearGradient>
      </defs>
      <g transform={"translate("+size[0]/2+" "+size[1]/2+") rotate("+field.tilt+")"}>
        {rings.map(r=><ellipse key={r} rx={field.rx*r} ry={field.ry*r} fill="none" stroke="url(#people-track)"
          opacity={single && r===1 ? .95 : .35} strokeDasharray={single && r>1 ? "2 6" : undefined}/>)}
        {rings.map((r,i)=><circle key={r} r={i%2?1.6:1.2} className="people-glint" data-scale={r}/>)}
      </g>
    </svg>
    {unranked.length ? <button className="key small people-unranked" aria-expanded={group==="wechat"}
      onClick={e=>onOpen({key:"wechat",title:"微信联系人",members:unranked,scale:1,phase:0},e.detail===0)}>
      微信联系人 · 未标亲密度（{unranked.length}）</button> :
      <small className="people-guide">{onlyLocal ? "未标亲密度 · 点微信联系人查看名片" : grouped ? "点圈子查看名片" : "越靠近我，关系越亲密"}</small>}
    <small className="people-count">{items.length === total ? "共 " : "已载入 " + items.length + " / "}{total} 人</small>
    <strong className="people-origin" style={{width:field.diameter}}>
      <i className="people-breath" aria-hidden="true"/>
      {[far,planet,near].map(src=><img key={src} src={src} alt="" draggable={false}/>)}
      <span>我</span>
    </strong>
    {pins.map(pin => {
      const p = pin.members[0], count = pin.members.length, stack = byCircle || count > 1;
      const title = byCircle ? pin.title + "，" + count + " 人" : stack ? label(p) + " 等 " + count + " 人" : pin.title;
      return <button key={pin.key} data-focus-key={"pin-" + pin.key} data-members={count}
        className={"people-node" + (stack ? " people-stack stack" : "")} title={title} aria-label={title}
        aria-expanded={stack ? group === pin.key : undefined}
        aria-pressed={group ? group === pin.key : pin.members.some(m => m.id === selected)}
        onClick={e => onOpen(pin, e.detail === 0)}
        onKeyDown={e => {
          if (!e.altKey && !e.ctrlKey && !e.nativeEvent.isComposing && ["ArrowLeft", "ArrowRight", "ArrowDown", "ArrowUp"].includes(e.key)) {
            e.preventDefault();
            navigate(e.key, pin);
          }
        }}>
        <b>{byCircle ? count : stack ? "+" + (count - 1) : initial(p)}</b>
        <span>{byCircle ? pin.title : shortName(p)}</span>
      </button>;
    })}
  </div>;
}

function Contact({ id }: { id: string }) {
  const value = useRef<HTMLSpanElement>(null);
  const request = useRef(0);
  const timer = useRef(0);
  const resumed = useRef(false);
  const [seconds, count] = useState<number | null>(null);
  const [pending, wait] = useState(false);
  function hide() {
    request.current++;
    window.clearTimeout(timer.current);
    if (value.current) value.current.textContent = "";
    wait(false);
    count(s => s === null ? null : 0);
  }
  useLayoutEffect(() => {
    const node = value.current!;
    // 原生确认框本身也会导致工作台短暂失焦。此时没有显示值，回执必须再核对焦点和页面。
    const focused = () => { resumed.current = true; };
    const blurred = () => { if (node.textContent || resumed.current) hide(); };
    const visibility = () => { if (document.hidden) hide(); };
    window.addEventListener("focus", focused);
    window.addEventListener("blur", blurred);
    window.addEventListener("pmos-hide-contact", blurred);
    window.addEventListener("pagehide", hide);
    document.addEventListener("visibilitychange", visibility);
    const unsubscribe = useDesk.subscribe((s, prev) => {
      if (s.locked || s.place !== prev.place || s.pop || s.search || s.leave || s.offline) hide();
    });
    return () => {
      request.current++;
      window.clearTimeout(timer.current);
      node.textContent = "";
      unsubscribe();
      window.removeEventListener("focus", focused);
      window.removeEventListener("blur", blurred);
      window.removeEventListener("pmos-hide-contact", blurred);
      window.removeEventListener("pagehide", hide);
      document.removeEventListener("visibilitychange", visibility);
    };
  }, []);
  async function reveal() {
    if (pending) return;
    const ticket = ++request.current;
    resumed.current = false;
    wait(true);
    try {
      // 绕开查询缓存，号码只写入当前显示节点，不进入组件状态、历史、提示或错误消息。
      const reply = await call("contact", { path: { person_id: id } });
      try {
        if (ticket !== request.current || !value.current || document.hidden || !document.hasFocus() ||
            desk().locked || desk().place.space !== "person" || !reply.contact_info) return;
        // 给系统计时器和下一次绘制预留 100ms。用双时钟取较早的截止点，防止休眠或调时延长展示。
        const visibleMs = Math.min(30, reply.hide_after_seconds) * 1000 - 100;
        if (!Number.isFinite(visibleMs) || visibleMs <= 0) return;
        const deadline = Date.now() + visibleMs, end = performance.now() + visibleMs;
        value.current.textContent = reply.contact_info;
        const tick = () => {
          if (request.current !== ticket) return;
          const left = Math.min(deadline - Date.now(), end - performance.now());
          if (left <= 0) return hide();
          count(Math.ceil(left / 1000));
          timer.current = window.setTimeout(tick, Math.min(1000, left));
        };
        tick();
      } finally {
        reply.contact_info = "";
      }
    } catch (error) {
      if (ticket === request.current && (error as Row).status !== 403) say("暂时无法查看联系方式，请重试", true);
    } finally {
      if (ticket === request.current) wait(false);
    }
  }
  return <>
    {!seconds && <button className="key people-reveal" onClick={reveal} disabled={pending}>
      <Eye size={16} />{pending ? "等待确认…" : "查看联系方式"}
    </button>}
    {seconds === 0 && !pending && <small className="people-hidden">已隐藏</small>}
    <div className="people-private" hidden={!seconds}>
      <span className="contact-value" ref={value} />
      <span className="people-countdown" role="timer">{seconds} 秒</span>
      <button className="text" onClick={hide}><EyeOff size={15} />立即隐藏</button>
    </div>
  </>;
}

function Timeline({ person }: { person: Row }) {
  const path = { person_id: person.id };
  const [all, showAll] = useState(false);
  const [open, expand] = useState("");
  const [draft, edit] = useState<Row>();
  const log = usePages("interactions", { include_archived: all, limit: all ? 20 : 5 }, path);
  const scope = useRef<HTMLDivElement>(null);
  const within = (next: () => void) => protect(next, scope.current);
  return <div className="people-timeline" ref={scope}>
    <div className="row">
      <h4>互动时间线</h4>
      <div className="actions">
        {person.status === "active" && !draft && <button data-write className="text" onClick={() => {
          expand("");
          edit({ rev: person.rev, interaction_date: new Date().toLocaleDateString("sv-SE"), channel: "线下见面" });
        }}><Plus size={15} />记一次</button>}
        <button className="text" aria-expanded={all} data-collapsible onClick={() => within(() => {
          edit(undefined);
          expand("");
          showAll(!all);
        })}>{all ? "收起" : "展开全部"}<ChevronDown size={15} /></button>
      </div>
    </div>
    {draft && <Form key={draft.id || "new"} fields={meeting} initial={draft} edit={!!draft.id}
      cancel={() => edit(undefined)} afterSave={() => edit(undefined)}
      onSave={(body, key) => draft.id
        ? change("edit_interaction", body, { ...path, interaction_id: draft.id }, draft.rev, undefined, key)
        : change("add_interaction", body, path, draft.rev, undefined, key)} />}
    <Result res={log} allowEmpty>
      {!log.items.length && !draft && <p className="people-none">还没有记过互动</p>}
      {log.items.map(i => <div key={i.id} className="people-event">
        <button className="people-summary" data-collapsible aria-expanded={open === i.id}
          onClick={() => within(() => { edit(undefined); expand(open === i.id ? "" : i.id); })}>
          <time dateTime={i.interaction_date}>{i.interaction_date}</time>
          <span className="truncate">{i.archived && "已归档 · "}{i.summary}</span>
          <ChevronDown size={14} />
        </button>
        {open === i.id && <div className="people-event-detail">
          <small>{i.channel}{i.mood && " · " + i.mood}</small>
          <p>{i.summary}</p>
          {i.follow_up && <p>下次别忘了 · {i.follow_up}</p>}
          {person.status === "active" ? <div className="actions">
            {!i.archived && <button data-write className="text" onClick={() => within(() => {
              edit(i);
              expand("");
            })}>编辑互动</button>}
            <button data-write className="text" onClick={() => within(async () => {
              const result = await change("archive_interaction", { archived: !i.archived },
                { ...path, interaction_id: i.id }, i.rev, i.archived ? "已恢复互动" : "已归档互动");
              if (result) expand("");
            })}>{i.archived ? "恢复" : "归档"}</button>
          </div> : <small>恢复名片后可编辑互动</small>}
        </div>}
      </div>)}
      {all && <More res={log} />}
    </Result>
  </div>;
}

type CardProps = { id: string; onClose: () => void; onArchive: () => void };

function LocalCard({id,onClose,onArchive}:CardProps) {
  // 校对图仅留在当前名片中，关闭或切换后不进入查询缓存及最近访问记录。
  const [card,show]=useState<Row>();
  const [failed,fail]=useState(false);
  const [editing,edit]=useState(false);
  const [reload,refresh]=useState(0);
  const path={person_id:id};
  useEffect(()=>{
    let active=true;
    fail(false);
    call("person",{path:{person_id:id}}).then(result=>{
      if(active && !desk().locked) show(result);
    }).catch(()=>{if(active)fail(true)});
    return ()=>{active=false};
  },[id,reload]);
  if(failed) return <div className="empty">暂时无法读取本机名片。
    <button className="key" onClick={()=>refresh(n=>n+1)}>重试</button>
    <button className="text" onClick={onClose}>关闭详情</button></div>;
  if(!card) return <div className="empty" role="status">正在读取本机名片…</div>;
  const archive=card.status==="active";
  const profile=card.profile;
  async function save(body:Row,key?:string){
    const result=await change("edit_person",body,path,card!.rev,"已更新本机名片",key);
    if(result) refresh(n=>n+1);
    return result;
  }
  return <article className="people-card rolodex local-person" aria-label="本机微信名片">
    <div className="people-person">
      <div className="people-avatar" aria-hidden="true">{initial(card)}</div>
      <div><h2>{card.display_name}</h2>
        <span className="people-relation">微信通讯录 · {card.needs_review?"待核实":"已核实"}{!archive && " · 已归档"}</span>
      </div>
      <button aria-label="关闭详情" className="icon" onClick={onClose}><X size={17}/></button>
    </div>
    <dl className="people-meta">
      <dt>微信昵称</dt><dd>{profile.nickname || "未记录"}</dd>
      <dt>关系</dt><dd>未标注</dd>
    </dl>
    {profile.image && profile.image!=="内容已隐藏" && <figure>
      <figcaption>导入时的名片 · 左侧为昵称，右侧为备注</figcaption>
      <img src={"data:image/png;base64,"+profile.image} alt="这位联系人的昵称与备注，供核对" draggable={false}/>
    </figure>}
    {editing ? <Form fields={[["name","称呼","text",true],["nickname","微信昵称"]]} initial={profile} edit
      onSave={save} cancel={()=>edit(false)} afterSave={()=>edit(false)}/> :
      <div className="people-actions">
        <button className="key" data-write onClick={()=>protect(()=>edit(true))}>更正称呼与昵称</button>
        <button className="key" data-write onClick={()=>protect(()=>void save({needs_review:!card.needs_review}))}>
          {card.needs_review?"标为已核实":"标为待核实"}</button>
        <button className="key" data-write onClick={()=>protect(async()=>{
          if(await change("archive_person",{archived:archive},path,card.rev,archive?"本机名片已归档":"本机名片已恢复")){
            refresh(n=>n+1);onArchive();
          }
        })}>{archive?"归档":"恢复"}</button>
      </div>}
    <small>仅在本机加密保存。修改不会写回微信，也不会自动同步。</small>
  </article>;
}

function Card({ id, onClose, onArchive }: CardProps) {
  const path = { person_id: id };
  const res = useRead("person", path);
  const p = res.data;
  const [draft, edit] = useState<Row>();
  const archive = p?.status === "active";
  const extra = personFields.slice(7).filter(([key]) => p?.profile[key]);
  return <Result res={res}>
    {p && <article className="people-card rolodex" aria-label="个人详情">
      <div className="people-person">
        <div aria-hidden="true" className="people-avatar">{initial(p)}</div>
        <div>
          <h2 title={label(p)}>{label(p)}</h2>
          <span className="people-relation">{relation(p)} · {p.closeness} / 5{!archive && " · 已归档"}</span>
        </div>
        <button aria-label="关闭详情" className="icon" onClick={onClose}><X size={17} /></button>
      </div>
      {draft ? <Form fields={personFields} initial={draft.profile} edit cancel={() => edit(undefined)}
        afterSave={() => edit(undefined)} onSave={(body, key) => change("edit_person", body, path, draft.rev, undefined, key)} />
      : <>
        <dl className="people-meta">
          <dt>圈子</dt><dd>{p.profile.relationship || p.profile.tags?.join("、") || relation(p)}</dd>
          {(p.organization || p.role) && <><dt>单位与角色</dt><dd>{[p.organization, p.role].filter(Boolean).join(" · ")}</dd></>}
          <dt>最近联系</dt><dd>{p.last_contact_date ? <time>{p.last_contact_date}</time> : "还没有记过"}</dd>
        </dl>
        <div className="people-actions">
          <button className="key" data-write onClick={() => protect(() => edit(p))}>编辑名片</button>
          <button className="key" data-write onClick={() => protect(async () => {
            if (await change("archive_person", { archived: archive }, path, p.rev, archive ? "名片已归档" : "名片已恢复")) onArchive();
          })}>{archive ? "归档" : "恢复"}</button>
          {p.contact_hidden && <Contact id={id} />}
        </div>
        {extra.length > 0 && <details className="people-notes">
          <summary>相识与偏好</summary>
          <dl className="people-meta">
            {extra.map(([key, title]) => <div key={key}><dt>{title}</dt><dd>{p.profile[key]}</dd></div>)}
          </dl>
        </details>}
        <Timeline person={p} />
      </>}
    </article>}
  </Result>;
}

function Roster({ items, selected, choose, page, size, total, turn, loading }: {
  items: Row[]; selected?: string; choose: (p: Row, keyboard: boolean) => void; page: number;
  size: number; total: number; turn: (to: number) => void; loading: boolean;
}) {
  const pages = Math.max(1, Math.ceil(total / size));
  return <section className="people-roster" aria-label="完整名单">
    <div className="people-columns" aria-hidden="true">
      <span>姓名</span><span>关系</span><span>{items.some(local)?"单位或来源":"单位与角色"}</span><span>最近联系</span>
    </div>
    <div data-scroll className="people-rows" key={page}>
      {items.map(p => <button key={p.id} data-row data-focus-key={"person-" + p.id}
        className="people-columns" aria-pressed={selected === p.id} onClick={e => choose(p, e.detail === 0)}>
        <b>{label(p)}{p.status === "archived" && <small>已归档</small>}</b>
        <span>{local(p) ? "未标注" : relation(p)+" · "+p.closeness+" / 5"}</span>
        <span>{local(p) ? "微信 · "+(p.needs_review?"待核实":"已核实") : [p.organization, p.role].filter(Boolean).join(" · ") || "—"}</span>
        <time>{local(p) ? "—" : p.last_contact_date || "还没有记过"}</time>
      </button>)}
    </div>
    <div className="row people-pager">
      <small>共 {total} 人 · 每页 {size} 人</small>
      <div className="actions">
        <button className="icon" aria-label="上一页" disabled={!page || loading} onClick={() => turn(page - 1)}><ChevronLeft size={17} /></button>
        <span className="num" aria-live="polite">{page + 1} / {pages}</span>
        <button className="icon" aria-label="下一页" disabled={page + 1 >= pages || loading} onClick={() => turn(page + 1)}><ChevronRight size={17} /></button>
      </div>
    </div>
  </section>;
}

export function People() {
  const place = useDesk(s => s.place);
  const mode = place.tab || "ring";
  const list = mode === "list";
  const types = place.filters;
  const term: string = place.state?.term || "";
  const query = useDelay(term);
  const [narrow, setNarrow] = useState(() => matchMedia("(max-width:1099px)").matches);
  const [group, expand] = useState<Pin>();
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    const media = matchMedia("(max-width:1099px)");
    const resize = () => setNarrow(media.matches);
    media.addEventListener("change", resize);
    return () => media.removeEventListener("change", resize);
  }, []);
  const size = narrow ? 10 : 20;
  const res = usePages("people", {
    q: query || undefined, relationship_type: types, include_archived: list, limit: list ? size : 100,
  });
  const page = Math.max(0, Math.min(place.state?.page || 0, Math.ceil((res.total || 1) / size) - 1));
  // 还原导航位置或切换窗口宽度后，按后端游标重新取齐当前页，避免把旧页号当作游标。
  const waitingForPage = list && page * size >= res.items.length && !!res.hasNextPage;
  useEffect(() => {
    if (waitingForPage && !res.isFetching && !res.isError) void res.fetchNextPage();
  }, [waitingForPage, res.isFetching, res.isError, res.fetchNextPage]);
  const rows = useMemo<Row[]>(() => {
    const pages = res.data?.pages;
    return list ? pages?.[page]?.items ?? [] : pages?.flatMap(p => p.items) ?? [];
  }, [res.data, list, page]);
  const selected: string | undefined = place.selected ?? place.id ?? (local(rows[0]) ? undefined : rows[0]?.id);
  const members = group ? rows.filter(p => group.members.some(m => m.id === p.id)) : [];
  const DetailCard = selected?.startsWith("wx-") ? LocalCard : Card;
  const add = () => desk().modal("person");
  function reset(tab: string, filters = types, text = term, page = 0) {
    expand(undefined);
    if (place.state?.localDetail) desk().back();
    remember({ tab: tab === mode ? place.tab : tab, filters: filters?.length ? filters : undefined,
      selected: undefined, id: undefined, state: { term: text, page } });
    panel.current?.scrollTo(0, 0);
  }
  function clear() {
    protect(() => {
      expand(undefined);
      if (desk().place.space !== "person") return;
      if (desk().place.state?.localDetail) desk().back();
      else remember({ selected: "", id: undefined });
    });
  }
  function select(p: Row, keyboard: boolean) {
    // 首次打开详情时记住来源行，连续浏览名片只替换当前详情，不让返回键逐张倒退。
    // 微信名片只在本页选中，避免顶栏读取详情或把称呼加入全局最近列表。
    const id=local(p)?undefined:p.id;
    if (!place.id && !place.state?.localDetail) {
      const previous = snapshot(place);
      useDesk.setState(s => ({
        trail: [...s.trail.slice(-31), { ...previous, selected: "" }],
        place: { ...place, id, selected: p.id, state: { ...place.state, localDetail: true } },
      }));
    } else remember({ selected: p.id, id });
    if(!local(p))rememberEntity("person", p.id, p.display_name);
    panel.current?.scrollTo(0, 0);
    if (keyboard || narrow) requestAnimationFrame(() => {
      panel.current?.focus({ preventScroll: true });
      panel.current?.scrollIntoView({ block: "nearest" });
    });
  }
  function open(pin: Pin, keyboard: boolean) {
    protect(() => {
      const stack = mode === "group" || pin.members.length > 1 || pin.key==="wechat";
      if (stack && members.length && group?.key === pin.key) return expand(undefined);
      expand(stack ? pin : undefined);
      if(pin.key==="wechat"){
        remember({selected:"",id:undefined});
        panel.current?.scrollTo(0,0);
        if(keyboard || narrow) requestAnimationFrame(()=>{
          panel.current?.focus({preventScroll:true});
          panel.current?.scrollIntoView({block:"nearest"});
        });
        return;
      }
      select(pin.members[0], keyboard);
    });
  }
  const filtered = !!query || !!types?.length;
  return <main className="people-page">
    <Head title="人脉" kicker="06 / 朋友与合作伙伴">
      <Add onClick={add}>新建名片</Add>
      <Filter value={term} set={v => protect(() => reset(mode, types, v))} placeholder="称呼、昵称、单位或角色" />
    </Head>
    <div className="row people-tabs">
      <Tabs items={views} value={mode} set={tab => reset(tab)} />
      <select aria-label="关系" value={types?.length === 1 ? types[0] : types?.length ? "selection" : ""}
        onChange={e => {
          const value = e.target.value;
          protect(() => reset(mode, value ? [value] : []));
        }}>
        <option value="">所有关系</option>
        {types && types.length > 1 && <option value="selection" disabled>所选关系</option>}
        {Object.entries(circles).map(([key, title]) => <option key={key} value={key}>{title}</option>)}
      </select>
    </div>
    <Result res={res} allowEmpty>
      {!res.total && !selected ? <div className="empty people-empty">
        <UsersRound aria-hidden="true" /><strong>{filtered ? "没有找到匹配的名片" : "还没有联系人"}</strong>
        {filtered ? <button className="key" onClick={() => reset(mode, [], "")}>清除筛选</button> :
          !list && <button className="text" onClick={() => reset("list")}>查看名册与归档 <ArrowRight size={15} /></button>}
      </div> : <>
        <div className="people-panes">
          {!res.total ? <div className="empty people-empty">这张名片已不符合当前筛选条件。</div> :
          list ? <Roster items={rows} selected={selected} page={page} size={size} total={res.total}
            choose={(p, keyboard) => protect(() => select(p, keyboard))}
            loading={res.isFetchingNextPage} turn={to => protect(() => reset(mode, types, term, to))} />
          : <Compass items={rows} total={res.total} grouped={mode === "group"} selected={selected}
              group={members.length ? group?.key : undefined} onOpen={open} onClear={clear} />}
          <aside ref={panel} data-scroll tabIndex={-1} className="people-panel side" aria-label="名片与互动">
            {!!members.length && <div className="people-members group-roster">
              <div className="row"><small>{group?.title} · {members.length} 人</small>
                <button className="text" onClick={() => expand(undefined)}>收起</button>
              </div>
              <div className="actions">
                {members.map(p => <button key={p.id} className="key small" aria-pressed={p.id === selected}
                  onClick={() => protect(() => select(p, false))}>{label(p)}</button>)}
              </div>
            </div>}
            {selected ? <DetailCard key={selected} id={selected} onClose={clear}
              onArchive={() => { if (!list && desk().place === place) clear(); }} /> :
              <div className="empty"><UsersRound /><strong>选择一张名片</strong>
                {rows.length > 0 && rows.every(local) ? <>
                  <small>微信名片仅在本机保存。选中后可核对昵称和备注。</small>
                  {!list && <button className="key" onClick={() => protect(() => reset("list"))}>
                    查看名册（{res.total} 人）<ArrowRight size={15} />
                  </button>}
                </> : <small>查看圈子与最近的互动</small>}
              </div>}
          </aside>
        </div>
        {!list && <div className="people-footer">
          <button className="text" onClick={() => protect(() => reset("list"))}>
            查看完整名单（{res.total} 人）<ArrowRight size={15} />
          </button>
          {res.hasNextPage && <button className="text" disabled={res.isFetchingNextPage}
            onClick={() => protect(() => { expand(undefined); void res.fetchNextPage(); })}>再载入一页</button>}
        </div>}
      </>}
      {res.isError && <button className="text" onClick={() => res.refetch()}>名单有变化，刷新后重试</button>}
    </Result>
  </main>;
}
