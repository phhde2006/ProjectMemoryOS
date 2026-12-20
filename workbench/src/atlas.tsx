import { useState } from "react";
import { ArrowRight, NotebookPen, BookOpenCheck, ChevronRight } from "lucide-react";
import { useRead, useDesk, usePages, desk, jump, change, protect, useDelay, time } from "./bridge";
import {
  Result,
  Head,
  Form,
  InlineEdit,
  Filter,
  More,
  Detail,
  Tabs,
  Add,
  Source,
  Hits,
  colors,
  relations,
  type Field,
} from "./ui";
import { History } from "./records";
const stages = [
  "读入原稿",
  "检查敏感内容",
  "登记出处",
  "提取要点",
  "写入笔记",
  "关联知识",
  "核对分歧",
  "候选记忆",
  "写入笔记库",
];
const labels = {
  waiting: "等待",
  running: "进行中",
  done: "完成",
  skipped: "跳过",
  blocked: "已拦截",
  failed: "中断",
  warning: "本机提取",
};
const writing: Field[] = [
  ["title", "标题", "text", true],
  ["content", "正文", "area", true],
  ["source_citations", "出处，用逗号分开", "tags", true],
];
function Wiki() {
  const inbox = usePages("inbox"),
    archive = usePages("materials");
  const jobs = usePages("jobs", { job_type: "wiki_ingest", limit: 8 });
  const [job, set] = useState(""),
    [ai, online] = useState(false);
  const id = job || jobs.items[0]?.id;
  const run = useRead("wiki_run", { job_id: id }, {}, !!id);
  async function start(b) {
    const r = await change(
      "run_wiki",
      { ...b, use_ai: ai, extract_memories: ai },
      {},
      undefined,
      "手稿已入槽",
    );
    if (r) set(r.job_id);
    return r;
  }
  return (
    <div className="split">
      <section className="paper">
        <div className="row">
          <h3>收件箱 · {inbox.total ?? "—"}</h3>
          <label>
            <input type="checkbox" checked={ai} onChange={(e) => online(e.target.checked)} /> 使用外部 AI
            整理并提议记忆
          </label>
        </div>
        <Result res={inbox} hint="收件箱里暂时没有新材料。可将剪藏放入 00-Inbox。">
          {inbox.items.map((m) => (
            <button className="line" key={m.id} onClick={() => start({ inbox_id: m.id })}>
              <b>{m.title}</b>
              <small>放入显影槽</small>
              <ArrowRight size={16} />
            </button>
          ))}
        </Result>
        <More res={inbox} />
        <Form
          fields={[
            ["title", "手稿标题", "text", true],
            ["text", "也可以贴一段原文", "area", true],
          ]}
          submit={ai ? "核对并交给 AI" : "在本机整理"}
          onSave={start}
        />
        <h4>已经整理的材料</h4>
        {archive.items.map((m) => (
          <button key={m.id} className="line" onClick={() => desk().go("source", m.id)}>
            <b>{m.title}</b>
            <small>{time(m.updated_at)}</small>
          </button>
        ))}
        <More res={archive} />
      </section>
      <section className="paper side">
        <small>LLM WIKI / 09</small>
        <h2>显影槽</h2>
        {id && (
          <select onChange={(e) => set(e.target.value)} value={id}>
            {jobs.items.map((j) => (
              <option key={j.id} value={j.id}>
                {time(j.updated_at)} · {j.message}
              </option>
            ))}
          </select>
        )}
        <div className="steps">
          {stages.map((s, i) => {
            const step = run.data?.stages[i];
            return (
              <div key={s} className={step?.state || ""}>
                <span>0{i + 1}</span>
                <b>{s}</b>
                <small>{step ? labels[step.state] : "—"}</small>
              </div>
            );
          })}
        </div>
        {run.data?.knowledge_id && (
          <button className="key full blue" onClick={() => desk().go("knowledge", run.data.knowledge_id)}>
            读整理好的笔记
          </button>
        )}
        {run.data?.candidate_memory_ids.map((k) => (
          <button className="line" key={k} onClick={() => desk().go("memory", k)}>
            核对候选记忆
          </button>
        ))}
        {run.data?.status === "failed" && (
          <button className="text" onClick={() => desk().go("ops", undefined, "jobs")}>
            查看任务记录
          </button>
        )}
      </section>
    </div>
  );
}
function Network() {
  const [center, focus] = useState<any>(),
    [type, pick] = useState(""),
    [edge, inspect] = useState<any>();
  const graph = useRead(
    "graph",
    {},
    {
      max_nodes: 64,
      center_id: center?.entity_id,
      center_kind: center?.kind,
      relation_types: type ? [type] : undefined,
      include_sources: true,
    },
  );
  const d = graph.data,
    nodes = d?.nodes || [],
    edges = d?.edges || [];
  const coords = new Map<string, number[]>();
  nodes.forEach((n, i) => {
    const a = i * 2.39996,
      r = i === 0 ? 0 : 36 + Math.sqrt(i / Math.max(nodes.length - 1, 1)) * 180;
    coords.set(n.id, [390 + 1.35 * r * Math.cos(a), 260 + r * Math.sin(a)]);
  });
  const first = nodes[0];
  return (
    <div className="split network">
      <section className="graph">
        <div className="row">
          <select
            aria-label="关系类型"
            value={type}
            onChange={(e) => {
              pick(e.target.value);
              inspect(null);
            }}
          >
            <option value="">全部有据关系</option>
            {Object.entries(relations).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
          <button
            className="text"
            onClick={() => {
              focus(undefined);
              inspect(null);
            }}
          >
            回到全景
          </button>
        </div>
        <Result res={graph} hint="先整理一份材料。">
          {!nodes.length ? (
            <p>还没有星轨，先在手稿桌整理一份材料。</p>
          ) : (
            <svg viewBox="0 0 780 520" aria-label="知识星轨">
              {[70, 131, 185, 228].map((r) => (
                <ellipse key={r} cx="390" cy="260" rx={r * 1.35} ry={r} stroke="#d3dbe4" fill="none" />
              ))}
              {edges.map((e) => {
                const [a, b] = coords.get(e.source_id)!,
                  [x, y] = coords.get(e.target_id)!;
                const path =
                  "M" +
                  a +
                  " " +
                  b +
                  " Q" +
                  ((a + x) / 2 + (y - b) * 0.12) +
                  " " +
                  ((b + y) / 2 + (a - x) * 0.12) +
                  " " +
                  x +
                  " " +
                  y;
                return (
                  <g key={e.id} onClick={() => inspect(e)}>
                    <path
                      d={path}
                      fill="none"
                      stroke={
                        e.relation_type === "CONTRADICTS"
                          ? colors[1]
                          : e.id === edge?.id
                            ? colors[0]
                            : "#94a8c2"
                      }
                      strokeDasharray={e.origin === "projection" ? "4 4" : ""}
                      strokeWidth={e.id === edge?.id ? 3 : 1.4}
                    />
                    <path d={path} stroke="transparent" fill="none" strokeWidth="10" />
                  </g>
                );
              })}
              {nodes.map((n, i) => {
                const [x, y] = coords.get(n.id)!;
                return (
                  <g
                    key={n.id}
                    transform={"translate(" + x + " " + y + ")"}
                    onClick={() => {
                      focus(n);
                      inspect(null);
                    }}
                  >
                    <title>{n.label}</title>
                    <circle
                      r={i === 0 ? 24 : Math.min(17, 8 + n.degree)}
                      fill={
                        colors[
                          n.conflict_ids.length
                            ? 1
                            : n.kind === "knowledge"
                              ? 0
                              : n.kind === "source"
                                ? 2
                                : 3
                        ]
                      }
                      stroke="white"
                      strokeWidth="4"
                    />
                    {(i < 15 || n.conflict_ids.length > 0) && (
                      <text textAnchor="middle" y={i === 0 ? 44 : 30}>
                        {n.label.slice(0, 10)}
                      </text>
                    )}
                  </g>
                );
              })}
            </svg>
          )}
        </Result>
        <small>
          {nodes.length} 个节点 · {edges.length} 条有据关系 · {d?.missing_evidence_count || 0} 条待补依据{" "}
          {d?.truncated && " · 已收起远处节点"}
        </small>
      </section>
      <section className="paper side">
        {edge ? (
          <>
            <small>
              {relations[edge.relation_type]} · {edge.origin === "record" ? "原始关系" : "由档案关联"}
            </small>
            <h3>
              {nodes.find((n) => n.id === edge.source_id)?.label} →{" "}
              {nodes.find((n) => n.id === edge.target_id)?.label}
            </h3>
            <blockquote>{edge.evidence}</blockquote>
          </>
        ) : (
          <>
            <small>当前焦点</small>
            <h2>{first?.label || "等第一份笔记"}</h2>
            {first && (
              <button className="key blue" onClick={() => jump(first)}>
                翻开档案
              </button>
            )}
          </>
        )}
        <h4>查看依据</h4>
        {edges.map((e) => (
          <button className="line" key={e.id} onClick={() => inspect(e)}>
            <small>{relations[e.relation_type]}</small>
            <b>{e.evidence}</b>
          </button>
        ))}
        <h4>星轨目录</h4>
        {nodes.map((n) => (
          <button className="line" key={n.id} onClick={() => jump(n)}>
            {n.label}
            <ChevronRight size={14} />
          </button>
        ))}
      </section>
    </div>
  );
}
function Article({ id }) {
  const path = { knowledge_id: id },
    read = useRead("article", path),
    p = read.data;
  const [link, form] = useState(false);
  const notes = usePages("articles", {}, {}, link);
  return (
    <Detail wide>
      <Result res={read}>
        {p && (
          <>
            <small>
              {p.knowledge_type} · 第 {p.rev} 版
            </small>
            <h2>{p.title}</h2>
            <p>{p.content}</p>
            {p.facts.length > 0 && (
              <>
                <h4>原始事实</h4>
                <p>{p.facts.join("\n")}</p>
              </>
            )}
            {p.inferred_notes.length > 0 && (
              <>
                <h4>推断，待核对</h4>
                <p>{p.inferred_notes.join("\n")}</p>
              </>
            )}
            <h4>出处</h4>
            {p.sources.map((s, i) => (
              <Source key={i} value={s} />
            ))}
            <p>{p.source_citations.join("\n")}</p>
            <div className="actions">
              <InlineEdit
                fields={[...writing, ["reason", "修改理由", "text", true]]}
                initial={p}
                revision={p.rev}
                onSave={(b, r) => change("edit_article", b, path, r)}
              />
              <button className="key" onClick={() => (link ? protect(() => form(false)) : form(true))}>
                连到另一份笔记
              </button>
            </div>
            {link && (
              <>
                <Form
                  fields={[
                    [
                      "target_knowledge_id",
                      "目标",
                      Object.fromEntries(
                        notes.items.filter((m) => m.id !== id).map((m) => [m.id, m.label]),
                      ),
                      true,
                    ],
                    ["relation_type", "关系", relations, true],
                    ["evidence", "具体依据，至少四个字", "area", true],
                  ]}
                  onSave={(b) => change("link", { ...b, source_knowledge_id: id })}
                  afterSave={() => form(false)}
                />
                <More res={notes} />
              </>
            )}
            {p.relations.map((r) => (
              <blockquote key={r.id}>
                {relations[r.relation_type]} · {r.evidence}
              </blockquote>
            ))}
            <History item={p} kind="article" />
          </>
        )}
      </Result>
    </Detail>
  );
}
function Clashes() {
  const res = usePages("conflicts");
  return (
    <section className="paper">
      <Result res={res} hint="没有待裁决的分歧。">
        {res.items.map((c) => (
          <details key={c.id}>
            <summary>{c.summary}</summary>
            <Hits items={[c.a, c.b]} />
            <blockquote>{c.evidence}</blockquote>
            <Form
              fields={[
                ["resolution_note", "你的判断", "area", true],
                ["status", "结论", { resolved: "已解决", dismissed: "不构成分歧" }],
              ]}
              onSave={(b) =>
                change("resolve", { ...b, a_rev: c.a_rev, b_rev: c.b_rev }, { conflict_id: c.id }, c.rev)
              }
            />
          </details>
        ))}
      </Result>
      <More res={res} />
    </section>
  );
}
export function Atlas() {
  const { id, space, tab } = useDesk((s) => s.place);
  const [mode, pick] = useState(tab || "graph"),
    [q, set] = useState(""),
    [add, form] = useState(false);
  const res = usePages("articles", { query: useDelay(q) || undefined }, {}, mode === "list");
  const src = useRead("material", { source_id: id }, {}, space === "source");
  return (
    <main>
      <Head title="折光星轨" kicker="05 / 知识与手稿">
        <Add onClick={() => form(true)}>写笔记</Add>
      </Head>
      <Tabs
        items={{ graph: "星轨", list: "笔记目录", inbox: "手稿桌", clash: "分歧" }}
        value={mode}
        set={pick}
      />
      {mode === "graph" ? (
        <Network />
      ) : mode === "clash" ? (
        <Clashes />
      ) : mode === "inbox" ? (
        <Wiki />
      ) : (
        <section className="paper">
          <Filter value={q} set={set} placeholder="查找笔记" />
          <Result res={res}>
            <Hits items={res.items} />
          </Result>
          <More res={res} />
        </section>
      )}
      {id &&
        (space === "source" ? (
          <Detail>
            <h2>原始材料</h2>
            <Result res={src}>
              <Source value={src.data} />
            </Result>
          </Detail>
        ) : (
          <Article key={id} id={id} />
        ))}
      {add && (
        <Detail close={() => form(false)}>
          <h2>写一份有出处的笔记</h2>
          <Form
            fields={writing}
            onSave={(b, key) => change("write_article", b, {}, undefined, "已保存笔记", key)}
            afterSave={(r) => {
              form(false);
              desk().go("knowledge", r.id);
            }}
          />
        </Detail>
      )}
    </main>
  );
}
