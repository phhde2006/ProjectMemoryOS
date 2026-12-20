import { useEffect, useState } from "react";
import { Stamp, Archive, ArrowRight, ChevronRight, RotateCw, NotebookPen, Check } from "lucide-react";
import {
  desk,
  useDesk,
  useRead,
  usePages,
  change,
  jump,
  useDelay,
  date,
  time,
  call,
  say,
  type Row,
} from "./bridge";
import {
  Head,
  Result,
  More,
  Filter,
  Tabs,
  Form,
  InlineEdit,
  Hits,
  Source,
  Detail,
  Add,
  type Field,
  grades,
  colors,
  relationships,
  categories,
  statuses,
  mirrors,
} from "./ui";
const projectStates = {
  active: "进行中",
  paused: "暂停",
  completed: "已完成",
  archived: "已归档",
  deprecated: "停用",
};
const projectFields: Field[] = [
  ["name", "项目名", "text", true],
  ["description", "简介", "area"],
  ["project_type", "类型"],
  ["status", "进度", projectStates],
  ["tech_stack", "技术与工具，用逗号隔开", "tags"],
];
const memoryFields: Field[] = [
  ["category", "归在哪一类", categories, true],
  ["title", "标题"],
  ["content", "想记住的话", "area", true],
  ["tags", "标签，用逗号隔开", "tags"],
];
const personFields: Field[] = [
  ["name", "姓名", "text", true],
  ["nickname", "怎么称呼"],
  ["relationship_type", "关系", relationships],
  ["closeness", "亲密度 · 5 最近", "number", true],
  ["organization", "单位或学校"],
  ["role", "角色"],
  ["how_met", "怎么认识的"],
  ["birthday", "生日 · 月-日"],
  ["likes", "喜欢什么"],
  ["dislikes", "需要避开"],
  ["work_preferences", "合作偏好"],
  ["communication_style", "沟通习惯"],
  ["notes", "我想记住的", "area"],
];
const reason: Field = ["reason", "这次为什么改", "text", true];
export function Compose({ kind }) {
  const mem = ["memory", "goal"].includes(kind);
  const proj = kind === "project";
  return (
    <Detail>
      <small>写入本机</small>
      <h2>{proj ? "新建项目" : mem ? "记下一句话" : "新建名片"}</h2>
      {mem && <p>先存成待确认的记录，核对后可以亲自盖印。</p>}
      <Form
        fields={proj ? projectFields : mem ? memoryFields : [...personFields, ["contact_info", "联系方式"]]}
        initial={
          mem
            ? { category: kind === "goal" ? "goals" : "experiences" }
            : proj
              ? {}
              : { closeness: 3, relationship_type: "friend" }
        }
        onSave={async (b) => {
          const r = await change(proj ? "create_project" : mem ? "add_memory" : "add_person", b);
          if (r) desk().go(mem ? "memory" : kind, r.id);
        }}
      />
    </Detail>
  );
}
export function Projects() {
  const { id } = useDesk((s) => s.place);
  const [q, set] = useState(""),
    [status, pick] = useState("");
  const res = usePages("projects", { q: useDelay(q) || undefined, status: status || undefined });
  const read = useRead("project", { project_id: id }, {}, !!id),
    p = read.data;
  return (
    <main>
      <Head title="项目册" kicker="02 / 工作记录">
        <Filter value={q} set={set} />
        <Add onClick={() => desk().modal("project")}>新建项目</Add>
      </Head>
      <Tabs items={{ "": "全部", ...projectStates }} value={status} set={pick} />
      <section className="folders">
        <Result res={res} hint="还没有匹配的项目">
          <>
            {res.items.map((r, i) => (
              <button
                key={r.id}
                onClick={() => jump(r)}
                className="folder"
                style={{ "--hue": colors[i % 4] } as any}
              >
                <small>PROJECT / {String(i + 1).padStart(2, "0")}</small>
                <h3>{r.label}</h3>
                <p>{r.hint && r.hint !== "项目" ? r.hint : "查看档案与关联标本"}</p>
                <ArrowRight size={16} />
              </button>
            ))}
          </>
        </Result>
      </section>
      <More res={res} />
      {id && (
        <Detail>
          <Result res={read}>
            {p && (
              <>
                <small>
                  {statuses[p.status]} · {mirrors[p.mirror]}
                </small>
                <h2>{p.name}</h2>
                <p>{p.description}</p>
                {(
                  ["goals", "plan_summary", "progress_summary", "technical_notes", "retrospective"] as const
                ).map(
                  (k, i) =>
                    p[k] && (
                      <section key={k}>
                        <h4>{["目标", "计划", "进展", "技术笔记", "复盘"][i]}</h4>
                        <p>{p[k]}</p>
                      </section>
                    ),
                )}
                <InlineEdit
                  fields={[
                    ...projectFields,
                    ["goals", "目标", "area"],
                    ["plan_summary", "计划", "area"],
                    ["progress_summary", "进展", "area"],
                    ["technical_notes", "技术笔记", "area"],
                    ["retrospective", "复盘", "area"],
                  ]}
                  initial={p}
                  revision={p.rev}
                  onSave={(b, rev) => change("edit_project", b, { project_id: id }, rev)}
                />
                <h4>在这里用过</h4>
                <Hits items={p.related} />
                <button className="text" onClick={() => desk().go("asset", undefined, "project", [id])}>
                  查看项目标本 <ArrowRight size={15} />
                </button>
              </>
            )}
          </Result>
        </Detail>
      )}
    </main>
  );
}
function Approvals() {
  const res = usePages("approvals");
  const [id, pick] = useState("");
  const read = useRead("approval", { approval_id: id }, {}, !!id),
    r = read.data;
  async function decide(decision) {
    if (await change("decide", { decision }, { approval_id: id }, r.rev, "已记录你的决定")) pick("");
  }
  return (
    <section className="paper">
      <Result res={res} hint="没有待你确认的改动">
        {res.items.map((a) => (
          <button className="line" key={a.id} onClick={() => pick(a.id)}>
            <b>{a.summary}</b>
            <small>{time(a.created_at)}</small>
            <ChevronRight />
          </button>
        ))}
      </Result>
      <More res={res} />
      {id && (
        <Detail close={() => pick("")}>
          <Result res={read}>
            {r && (
              <>
                <small>{r.requested_by} · 提议修改</small>
                <h2>{r.summary}</h2>
                {r.changes.map((f) => (
                  <blockquote key={f.field}>
                    <small>{f.field} · 原文</small>
                    <p>{f.before}</p>
                    <small>改为</small>
                    <p>{f.after}</p>
                  </blockquote>
                ))}
                <Source value={r.source} />
                {!r.can_approve && <p>原文有更新或操作需要在原生界面核对。</p>}
                <div className="actions">
                  <button className="key" onClick={() => decide("rejected")}>
                    保留原文
                  </button>
                  <button
                    className="key blue"
                    disabled={!r.can_approve || !r.changes.length}
                    onClick={() => decide("approved")}
                  >
                    同意这次修改
                  </button>
                </div>
              </>
            )}
          </Result>
        </Detail>
      )}
    </section>
  );
}
export function History({ item, kind }) {
  const [v, set] = useState(0),
    path = { [kind + "_id"]: item.id };
  const res = useRead(kind + "_revision", { ...path, number: v }, {}, !!v);
  return (
    <>
      <h4>修订记录</h4>
      <div className="ruler">
        {item.revisions.map((r) => (
          <button className="key" key={r.number} title={r.reason} onClick={() => set(r.number)}>
            V{r.number}
          </button>
        ))}
      </div>
      {v > 0 && (
        <Result res={res}>
          {res.data && (
            <blockquote>
              <small>
                {res.data.revision.reason} · {time(res.data.revision.at)}
              </small>
              <p>{res.data.content}</p>
              {v !== item.rev && (
                <button
                  className="key"
                  onClick={async () => {
                    if (
                      await change(
                        "rollback_" + kind,
                        { target_revision: v, reason: "恢复第 " + v + " 版" },
                        path,
                        item.rev,
                      )
                    )
                      set(0);
                  }}
                >
                  恢复这一版
                </button>
              )}
            </blockquote>
          )}
        </Result>
      )}
    </>
  );
}
function MemoryFile({ id }) {
  const path = { memory_id: id },
    res = useRead("memory", path),
    m = res.data;
  const [stamp, set] = useState(false);
  const [merge, toggle] = useState(false),
    [text, search] = useState("");
  const others = usePages(
    "memories",
    { query: useDelay(text) || undefined, verification_status: m?.verification_status },
    {},
    merge,
  );
  async function confirm() {
    const r = await change(
      "confirm_memory",
      { reason: "本人逐条核对原文", intent: "confirm_this_memory" },
      path,
      m.rev,
      "已盖印 · 这是你确认过的记忆",
    );
    if (r?.grade === "A") {
      set(true);
      setTimeout(() => set(false), 800);
    }
  }
  return (
    <Detail>
      <Result res={res}>
        {m && (
          <>
            <div className={"folio grade" + m.verification_grade + (stamp ? " stamped" : "")}>
              <div className="seal">
                {m.verification_grade}
                {stamp &&
                  Array.from({ length: 12 }, (_, i) => (
                    <i key={i} style={{ "--a": i * 30 + "deg", background: colors[i % 4] } as any} />
                  ))}
              </div>
              <small>
                {grades[m.verification_grade]} · {categories[m.category]}
              </small>
              <h2>{m.title}</h2>
              <p>{m.content}</p>
            </div>
            <Source value={m.source} />
            {m.verification_grade !== "A" && m.expiration_status === "active" && (
              <button className="key blue full" onClick={confirm}>
                <Stamp size={18} />
                我确认这句话 · 盖为 A 级
              </button>
            )}
            <h4>{m.verification_grade === "A" ? "已确认的内容，改动需要再次审批" : "整理记忆"}</h4>
            <div className="actions">
              <InlineEdit
                fields={
                  m.verification_grade === "A"
                    ? [...memoryFields.slice(0, 3), reason]
                    : [...memoryFields, reason]
                }
                revision={m.rev}
                initial={m}
                onSave={(b, rev) => change("edit_memory", b, path, rev)}
              />
              {m.expiration_status === "active" && (
                <button
                  className="key"
                  onClick={async () => {
                    if (
                      await change("retire_memory", { mode: "archived", reason: "手动归档" }, path, m.rev)
                    )
                      desk().back();
                  }}
                >
                  <Archive size={14} />
                  归档
                </button>
              )}
              {m.verification_grade !== "A" && (
                <button className="key" onClick={() => toggle(!merge)}>
                  合并同级记录
                </button>
              )}
            </div>
            {merge && (
              <>
                <Filter value={text} set={search} />
                {others.items
                  .filter((o) => o.id !== id)
                  .map((o) => (
                    <button
                      key={o.id}
                      className="line"
                      onClick={async () => {
                        if (
                          await change(
                            "merge",
                            {
                              primary_id: id,
                              duplicates: [{ id: o.id, rev: o.rev }],
                              reason: "合并重复记录",
                            },
                            {},
                            m.rev,
                          )
                        )
                          toggle(false);
                      }}
                    >
                      {o.title} <small>合入本条</small>
                    </button>
                  ))}
                <More res={others} />
              </>
            )}
            <History kind="memory" item={m} />
            <Hits items={[...m.related, ...m.impacted]} />
          </>
        )}
      </Result>
    </Detail>
  );
}
function Reports() {
  const res = usePages("reports");
  return (
    <section className="paper">
      <div className="actions">
        {["daily", "weekly"].map((k, i) => (
          <button key={k} className="key" onClick={() => change(k, {}, {}, undefined, "本机复盘已整理")}>
            {i ? "整理近七天" : "整理今天"}
          </button>
        ))}
      </div>
      <Result res={res} hint="还没有复盘记录">
        {res.items.map((r) => (
          <details key={r.id}>
            <summary>{r.title}</summary>
            <p>{r.summary}</p>
          </details>
        ))}
      </Result>
      <More res={res} />
    </section>
  );
}
export function Memories() {
  const place = useDesk((s) => s.place);
  const [q, set] = useState(""),
    [tab, pick] = useState(place.tab || "");
  const list = tab !== "review" && tab !== "reports";
  const res = usePages(
    "memories",
    {
      query: useDelay(q) || undefined,
      category: tab in categories ? tab : undefined,
      include_inactive: tab === "all",
    },
    {},
    list,
  );
  return (
    <main>
      <Head title="记忆显影" kicker="03 / 个人档案">
        <Filter value={q} set={set} />
        <Add onClick={() => desk().modal("memory")}>记一笔</Add>
      </Head>
      <Tabs
        items={{ "": "最近", ...categories, review: "待确认", reports: "复盘", all: "含归档" }}
        value={tab}
        set={pick}
      />
      {list ? (
        <>
          <section className="folders">
            <Result res={res} hint="还没有这类记忆，写下你想记住的话。">
              {res.items.map((m) => (
                <button className={"folio grade" + m.verification_grade} key={m.id} onClick={() => desk().go("memory", m.id)}>
                  <div className="seal">{m.verification_grade}</div>
                  <small>
                    {categories[m.category]} ·{" "}
                    {m.expiration_status === "active"
                      ? grades[m.verification_grade]
                      : statuses[m.expiration_status]}
                  </small>
                  <h3>{m.title}</h3>
                  <small>{date(m.updated_at)}</small>
                </button>
              ))}
            </Result>
          </section>
          <More res={res} />
        </>
      ) : tab === "review" ? (
        <Approvals />
      ) : (
        <Reports />
      )}
      {place.id && <MemoryFile key={place.id} id={place.id} />}
    </main>
  );
}
const meeting: Field[] = [
  ["interaction_date", "哪一天", "date", true],
  ["channel", "通过什么方式"],
  ["summary", "聊了些什么", "area", true],
  ["follow_up", "下次别忘了"],
];
function Card({ id }) {
  const path = { person_id: id };
  const res = useRead("person", path),
    p = res.data;
  const [flip, turn] = useState(false),
    [contact, show] = useState(""),
    [add, create] = useState(false);
  const log = usePages("interactions", { include_archived: true }, path, flip);
  useEffect(() => {
    const t = setTimeout(() => show(""), 30000);
    const clear = () => show("");
    window.addEventListener("blur", clear);
    return () => {
      clearTimeout(t);
      window.removeEventListener("blur", clear);
    };
  }, [contact]);
  return (
    <Result res={res}>
      {p && (
        <>
          <div className={"rolodex " + (flip ? "reverse" : "")} key={String(flip)}>
            <div className="row">
              <small>
                {relationships[p.relationship_type]} · {p.closeness} / 5
              </small>
              <button className="text" onClick={() => turn(!flip)}>
                <RotateCw size={15} />
                {flip ? "看正面" : "翻到背面"}
              </button>
            </div>
            <h2>{p.display_name}</h2>
            <p>
              {p.organization} {p.role}
            </p>
            {flip ? (
              <>
                {personFields.slice(6).map(
                  ([k, label]) =>
                    p.profile[k] && (
                      <div key={k}>
                        <small>{label}</small>
                        <p>{p.profile[k]}</p>
                      </div>
                    ),
                )}
                {p.contact_hidden && (
                  <button
                    className="text"
                    onClick={async () => {
                      try {
                        show(contact ? "" : (await call("contact", { path })).contact_info);
                      } catch (e) {
                        say((e as Error).message);
                      }
                    }}
                  >
                    {contact || "查看联系方式 · 30 秒"}
                  </button>
                )}
              </>
            ) : (
              <>
                <p>{p.profile.how_met || p.profile.notes}</p>
                <small>最近联系 · {p.last_contact_date || "还没记过"}</small>
              </>
            )}
          </div>
          <div className="actions">
            <InlineEdit
              initial={p.profile}
              fields={personFields}
              label="编辑名片"
              revision={p.rev}
              onSave={(b, rev) => change("edit_person", b, path, rev)}
            />
            <button
              className="key"
              onClick={() => change("archive_person", { archived: p.status === "active" }, path, p.rev)}
            >
              {p.status === "active" ? "归档" : "恢复"}
            </button>
          </div>
          {flip && (
            <>
              <div className="row">
                <h4>互动手账</h4>
                {p.status === "active" && <Add onClick={() => create(true)}>记一次</Add>}
              </div>
              {add && (
                <Form
                  fields={meeting}
                  cancel={() => create(false)}
                  initial={{ interaction_date: new Date().toLocaleDateString("sv-SE") }}
                  onSave={async (b) => {
                    if (await change("add_interaction", b, path, p.rev)) create(false);
                  }}
                />
              )}
              {log.items.map((i) => (
                <blockquote key={i.id}>
                  <small>
                    {i.interaction_date} · {i.channel}
                  </small>
                  <p>{i.summary}</p>
                  <p>{i.follow_up}</p>
                  <div className="actions">
                    {!i.archived && (
                      <InlineEdit
                        initial={i}
                        fields={meeting}
                        revision={i.rev}
                        onSave={(b, rev) =>
                          change("edit_interaction", b, { ...path, interaction_id: i.id }, rev)
                        }
                      />
                    )}
                    <button
                      className="text"
                      onClick={() =>
                        change(
                          "archive_interaction",
                          { archived: !i.archived },
                          { ...path, interaction_id: i.id },
                          i.rev,
                        )
                      }
                    >
                      {i.archived ? "恢复" : "归档"}
                    </button>
                  </div>
                </blockquote>
              ))}
              <More res={log} />
            </>
          )}
        </>
      )}
    </Result>
  );
}
export function People() {
  const { id, filters } = useDesk((s) => s.place);
  const [q, set] = useState(""),
    [mode, pick] = useState("ring"),
    [current, choose] = useState(id),
    [types, filter] = useState(filters);
  const res = usePages("people", {
    q: useDelay(q) || undefined,
    relationship_type: types,
    include_archived: mode === "list",
  });
  useEffect(() => choose(id), [id]);
  const key = current || res.items[0]?.id;
  const occupied: number[][] = [];
  return (
    <main>
      <Head title="关系罗盘" kicker="06 / 朋友与合作者">
        <Filter value={q} set={set} placeholder="称呼、单位或角色" />
        <Add onClick={() => desk().modal("person")}>新建名片</Add>
      </Head>
      <div className="row">
        <Tabs items={{ ring: "按亲密度", group: "按圈子", list: "名册与归档" }} value={mode} set={pick} />
        <select
          aria-label="关系"
          value={types?.[0] || ""}
          onChange={(e) => filter(e.target.value ? [e.target.value] : undefined)}
        >
          <option value="">所有关系</option>
          {Object.entries(relationships).map(([k, v]) => (
            <option value={k} key={k}>
              {v}
            </option>
          ))}
        </select>
      </div>
      <div className="split">
        <div>
          <Result res={res} hint="从一张新名片开始。">
            {mode !== "list" && (
              <div className="compass">
                <strong>我</strong>
                {[24, 40, 56, 72, 88].map((r) => (
                  <i key={r} style={{ width: r + "%" }} />
                ))}
                {res.items.map((p, i) => {
                  const r = 44 - (p.closeness - 1) * 8,
                    group = Object.keys(relationships).indexOf(p.relationship_type);
                  let a = mode === "group" ? (group * Math.PI) / 4 - 1.57 : i * 2.4 - 1.57,
                    x = 0,
                    y = 0;
                  for (let n = 0; n < 60; n++) {
                    x = 50 + r * Math.cos(a);
                    y = 50 + r * Math.sin(a);
                    if (occupied.every(([xx, yy]) => Math.hypot(x - xx, y - yy) > 9)) break;
                    if (n === 59) return null;
                    a += 0.17;
                  }
                  occupied.push([x, y]);
                  return (
                    <button
                      key={p.id}
                      title={p.display_name}
                      aria-pressed={key === p.id}
                      style={{ left: x + "%", top: y + "%" }}
                      onClick={() => choose(p.id)}
                    >
                      {p.display_name.slice(0, 2)}
                    </button>
                  );
                })}
              </div>
            )}
            {res.items.map((p) => (
              <button className="line" key={p.id} onClick={() => choose(p.id)}>
                <b>{p.display_name}</b>
                {p.status === "archived" ? "已归档" : relationships[p.relationship_type]}
                <small>{p.closeness} / 5</small>
              </button>
            ))}
          </Result>
          <More res={res} />
        </div>
        <div className="paper side">
          {key ? <Card key={key} id={key} /> : <p>选一张名片，翻面查看喜好与手账。</p>}
        </div>
      </div>
    </main>
  );
}
