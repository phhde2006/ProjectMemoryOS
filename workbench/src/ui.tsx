import { useState, useEffect, type ReactNode } from "react";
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
import { desk, useDesk, native, jump, type Row } from "./bridge";
export const kindNames = {
  project: "项目",
  memory: "记忆",
  asset: "标本",
  knowledge: "知识",
  person: "人脉",
  source: "材料",
  asset_group: "标本",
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
export const grades = { A: "我确认过", B: "有出处", C: "AI 推测", D: "待确认" };
export const mirrors = { ...statuses, pending: "等待写入笔记" };
export const facets = {
  image: "图像",
  slides: "演示文稿",
  svg: "矢量图",
  model: "三维模型",
  skill: "技能",
  other: "其他",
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
export const colors = ["#256ddf", "#de5943", "#db930a", "#28885f"];
export function Head({ title, kicker, children }: { title: string; kicker: string; children?: ReactNode }) {
  return (
    <div className="head">
      <button className="key small" aria-label="返回" onClick={desk().back}>
        <ArrowLeft size={17} />
      </button>
      <div>
        <small>{kicker}</small>
        <h1>{title}</h1>
      </div>
      <div className="actions">{children}</div>
    </div>
  );
}
export function Tabs({ items, value, set }) {
  return (
    <div className="tabs">
      {Object.entries(items).map(([k, v]) => (
        <button key={k} aria-pressed={k === value} onClick={() => set(k)}>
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
  children,
}: {
  res: any;
  hint?: string;
  children?: ReactNode;
}) {
  if (res.isError)
    return (
      <div className="empty">
        <AlertCircle />
        {res.error.message}
        <button className="key" onClick={() => res.refetch()}>
          <RotateCcw size={15} />
          再试一次
        </button>
      </div>
    );
  if (res.isPending)
    return (
      <div className="skeleton" aria-label="正在读取">
        <i />
        <i />
        <i />
      </div>
    );
  if ((res.items || res.data?.items || res.data)?.length === 0)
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
}: {
  children: ReactNode;
  close?: () => void;
  wide?: boolean;
}) {
  return (
    <div
      className="veil"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) close();
      }}
    >
      <aside role="dialog" aria-modal="true" className={"drawer " + (wide ? "wide" : "")}>
        <button aria-label="合上" className="small key x" onClick={close}>
          <X size={17} />
        </button>
        {children}
      </aside>
    </div>
  );
}
export function Add({ children, onClick }) {
  return (
    <button className="key blue" onClick={onClick}>
      <Plus size={16} />
      {children}
    </button>
  );
}
export type Field = [string, string, (string | Record<string, string>)?, boolean?];
export function Form({
  fields,
  initial = {},
  onSave,
  submit = "保存",
  cancel,
}: {
  fields: Field[];
  initial?: Row;
  onSave: (r: Row) => void;
  submit?: string;
  cancel?: () => void;
}) {
  const busy = useDesk((s) => s.busy);
  return (
    <form
      className="form"
      onSubmit={(e) => {
        e.preventDefault();
        const fd = new FormData(e.currentTarget),
          b: Row = {};
        for (const [k, , t] of fields) {
          const val = String(fd.get(k) ?? "").trim();
          if (!val && !(k in initial)) continue;
          if (val === "内容已隐藏" && initial[k] === val) continue;
          b[k] =
            t === "number"
              ? Number(val)
              : t === "tags"
                ? val
                    .split(/[,，\n]/)
                    .map((s) => s.trim())
                    .filter(Boolean)
                : val;
        }
        onSave(b);
      }}
    >
      {fields.map(([k, label, t, req], i) => {
        const props = {
          name: k,
          required: !!req,
          autoFocus: !i,
          defaultValue: initial[k] ?? (typeof t === "object" ? Object.keys(t)[0] : ""),
          autoComplete: "off",
          disabled: initial[k] === "内容已隐藏",
        };
        return (
          <label key={k}>
            {label}
            {req && <em> · 必填</em>}
            {typeof t === "object" ? (
              <select {...props}>
                {Object.entries(t).map(([v, title]) => (
                  <option key={v} value={v}>
                    {title}
                  </option>
                ))}
              </select>
            ) : t === "area" ? (
              <textarea rows={4} {...props} />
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
        {cancel && (
          <button type="button" className="key" onClick={cancel}>
            取消
          </button>
        )}
        <button className="key blue" disabled={busy}>
          {submit}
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
}: {
  fields: Field[];
  initial: Row;
  onSave: (r: Row, rev?: number) => Promise<any>;
  label?: string;
  submit?: string;
  revision?: number;
}) {
  const [draft, edit] = useState<Row>();
  return draft ? (
    <Form
      initial={draft.initial}
      fields={fields}
      cancel={() => edit(undefined)}
      submit={submit}
      onSave={async (b) => {
        if (await onSave(b, draft.rev)) edit(undefined);
      }}
    />
  ) : (
    <button className="key" onClick={() => edit({ initial, rev: revision })}>
      {label}
    </button>
  );
}
export function Classic({ area = "settings", label = "打开经典界面" }) {
  return (
    <button className="key" onClick={() => native(area)}>
      {label}
      <ChevronRight size={15} />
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
      {value.toLocaleString("zh-CN", { month: "long", day: "numeric", weekday: "short" })}
      <strong>{value.toTimeString().slice(0, 5)}</strong>
    </time>
  );
}
