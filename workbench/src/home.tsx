import { useState, useRef, memo, useMemo } from "react";
import { animate } from "motion";
import {
  ArrowRight,
  ArrowUpRight,
  ChevronLeft,
  ChevronRight,
  Orbit,
  List,
  Layers3,
  UserRound,
  NotebookPen,
  FolderOpen,
  RefreshCw,
} from "lucide-react";
import { useRead, desk, useDesk, jump, type Row, change, time } from "./bridge";
import { Result, kindNames, colors, useDiameter } from "./ui";
const tau = Math.PI * 2;
export function Star() {
  return (
    <svg viewBox="0 0 100 100" className="star" aria-hidden="true">
      <defs>
        <linearGradient id="core" x2="0.8" y2="0.9">
          <stop stopColor="#60a8ff" />
          <stop offset=".48" stopColor="#244fa4" />
          <stop offset="1" stopColor="#101c3d" />
        </linearGradient>
      </defs>
      <path d="M50 0 Q53 46 100 50 Q53 54 50 100 Q46 54 0 50 Q46 46 50 0Z" fill="url(#core)" />
      <circle cx="50" cy="50" r="6.3" fill="white" />
    </svg>
  );
}
const Porcelain = memo(function Porcelain() {
  return (
    <svg className="dial-lines" viewBox="-320 -320 640 640" aria-hidden="true">
      <defs>
        <linearGradient id="edge" x2="0.7" y2="1">
          <stop stopColor="#a5b2c5" />
          <stop offset="1" stopColor="white" />
        </linearGradient>
      </defs>
      {[111, 179, 242, 279, 307].map((r, i) => (
        <g key={r}>
          <circle cy="1.4" r={r} fill="none" stroke="#fff" strokeWidth="2.3" />
          <circle
            r={r}
            fill="none"
            stroke={i === 4 ? "url(#edge)" : "#cbd3dd"}
            strokeWidth={i < 3 ? 1.4 : 1}
          />
        </g>
      ))}
      {Array.from({ length: 180 }, (_, i) => (
        <line
          key={i}
          transform={"rotate(" + i * 2 + ")"}
          y1="-301"
          y2={-301 + (i % 15 === 0 ? 16 : i % 5 === 0 ? 10 : 5)}
          stroke={i % 15 === 0 ? "#495e77" : "#9babbc"}
          strokeWidth={i % 5 ? 1 : 1.6}
        />
      ))}
      {Array.from({ length: 12 }, (_, i) => (
        <g key={i} transform={"rotate(" + 30 * i + ")"}>
          <text
            x="0"
            y="-261"
            fill="#667994"
            fontSize="11.5"
            fontFamily="Consolas"
            textAnchor="middle"
            letterSpacing="1"
          >
            {String(i * 30).padStart(3, "0")}
          </text>
          <line
            y1="-62"
            y2="-251"
            stroke="#cad4dd"
            strokeDasharray={i % 3 ? "1 6" : "3 5"}
            strokeWidth=".9"
          />
        </g>
      ))}
      {colors.map((_, i) => (
        <circle
          key={i}
          transform={"rotate(" + (i * 90 - 77) + ")"}
          r="277"
          fill="none"
          stroke={[colors[0], colors[3], colors[2], colors[1]][i]}
          strokeDasharray="309 1750"
          strokeWidth="2.6"
          strokeLinecap="round"
        />
      ))}
      {Array.from({ length: 60 }, (_, i) => (
        <line
          key={i}
          transform={"rotate(" + i * 6 + ")"}
          y1="-82"
          y2={i % 5 ? -85 : -89}
          stroke="#a7b4c6"
          strokeWidth="1.25"
        />
      ))}
      <path d="M316 -7 L299 0 L316 7Z" fill="#2655ae" />
    </svg>
  );
});
const kinds = ["project", "memory", "asset_group", "people_group"];
const glyphs = [FolderOpen, NotebookPen, Layers3, UserRound];
// Reserve the core, every bead and each accepted label in screen pixels.
// Suppressed names stay available through focus, the paper slip and the index.
function placeLabels(points, size: number, choice?: string) {
  const used = [
    { x: 0, y: 0, r: size * 0.114 },
    ...points.map((p) => ({ x: p.x, y: p.y, r: p.id === choice ? 24 : p.i === 1 ? 10 : 16 })),
  ];
  const labels = new Map<string, { dx: number; dy: number; width: number }>();
  const order = [...points].sort(
    (a, b) => Number(b.id === choice) - Number(a.id === choice) || a.i - b.i || b.weight - a.weight,
  );
  for (const p of order) {
    if (labels.size >= (size < 490 ? 4 : 7)) break;
    const space = Math.min(size < 500 ? 82 : 110, 22 + [...p.label].length * 13);
    const offset = p.id === choice ? 28 : p.i === 1 ? 15 : 21;
    const sy = p.y >= 0 ? 1 : -1,
      sx = p.x >= 0 ? 1 : -1;
    let placed = false;
    for (const width of p.id === choice ? [space, Math.min(space, 64)] : [space]) {
      const dy = sy * (offset + 13),
        dx = sx * (offset + width / 2);
      for (const [u, v] of [
        [0, dy],
        [0, -dy],
        [dx, 0],
        [-dx, 0],
        [dx * 0.66, dy],
        [-dx * 0.66, -dy],
      ]) {
        const x = p.x + u,
          y = p.y + v;
        if (Math.abs(x) + width / 2 > size / 2 - 1 || Math.abs(y) + 14 > size / 2) continue;
        if (
          used.some(
            (c) =>
              Math.hypot(Math.max(0, Math.abs(x - c.x) - width / 2), Math.max(0, Math.abs(y - c.y) - 13)) <
              c.r + 3,
          )
        )
          continue;
        if (
          points.some((q) => {
            const t = labels.get(q.id);
            return (
              t && Math.abs(q.x + t.dx - x) < (width + t.width) / 2 + 5 && Math.abs(q.y + t.dy - y) < 31
            );
          })
        )
          continue;
        labels.set(p.id, { dx: u, dy: v, width });
        placed = true;
        break;
      }
      if (placed) break;
    }
  }
  return labels;
}

function Wheel({ marks, select, selected, identity }) {
  const ref = useRef<HTMLDivElement>(null),
    drag = useRef<any>(null),
    anim = useRef<any>(null);
  const initial = useDesk((s) => s.angle);
  const [theta, turn] = useState(initial);
  const reduced = useDesk((s) => s.simple) || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  function settle(next: number) {
    anim.current?.stop();
    useDesk.setState({ angle: next });
    if (reduced) turn(next);
    else
      anim.current = animate(theta, next, { type: "spring", stiffness: 270, damping: 29, onUpdate: turn });
  }
  function pos(e) {
    const b = ref.current!.getBoundingClientRect();
    return Math.atan2(e.clientY - b.top - b.height / 2, e.clientX - b.left - b.width / 2);
  }
  const slots = useMemo(
    () =>
      kinds.flatMap((kind, i) => {
        const group = marks.filter((m) => m.kind === kind);
        return group.map((m) => ({
          ...m,
          i,
          t:
            i < 2
              ? (tau * m.slot) / group.length + (i === 1 ? 0.5 : 0)
              : (i === 2 ? Math.PI : 0) + ((m.slot + 0.5) * Math.PI) / group.length,
        }));
      }),
    [marks],
  );
  const tick = slots.length ? tau / Math.max(8, slots.length) : tau / 12;
  const diameter = useDiameter(ref);
  const points = slots.map((m) => {
    const r = ([111, 179, 242, 242][m.i] * diameter) / 640;
    return { ...m, x: Math.cos(m.t + theta) * r, y: Math.sin(m.t + theta) * r };
  });
  const labels = placeLabels(points, diameter, selected?.id);
  return (
    <div className="wheel-wrap">
      <div
        className="wheel"
        ref={ref}
        tabIndex={0}
        aria-label="星仪，可用左右方向键轻拨"
        role="group"
        onKeyDown={(e) => {
          if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
            e.preventDefault();
            settle(theta + (e.key === "ArrowLeft" ? -tick : tick));
          }
        }}
        onPointerDown={(e) => {
          if ((e.target as Element).closest("button")) return;
          anim.current?.stop();
          drag.current = { t: pos(e), a: theta, v: 0 };
          ref.current!.setPointerCapture(e.pointerId);
        }}
        onPointerMove={(e) => {
          const d = drag.current;
          if (!d) return;
          const t = pos(e),
            v = Math.atan2(Math.sin(t - d.t), Math.cos(t - d.t));
          d.t = t;
          d.a += v;
          d.v = v;
          turn(d.a);
        }}
        onLostPointerCapture={() => {
          const d = drag.current;
          if (!d) return;
          drag.current = null;
          settle(Math.round((d.a + Math.min(0.4, Math.max(-0.4, d.v * 4))) / tick) * tick);
        }}
      >
        <Porcelain />
        <button
          className="nucleus"
          title={identity?.hint || "关于我与目标"}
          onClick={() => desk().go("memory", identity?.id, "identity")}
        >
          <Star />
          <span>我</span>
        </button>
        {points.map((m) => {
          const chosen = m.id === selected?.id;
          const label = labels.get(m.id);
          const Icon = glyphs[m.i];
          return (
            <button
              key={m.id}
              style={{ left: diameter / 2 + m.x, top: diameter / 2 + m.y, "--hue": colors[m.i] } as any}
              aria-label={m.label}
              className={"marker m" + m.i + (chosen ? " chosen" : "")}
              aria-pressed={chosen}
              title={m.label}
              onFocus={() => select(m)}
              onClick={() => select(m)}
              onDoubleClick={() => jump(m)}
            >
              <span
                className="bead"
                style={{
                  width: chosen ? 36 : m.i === 1 ? 9 + 6 * m.weight : 18 + 8 * m.weight,
                  height: chosen ? 36 : m.i === 1 ? 9 + 6 * m.weight : 18 + 8 * m.weight,
                }}
              >
                {chosen || m.i !== 1 ? <Icon size={chosen ? 18 : 13} /> : null}
              </span>
              {label && (
                <span
                  className="tag"
                  style={{ left: 22 + label.dx, top: 22 + label.dy, maxWidth: label.width }}
                >
                  {m.label}
                </span>
              )}
            </button>
          );
        })}
      </div>
      <div className="nudge">
        <button onClick={() => settle(theta - tick)} aria-label="逆时针">
          <ChevronLeft size={15} />
        </button>
        <span>轻拨星仪</span>
        <button onClick={() => settle(theta + tick)} aria-label="顺时针">
          <ChevronRight size={15} />
        </button>
      </div>
    </div>
  );
}
export const laneNames = {
  "rule-vault-sync": "Obsidian",
  "rule-notion-sync": "Notion",
  "rule-encrypted-backup": "加密备份",
};
export function bead(r) {
  return r.active_job_id
    ? "spin"
    : !r.credential_ready || r.last_status === "error" || r.conflict_count
      ? "warn"
      : r.last_status === "ok"
        ? "ok"
        : "";
}
export async function sync(rows) {
  const has = (k) => rows.some((r) => r.rule_id === k);
  if (!rows.length) {
    desk().go("sync");
    return;
  }
  const r = await change(
    "run_suite",
    {
      include_obsidian: has("rule-vault-sync"),
      include_notion: has("rule-notion-sync"),
      include_backup: has("rule-encrypted-backup"),
    },
    {},
    undefined,
    "已提交，请查看各项回执",
  );
  if (r && desk().place.space !== "sync") desk().go("sync");
  return r;
}
function Station() {
  const lanes = useRead("suite");
  const rows = lanes.data?.items || [];
  const active = rows.filter((r) => r.enabled);
  const conflicts = rows.reduce((n, r) => n + r.conflict_count, 0);
  return (
    <section className="station">
      <div className="row">
        <button className="tlink" onClick={() => desk().go("sync")}>
          同步与备份 <ArrowUpRight size={16} />
        </button>
        {conflicts ? (
          <button className="text mirror-alert" onClick={() => desk().go("sync", undefined, "clash")}>
            镜像分歧 {conflicts} <ArrowUpRight size={14} />
          </button>
        ) : (
          <div className="vent" />
        )}
      </div>
      <div className="lanes">
        {rows.map((r) => (
          <button
            className="lamp"
            key={r.rule_id}
            title={r.credential_ready ? (r.enabled ? "自动" : "手动") : "尚未授权"}
            onClick={() => desk().go("sync")}
          >
            <i className={bead(r)} />
            {laneNames[r.rule_id]}
          </button>
        ))}
      </div>
      <button className="key full" disabled={!rows.length} onClick={() => sync(active)}>
        <RefreshCw size={15} />
        {active.length === 3 ? "一键全同步" : active.length ? "同步已启用项" : "选择同步范围"}
      </button>
    </section>
  );
}
export function Home() {
  const [pick, set] = useState<Row>(),
    [view, mode] = useState("wheel");
  const res = useRead("orrery"),
    d = res.data;
  const marks = d?.marks || [];
  const selected =
    marks.find((m) => m.id === pick?.id) || marks.find((m) => m.id === d?.recent?.id) || marks[0];
  const recent = d?.recent_work ?? [];
  const at = recent.findIndex((r) => r.id === selected?.id);
  const next = (direction: number) =>
    set(recent[at === -1 ? 0 : (at + direction + recent.length) % recent.length]);
  const isProject = selected?.kind === "project";
  const project = useRead("project", { project_id: selected?.id }, {}, isProject && at < 0);
  const work =
    recent[at] ??
    (isProject &&
      project.data && {
        progress: project.data.progress_summary,
        next_action: project.data.plan_summary,
        updated_at: project.data.updated_at,
      });
  const memory = useRead("memory", { memory_id: selected?.id }, {}, selected?.kind === "memory");
  const info = selected?.kind === "memory" ? memory.data : null;
  return (
    <main className="home">
      <div className="stage">
        <div className="caption">
          <small>
            <span className="dot" /> DAYLIGHT · 01
          </small>
          <h1>昼光星仪</h1>
          <button className="text" onClick={() => mode(view === "wheel" ? "list" : "wheel")}>
            {view === "wheel" ? (
              <>
                <List size={15} />
                目录
              </>
            ) : (
              <>
                <Orbit size={15} />
                星仪
              </>
            )}
          </button>
        </div>
        <Result res={res}>
          {view === "wheel" ? (
            <Wheel marks={marks} selected={selected} select={set} identity={d?.identity || d?.goal} />
          ) : (
            <section className="index">
              {marks.length === 0 && <p>还没有物件，先记下一句话。</p>}
              {marks.map((m) => (
                <button key={m.id} className="line" onClick={() => jump(m)}>
                  <small>{kindNames[m.kind]}</small>
                  <b>{m.label}</b>
                  <ChevronRight size={16} />
                </button>
              ))}
            </section>
          )}
        </Result>
        {(d?.identity || d?.goal) && (
          <div className="north">
            {[d.identity, d.goal].map(
              (m, i) =>
                m && (
                  <button key={i} onClick={() => jump(m)} title={m.hint}>
                    <small>{i ? "目标" : "关于我"}</small>
                    <b>{m.label}</b>
                  </button>
                ),
            )}
          </div>
        )}
        <div className="legend">
          {kinds.map((k, i) => (
            <button key={k} onClick={() => desk().go(["project", "memory", "asset", "person"][i])}>
              <i style={{ background: colors[i] }} />
              {kindNames[k]}
            </button>
          ))}
        </div>
      </div>
      <div className="rail">
        <article className="slip">
          <div className="row recent-head">
            <small>
              {at >= 0 ? "最近工作" : selected ? kindNames[selected.kind] + "读签" : "第一张读签"}
            </small>
            {at >= 0 && recent.length > 1 ? (
              <div className="recent-choice">
                <button
                  aria-label="上一个项目"
                  title={recent[(at - 1 + recent.length) % recent.length].label}
                  onClick={() => next(-1)}
                >
                  <ChevronLeft size={15} />
                </button>
                <span>
                  {at + 1} / {recent.length}
                </span>
                <button
                  aria-label="下一个项目"
                  title={recent[(at + 1) % recent.length].label}
                  onClick={() => next(1)}
                >
                  <ChevronRight size={15} />
                </button>
              </div>
            ) : at < 0 && recent.length ? (
              <button className="text" onClick={() => next(1)}>
                回到最近工作
              </button>
            ) : (
              <div className="punched" />
            )}
          </div>
          <div className="slip-body" key={selected?.id} aria-live="polite">
            <h2 title={selected?.label}>{selected?.label || "从你自己开始"}</h2>
            {isProject ? (
              <div className="work-note">
                <small>上次进展{work?.updated_at && <span>{time(work.updated_at)}</span>}</small>
                <p title={work?.progress}>
                  {work
                    ? work.progress || "还没写下进展"
                    : project.isError
                      ? "读取失败，请打开项目核对"
                      : "正在读取…"}
                </p>
                <small>下一步</small>
                <p title={work?.next_action}>{work ? work.next_action || "写下接下来要做的事" : "—"}</p>
              </div>
            ) : (
              <>
                <p>
                  {!selected
                    ? "写下一件最近想做的事。确认后，它会留在星仪中心。"
                    : selected.kind.endsWith("group")
                      ? "这一组收着 " +
                        selected.n +
                        (selected.kind === "people_group" ? " 位联系人" : " 件标本") +
                        "。"
                      : info?.content || "翻开档案，接着记录你的进展。"}
                </p>
                {info?.updated_at && <small>更新于 {time(info.updated_at)}</small>}
              </>
            )}
          </div>
          <div className="actions slip-actions">
            {isProject && (
              <button className="key" onClick={() => desk().go("project", selected.id, "progress")}>
                <NotebookPen size={15} /> 续写进展
              </button>
            )}
            <button
              className="key blue full"
              onClick={() => (selected ? jump(selected) : desk().modal("goal"))}
            >
              {selected ? "打开" + kindNames[selected.kind] : "记下第一个目标"}
              <ArrowRight size={16} />
            </button>
          </div>
        </article>
        <div className="pending">
          <button onClick={() => desk().go("memory", undefined, "verify")}>
            待核实 <b>{d?.unverified ?? "·"}</b>
          </button>
          <button onClick={() => desk().go("memory", undefined, "review")}>
            修改审批 <b>{d?.approvals ?? "·"}</b>
          </button>
          <button onClick={() => desk().go("knowledge", undefined, "clash")}>
            知识分歧 <b>{d?.conflicts ?? "·"}</b>
          </button>
        </div>
        <Station />
      </div>
    </main>
  );
}
