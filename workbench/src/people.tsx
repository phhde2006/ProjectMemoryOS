import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ArrowRight, ChevronDown, ChevronLeft, ChevronRight, Eye, EyeOff, Plus, UsersRound, X } from "lucide-react";
import { call, change, desk, protect, remember, rememberEntity, say, snapshot, useDelay, useDesk, usePages, useRead, type Row } from "./bridge";
import { Add, Filter, Form, Head, More, Result, Tabs, relationships, type Field } from "./ui";
import "./people.css";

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
const relation = (p: Row) => relationships[p.relationship_type] || relationships.other;
const label = (p: Row) => p.name && p.name !== p.display_name ? p.display_name + "（" + p.name + "）" : p.display_name;
const initial = (p: Row) => Array.from(String(p.display_name))[0];
function shortName(p: Row) {
  const chars = Array.from(String(p.display_name));
  return chars.length > 4 ? chars.slice(0, 4).join("") + "…" : p.display_name;
}

type Pin = { key: string; title: string; x: number; y: number; members: Row[]; level: number };
type Point = Pick<Pin, "x" | "y">;
const distance = (a: Point, b: Point) => Math.hypot(a.x - b.x, a.y - b.y);
const fullTurn = 2 * Math.PI;

// 图中包含名字的整个点击区域都要避让，不能只检查头像圆的圆心。
function layout(items: Row[], grouped: boolean, width: number, height: number) {
  const outer = Math.max(125, Math.min(width / 2 - 44, height / 2 - 52));
  const inner = Math.min(72, outer * .51);
  const radius = (level: number) => inner + (5 - level) * (outer - inner) / 4;
  const rings = [4, 3, 2, 1].map(radius);
  const pins: Pin[] = [];
  const point = (r: number, angle: number) => ({ x: Math.cos(angle) * r, y: Math.sin(angle) * r });
  if (grouped) {
    const groups = Object.entries(relationships)
      .map(([key, title]) => ({ key, title, members: items.filter(p => p.relationship_type === key) }))
      .filter(group => group.members.length);
    groups.forEach((group, i) => pins.push({
      ...group, level: 0, ...point(radius(2), fullTurn * i / groups.length - Math.PI / 2),
    }));
    return { pins, rings };
  }
  for (let level = 5; level > 0; level--) {
    const ring = items.filter(p => p.closeness === level);
    const r = radius(level);
    const start = -1.03 + (5 - level) * 2.4;
    for (const [i, p] of ring.entries()) {
      const angle = start + i * fullTurn / ring.length;
      const origin = point(r, angle);
      const available = (at: Point) =>
        (Math.abs(at.x) > 63 || at.y > 49 || at.y < -69) &&
        !pins.some(pin => Math.abs(pin.x - at.x) < 78 && Math.abs(pin.y - at.y) < 67);
      // 先沿圆周每次向两侧各让出 12px。同圈空间耗尽后在最近的节点上叠放。
      let at = origin;
      for (let step = 1; !available(at) && step <= Math.ceil(fullTurn * r / 12); step++) {
        at = point(r, angle + (step % 2 ? 1 : -1) * Math.ceil(step / 2) * 12 / r);
      }
      if (available(at)) {
        pins.push({ ...at, level, key: p.id, title: label(p), members: [p] });
        continue;
      }
      const same = pins.filter(pin => pin.level === level);
      const nearest = (same.length ? same : pins).reduce((a, b) => distance(origin, a) <= distance(origin, b) ? a : b);
      nearest.members.push(p);
      nearest.title = nearest.members.every(m => m.closeness === nearest.level) ? "亲密度 " + nearest.level : "附近的名片";
    }
  }
  return { pins, rings };
}

// 静态点云不参与鼠标命中，精简动效和普通模式都不需要逐帧绘制。
const dust = Array.from({ length: 240 }, (_, i) => {
  const a = i * 2.39996, r = 38 + Math.sqrt(i / 240) * 310;
  return "M" + (340 + r * Math.cos(a)).toFixed(1) + " " + (270 + r * Math.sin(a) * .8).toFixed(1) + "h.25";
}).join(" ");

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
  const { pins, rings } = useMemo(() => layout(items, grouped, size[0], size[1]), [items, grouped, size]);
  function navigate(key: string, current: Pin) {
    const [dx, dy] = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[key]!;
    const others = pins.filter(pin => pin !== current);
    if (!others.length) return;
    const forward = (p: Pin) => (p.x - current.x) * dx + (p.y - current.y) * dy;
    const cost = (p: Pin) => distance(current, p) + Math.abs((p.x - current.x) * dy - (p.y - current.y) * dx);
    const next = others.filter(p => forward(p) > 1).sort((a, b) => cost(a) - cost(b))[0] ||
      others.sort((a, b) => forward(a) - forward(b))[0];
    ref.current?.querySelectorAll<HTMLButtonElement>(".people-node")[pins.indexOf(next)]?.focus();
  }
  return <div className="people-map compass" ref={ref} role="group" aria-label={(grouped ? "关系圈" : "亲疏图") + "，共 " + total + " 人"}
    onClick={e => { if (e.target === e.currentTarget) onClear(); }}>
    <svg className="people-dust" aria-hidden="true" viewBox="0 0 680 540" preserveAspectRatio="xMidYMid slice">
      <path d={dust} fill="none" stroke="currentColor" strokeLinecap="round" strokeWidth="1.4" />
    </svg>
    <small className="people-guide">{grouped ? "点圈子查看名片" : "越靠近我，关系越亲密"}</small>
    <small className="people-count">{items.length === total ? "共 " : "已载入 " + items.length + " / "}{total} 人</small>
    {rings.map((r, i) => <i aria-hidden="true" key={i} style={{ width: r * 2 }} />)}
    <strong className="people-origin">我</strong>
    {pins.map(pin => {
      const p = pin.members[0], count = pin.members.length, stack = grouped || count > 1;
      const title = grouped ? pin.title + "，" + count + " 人" : stack ? label(p) + " 等 " + count + " 人" : pin.title;
      return <button key={pin.key} data-focus-key={"pin-" + pin.key} data-members={count}
        className={"people-node" + (stack ? " people-stack stack" : "")} title={title} aria-label={title}
        aria-expanded={stack ? group === pin.key : undefined}
        aria-pressed={group ? group === pin.key : pin.members.some(m => m.id === selected)}
        style={{ left: "calc(50% + " + pin.x + "px)", top: "calc(50% + " + pin.y + "px)" }}
        onClick={e => onOpen(pin, e.detail === 0)}
        onKeyDown={e => {
          if (!e.altKey && !e.ctrlKey && !e.nativeEvent.isComposing && ["ArrowLeft", "ArrowRight", "ArrowDown", "ArrowUp"].includes(e.key)) {
            e.preventDefault();
            navigate(e.key, pin);
          }
        }}>
        <b>{grouped ? count : stack ? "+" + (count - 1) : initial(p)}</b>
        <span>{grouped ? pin.title : shortName(p)}</span>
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

function Card({ id, onClose, onArchive }: { id: string; onClose: () => void; onArchive: () => void }) {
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
      <span>姓名</span><span>关系</span><span>单位与角色</span><span>最近联系</span>
    </div>
    <div data-scroll className="people-rows" key={page}>
      {items.map(p => <button key={p.id} data-row data-focus-key={"person-" + p.id}
        className="people-columns" aria-pressed={selected === p.id} onClick={e => choose(p, e.detail === 0)}>
        <b>{label(p)}{p.status === "archived" && <small>已归档</small>}</b>
        <span>{relation(p)} · {p.closeness} / 5</span>
        <span>{[p.organization, p.role].filter(Boolean).join(" · ") || "—"}</span>
        <time>{p.last_contact_date || "还没有记过"}</time>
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
  const selected: string | undefined = place.selected ?? place.id ?? rows[0]?.id;
  const members = group && selected ? rows.filter(p => group.members.some(m => m.id === p.id)) : [];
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
    if (!place.id) {
      const previous = snapshot(place);
      useDesk.setState(s => ({
        trail: [...s.trail.slice(-31), { ...previous, selected: "" }],
        place: { ...place, id: p.id, selected: p.id, state: { ...place.state, localDetail: true } },
      }));
    } else remember({ selected: p.id, id: p.id });
    rememberEntity("person", p.id, p.display_name);
    panel.current?.scrollTo(0, 0);
    if (keyboard || narrow) requestAnimationFrame(() => {
      panel.current?.focus({ preventScroll: true });
      panel.current?.scrollIntoView({ block: "nearest" });
    });
  }
  function open(pin: Pin, keyboard: boolean) {
    protect(() => {
      const stack = mode === "group" || pin.members.length > 1;
      if (stack && members.length && group?.key === pin.key) return expand(undefined);
      expand(stack ? pin : undefined);
      select(pin.members[0], keyboard);
    });
  }
  const filtered = !!query || !!types?.length;
  return <main className="people-page">
    <Head title="人脉" kicker="06 / 朋友与合作伙伴">
      <Add onClick={add}>新建名片</Add>
      <Filter value={term} set={v => protect(() => reset(mode, types, v))} placeholder="称呼、单位或角色" />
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
        {Object.entries(relationships).map(([key, title]) => <option key={key} value={key}>{title}</option>)}
      </select>
    </div>
    <Result res={res} allowEmpty>
      {!res.total && !place.id ? <div className="empty people-empty">
        <UsersRound aria-hidden="true" /><strong>{filtered ? "没有找到匹配的名片" : "还没有联系人"}</strong>
        {filtered ? <button className="key" onClick={() => reset(mode, [], "")}>清除筛选</button> :
          !list && <button className="text" onClick={() => reset("list")}>查看名册与归档 <ArrowRight size={15} /></button>}
      </div> : <>
        <div className="people-panes">
          {list ? <Roster items={rows} selected={selected} page={page} size={size} total={res.total}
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
            {selected ? <Card key={selected} id={selected} onClose={clear}
              onArchive={() => { if (!list && desk().place === place) clear(); }} /> :
              <div className="empty"><UsersRound /><strong>选择一张名片</strong><small>查看圈子与最近的互动</small></div>}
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
