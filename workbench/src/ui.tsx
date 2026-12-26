import { useState, useEffect, useRef, useLayoutEffect, type ReactNode } from "react";
import {
  ArrowLeft,
  ChevronRight,
  Plus,
  Search,
  RotateCcw,
  CornerDownLeft,
  AlertCircle,
  Inbox,
  X,
} from "lucide-react";
import { pageOf } from "./navigation";
import { desk, useDesk, jump, protect, markDraft, requestNumber, say, finishDraft, cancelLeave, type Row } from "./bridge";
export const kindNames = {
  project: "项目",
  memory: "记忆",
  asset: "素材",
  knowledge: "知识",
  person: "人脉",
  source: "笔记",
  asset_group: "素材",
  people_group: "人脉",
};
export const categories = {
  identity: "关于我",
  goals: "目标",
  preferences: "偏好",
  experiences: "经历",
  decisions: "决定",
};
export const statuses = {
  pending: "等待中",
  running: "正在处理",
  completed: "已完成",
  cancelled: "已取消",
  retry_scheduled: "等待重试",
  failed: "未完成",
  active: "进行中",
  paused: "暂停",
  archived: "已归档",
  deprecated: "已停用",
  candidate: "候选",
  verified: "已验证",
  unverified: "未验证",
  partially_verified: "部分验证",
  rejected: "已拒绝",
  off: "仅本机",
  synced: "已同步",
  conflict: "有分歧",
  approved: "同意",
  expired: "已过期",
  revoked: "已撤回",
};
export const grades = { A: "我确认过", B: "有出处", C: "AI 推测", D: "待核实" };
export const mirrors = { ...statuses, pending: "等待写入笔记" };
export const facets: Record<string, string> = {
  skill_code: "AI 技能与脚本",
  paper_chart: "科研与论文图例",
  svg: "矢量图 SVG",
  model_3d: "三维模型",
  image: "图像海报",
  design_pack: "设计配套",
  slides: "演示文稿",
  data_doc: "数据文档",
  video: "视觉短片",
};
export const relationships = {
  family: "家人",
  friend: "朋友",
  classmate: "同学",
  mentor: "老师",
  colleague: "合作者",
  industry: "同行",
  senior: "同门",
  other: "其他",
};
export const relations = {
  RELATED_TO: "相关",
  DEPENDS_ON: "依赖",
  PART_OF: "属于",
  CONTRADICTS: "矛盾",
  SUPPORTS: "支持",
  DERIVED_FROM: "源自",
  APPLIED_IN: "用在",
};
export const colors = ["#78BAFF", "#E8B86A", "#CDD8EC", "#6FE0D2"];
export function Head({ title, kicker, children }: { title: string; kicker: string; children?: ReactNode }) {
  const meta=pageOf(useDesk(s=>s.place.space));
  return (
    <div className="head">
      <div>
        <small className="eyebrow"><span>{meta.number}</span> / {meta.key==="asset" || meta.key==="sync" ? kicker.replace(/^\d+\s*\/\s*/,"") : meta.kicker}</small>
        <h1>{title}</h1>
      </div>
      <div className="actions">{children}</div>
    </div>
  );
}
export function useDiameter(ref: { current: HTMLDivElement | null }) {
  const [width, set] = useState(480);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const resize = () => set(el.clientWidth);
    resize();
    const observer = new ResizeObserver(resize);
    observer.observe(el);
    return () => observer.disconnect();
  }, [ref]);
  return width;
}
export function Tabs({ items, value, set }) {
  return (
    <div className="tabs" onKeyDown={e=>{
      if(e.nativeEvent.isComposing || !["ArrowLeft","ArrowRight"].includes(e.key))return;
      const buttons=Array.from(e.currentTarget.querySelectorAll("button:enabled")) as HTMLButtonElement[];
      const next=(buttons.indexOf(e.target as HTMLButtonElement)+(e.key==="ArrowLeft"?-1:1)+buttons.length)%buttons.length;
      e.preventDefault();buttons[next]?.focus(); buttons[next]?.click();
    }}>
      {Object.entries(items).map(([k, v]) => (
        <button key={k} aria-pressed={k === value} onClick={() => k !== value && protect(() => set(k))}>
          {String(v)}
        </button>
      ))}
    </div>
  );
}
export function Filter({ value, set, placeholder = "查找" }) {
  return (
    <label className="filter">
      <Search size={16} />
      <input
        type="search"
        aria-label={placeholder}
        placeholder={placeholder}
        value={value}
        maxLength={120}
        onChange={(e) => set(e.target.value)}
      />
    </label>
  );
}
export function Result({
  res,
  hint = "暂时没有记录",
  allowEmpty=false,
  children,
}: {
  res: any;
  hint?: string;
  allowEmpty?: boolean;
  children?: ReactNode;
}) {
  if (res.isError && !res.data)
    return (
      <div className="empty">
        <AlertCircle />
        <strong>无法读取{res.label || "这部分内容"}</strong>
        <span>{res.error.message}</span>
        <button className="key" onClick={() => res.refetch()}>
          <RotateCcw size={15} />
          {res.isFetching ? "重试中…" : "重试"}
        </button>
      </div>
    );
  if (res.isPending)
    return (
      <div className="skeleton" aria-label="正在读取">
        <i /><i /><i /><span>仍在加载… <button type="button" className="text" onClick={()=>desk().back()}>取消</button></span>
      </div>
    );
  if (!allowEmpty && (res.items || res.data?.items || res.data)?.length === 0)
    return (
      <div className="empty">
        <Inbox />
        {hint}
      </div>
    );
  return <>{children}</>;
}
export function More({ res }) {
  return res.hasNextPage ? (
    <button className="more" disabled={res.isFetchingNextPage} onClick={() => res.fetchNextPage()}>
      再看一页 · {res.items.length} / {res.total}
    </button>
  ) : null;
}
export function Hits({ items }) {
  return items?.map((h: Row) => (
    <button key={h.kind + h.id} className="line" onClick={() => jump(h)}>
      <small>{kindNames[h.kind]}</small>
      <b>{h.label}</b>
      <ChevronRight size={15} />
    </button>
  ));
}
export function Detail({
  children,
  close = desk().back,
  wide = false,
  className="",
  label="详情",
}: {
  children: ReactNode;
  close?: () => void;
  wide?: boolean;
  className?: string;
  label?: string;
}) {
  return (
    <div
      className="veil"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) protect(close, e.currentTarget);
      }}
    >
      <aside role="dialog" aria-modal="true" aria-label={label} className={"drawer " + (wide ? "wide " : "")+className}>
        <button
          aria-label="合上"
          className="small key x"
          onClick={(e) => protect(close, e.currentTarget.closest(".drawer"))}
        >
          <X size={17} />
        </button>
        {children}
      </aside>
    </div>
  );
}
export function Add({ children, onClick }) {
  return (
    <button data-write className="key blue" onClick={onClick}>
      <Plus size={16} />
      {children}
    </button>
  );
}
export type Field = [string, string, (string | Record<string, string>)?, boolean?];
function masked(initial: Row, k: string) {
  const v = initial[k];
  return (
    initial.protected_fields?.includes(k) ||
    [v]
      .flat()
      .some(
        (s) =>
          typeof s === "string" &&
          (s === "内容已隐藏" || (!initial.protected_fields && s.includes("本地文件"))),
      )
  );
}
function inputValue(raw: string, kind?: Field[2]) {
  const val = raw.trim();
  if (kind === "number") return val ? Number(val) : undefined;
  if (kind === "tags")
    return val
      .split(/[,，\n]/)
      .map((s) => s.trim())
      .filter(Boolean);
  return val;
}
function initialText(initial: Row, k: string, t: Field[2]) {
  const v = initial[k] ?? (typeof t === "object" ? Object.keys(t)[0] : "");
  return Array.isArray(v) ? v.join("，") : String(v ?? "");
}

export function Form({
  fields,
  initial = {},
  onSave,
  afterSave,
  submit = "保存",
  cancel,
  edit = false,
  fullPayload = false,
}: {
  fields: Field[];
  initial?: Row;
  onSave: (r: Row, requestId: string) => Promise<any>;
  afterSave?: (r: Row) => void;
  submit?: string;
  cancel?: () => void;
  edit?: boolean;
  fullPayload?: boolean;
}) {
  const busy = useDesk((s) => s.busy);
  const ref = useRef<HTMLFormElement>(null);
  const sending = useRef(false);
  const receipt = useRef<{ fields: string; id: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [canSave, enable] = useState(false);
  const [completed, done] = useState(false);
  useLayoutEffect(() => {
    const node = ref.current!;
    return () => markDraft(node);
  }, []);

  function values(node: HTMLFormElement) {
    const form = new FormData(node),
      all: Row = {},
      delta: Row = {};
    for (const [k, , t] of fields) {
      if (!form.has(k) || masked(initial, k)) continue;
      const raw = String(form.get(k) ?? "");
      const v = inputValue(raw, t);
      if (v === undefined || (!raw.trim() && !(k in initial))) continue;
      all[k] = v;
      if (JSON.stringify(v) !== JSON.stringify(inputValue(initialText(initial, k, t), t))) delta[k] = v;
    }
    return { all, delta, changed: Object.keys(delta).some((k) => k !== "reason") };
  }
  function reset(node: HTMLFormElement) {
    receipt.current = null;
    node.reset();
    setDirty(false);
    enable(false);
    markDraft(node);
  }
  function watch(node: HTMLFormElement) {
    const { changed } = values(node);
    // 临时清空必填项时，仍应保护草稿。
    const modified = fields.some(([k, , t]) => {
      const el = node.elements.namedItem(k) as HTMLInputElement | null;
      return el && !masked(initial, k) && el.value !== initialText(initial, k, t);
    });
    done(false);
    enable(changed);
    setDirty(modified);
    markDraft(node, modified ? () => reset(node) : undefined);
  }
  return (
    <form
      ref={ref}
      className="form"
      aria-busy={saving}
      onChange={(e) => watch(e.currentTarget)}
      onSubmit={async (e) => {
        e.preventDefault();
        const node = e.currentTarget;
        if (sending.current || desk().busy || completed || desk().offline) return;
        const { all, delta, changed } = values(node);
        if (edit && !changed) return say("还没有修改内容");
        sending.current = true;
        setSaving(true);
        try {
          const body = edit && !fullPayload ? delta : all;
          // 回执丢失后，原样重试复用同一个请求号。
          const signature = JSON.stringify(body);
          if (receipt.current?.fields !== signature)
            receipt.current = { fields: signature, id: requestNumber() };
          const result = await onSave(body, receipt.current.id);
          if (!result || desk().locked) return;
          reset(node);
          done(true);
          if (!finishDraft(node)) afterSave?.(result);
        } catch (err) {
          say((err as Error).message || "保存未完成，草稿已保留");
        } finally {
          cancelLeave();
          sending.current = false;
          setSaving(false);
        }
      }}
    >
      {fields.map(([k, label, t, req], i) => {
        const props = {
          name: k,
          required: !!req,
          autoFocus: !i,
          defaultValue: initialText(initial, k, t),
          autoComplete: "off",
          maxLength: k==="name" && fields.some(f=>f[0]==="project_type") ? 40 : k==="progress_summary" ? 2000 : k==="plan_summary" ? 500 : undefined,
          disabled: !!masked(initial, k) || saving,
        };
        return (
          <label key={k}>
            {label}
            {masked(initial, k) ? <small> · 受保护，保留原文</small> : req && <em> · 必填</em>}
            {typeof t === "object" ? (
              <select {...props}>
                {Object.entries(t).map(([v, title]) => (
                  <option key={v} value={v}>
                    {title}
                  </option>
                ))}
              </select>
            ) : t === "area" ? (
              <textarea rows={k==="progress_summary"||k==="plan_summary"?3:4} {...props} />
            ) : (
              <input
                {...props}
                type={t === "tags" ? "text" : t}
                step={t === "number" ? "any" : undefined}
              />
            )}
          </label>
        );
      })}
      <div className="actions">
        {dirty && <small className="ink-draft">草稿未保存</small>}
        {cancel && (
          <button
            type="button"
            className="key"
            disabled={saving}
            onClick={() => protect(cancel, ref.current)}
          >
            取消
          </button>
        )}
        <button
          type="submit"
          className="key blue"
          disabled={busy || saving || completed || (edit && !canSave)}
        >
          {saving ? "正在保存…" : completed ? "已保存" : submit}
          <CornerDownLeft size={15} />
        </button>
      </div>
    </form>
  );
}
export function InlineEdit({
  fields,
  initial,
  onSave,
  label = "编辑",
  submit,
  revision,
  fullPayload = false,
}: {
  fields: Field[];
  initial: Row;
  onSave: (r: Row, rev?: number) => Promise<any>;
  label?: string;
  submit?: string;
  revision?: number;
  fullPayload?: boolean;
}) {
  const [draft, edit] = useState<Row>();
  return draft ? (
    <Form
      initial={draft.initial}
      fields={fields}
      cancel={() => edit(undefined)}
      submit={submit}
      edit
      fullPayload={fullPayload}
      onSave={(b) => onSave(b, draft.rev)}
      afterSave={() => edit(undefined)}
    />
  ) : (
    <button className="key" onClick={() => edit({ initial, rev: revision })}>
      {label}
    </button>
  );
}
export function Source({ value }) {
  return value ? (
    <blockquote>
      <b>{value.label}</b>
      <p>{value.quote || value.locator || "暂时没有可展示的引文"}</p>
    </blockquote>
  ) : null;
}
export function LiveClock() {
  const [value, set] = useState(new Date());
  useEffect(() => {
    const t = setInterval(() => set(new Date()), 10000);
    return () => clearInterval(t);
  }, []);
  return (
    <time>
      <span>{value.toLocaleString("zh-CN", { month: "long", day: "numeric" })} {value.toLocaleString("zh-CN", {weekday:"short"})}</span>
      <strong>{value.toTimeString().slice(0, 5)}</strong>
    </time>
  );
}
