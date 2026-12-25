import { useEffect, useRef, useState } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { Layers3, Box, Image, FileText, Presentation, PenTool, Copy, ScanEye } from "lucide-react";
import {
  useRead,
  usePages,
  useDesk,
  desk,
  useDelay,
  jump,
  call,
  change,
  protect,
  say,
  native,
  date,
} from "./bridge";
import {
  Head,
  Result,
  More,
  Detail,
  Tabs,
  Filter,
  InlineEdit,
  Form,
  Hits,
  Classic,
  facets,
  statuses,
} from "./ui";

const RATING_LABELS: Record<number, string> = {
  1: "1★ 避雷弃用",
  2: "2★ 慎用参考",
  3: "3★ 普通可用",
  4: "4★ 推荐复用",
  5: "5★ 主力首选",
};

function Thumbnail({ item }) {
  const el = useRef<HTMLDivElement>(null);
  const [visible, show] = useState(false);
  useEffect(() => {
    let timer = 0;
    const obs = new IntersectionObserver(([entry]) => {
      clearTimeout(timer);
      if (entry.isIntersecting) timer = window.setTimeout(() => show(true), 85);
    });
    obs.observe(el.current!);
    return () => {
      obs.disconnect();
      clearTimeout(timer);
    };
  }, []);
  const thumb = useRead(
    "thumbnail",
    { asset_id: item.id },
    { version_id: item.version_id, size: 256 },
    visible && item.preview === "raster",
  );
  const Icon =
    {
      model_3d: Box,
      model: Box,
      image: Image,
      paper_chart: Image,
      skill_code: FileText,
      skill: FileText,
      svg: PenTool,
      slides: Presentation,
    }[item.facet] || Layers3;
  return (
    <div className={"plate " + item.facet} ref={el}>
      {thumb.data?.url ? (
        <img src={thumb.data.url} alt="" decoding="async" />
      ) : (
        <Icon size={44} strokeWidth={1.1} />
      )}
      <span>V{item.version_number}</span>
    </div>
  );
}
function Editions({ item }) {
  const path = { asset_id: item.id };
  const list = usePages("versions", {}, path);
  const [v, set] = useState(item.version_id),
    [view, angle] = useState("1"),
    [compare, toggle] = useState(false),
    [x, move] = useState(50);
  const [adding, add] = useState(false);
  const [rating, setRating] = useState<number | null>(item.user_rating ?? null);
  const [attitude, setAttitude] = useState<string>(item.user_attitude_note || "");
  const [tagDraft, setTagDraft] = useState<string>("");
  useEffect(() => {
    setRating(item.user_rating ?? null);
    setAttitude(item.user_attitude_note || "");
    setTagDraft("");
  }, [item.id, item.user_rating, item.user_attitude_note]);
  async function saveAttitude() {
    const payload =
      rating === null
        ? { clear_user_rating: true, user_attitude_note: attitude.trim() }
        : { user_rating: rating, user_attitude_note: attitude.trim() };
    await change("edit_asset", payload, path, item.rev, "态度与权重评分已保存");
  }
  async function addTagsFromDraft() {
    const parts = tagDraft
      .replace(/[，；;]/g, ",")
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    if (!parts.length) return;
    await change("edit_asset", { add_tags: parts }, path, item.rev, `已贴上 ${parts.length} 个标签`);
    setTagDraft("");
  }
  async function removeSingleTag(tag: string, tagId?: string) {
    const body = tagId ? { remove_tag_ids: [tagId] } : { remove_tags: [tag] };
    await change("edit_asset", body, path, item.rev, `已移除标签 ${tag}`);
  }
  const edition = list.items.find((m) => m.id === v),
    other = list.items.find((m) => m.id !== v);
  const proof = usePages("evidence", {}, { ...path, version_id: v });
  const can = item.preview !== "none";
  const img = useRead("preview", path, { version_id: v, size: 1280, view }, can);
  const before = useRead("preview", path, { version_id: other?.id, size: 1280, view }, !!other && compare);
  async function copy() {
    try {
      const ref = await call("reference", { path, q: { version_id: v } });
      native("copy:" + ref.text);
    } catch (e) {
      say((e as Error).message);
    }
  }
  return (
    <>
      <div className="row">
        <small>
          {facets[item.facet]} · {edition ? statuses[edition.validation_status] : "正在读版本"}
        </small>
        <button className="key blue" onClick={copy}>
          <Copy size={15} />
          复制当前版引用
        </button>
      </div>
      <h2>{item.name}</h2>
      <div className="preview">
        {!can ? (
          <p>这种文件只展示说明与版本，原件不会被打开。</p>
        ) : (
          <Result res={img}>
            {img.data?.url ? <img src={img.data.url} alt={item.name} /> : <pre>{img.data?.text}</pre>}
          </Result>
        )}
        {compare && (
          <div className="previous" style={{ clipPath: "inset(0 " + (100 - x) + "% 0 0)" }}>
            <Result res={before}>{before.data?.url && <img src={before.data.url} alt="对照版" />}</Result>
          </div>
        )}
      </div>
      {compare && (
        <label>
          左侧 V{other?.version_number} · 右侧 V{edition?.version_number}
          <input
            aria-label="对照分界"
            className="full"
            type="range"
            value={x}
            onChange={(e) => move(+e.target.value)}
          />
        </label>
      )}
      <div className="ruler">
        {list.items.map((e) => (
          <button
            key={e.id}
            className={"key " + (v === e.id ? "blue" : "")}
            onClick={() =>
              e.id !== v &&
              protect(() => {
                set(e.id);
                add(false);
              })
            }
          >
            V{e.version_number} · {e.evidence_count} 条依据
          </button>
        ))}
        {other && item.preview === "raster" && (
          <button className="text" onClick={() => toggle(!compare)}>
            {compare ? "合上对照" : "并排对照"}
          </button>
        )}
        {edition?.views === 3 && (
          <Tabs items={{ 1: "轴测", 2: "正视", 3: "俯视" }} value={view} set={angle} />
        )}
      </div>
      <More res={list} />
      {edition && (
        <p>
          {date(edition.created_at)} · {(edition.file_size / 1024).toFixed(1)} KB ·{" "}
          {edition.archived_copy ? "本机已有归档" : "只读引用"}
          <br />
          {edition.change_description}
        </p>
      )}
      <p>
        {item.description} {item.usage_instructions}
      </p>
      <div className="paper" style={{ padding: "10px 12px", margin: "8px 0" }}>
        <div className="row" style={{ gap: 6, flexWrap: "wrap", alignItems: "center" }}>
          <small>我的态度权重：</small>
          {[null, 1, 2, 3, 4, 5].map((lv) => (
            <button
              key={String(lv)}
              type="button"
              className={"key small " + (rating === lv ? "blue" : "")}
              onClick={() => setRating(lv)}
            >
              {lv === null ? "未评" : RATING_LABELS[lv]}
            </button>
          ))}
        </div>
        <div className="row" style={{ gap: 6, marginTop: 8 }}>
          <input
            aria-label="态度评语"
            className="full"
            value={attitude}
            onChange={(e) => setAttitude(e.target.value)}
            placeholder="记录你对这个文件的态度（如：主力首选 / 配色太土避雷）…"
          />
          <button type="button" className="key blue" onClick={() => void saveAttitude()}>
            保存态度
          </button>
        </div>
      </div>
      <div className="paper" style={{ padding: "10px 12px", margin: "8px 0" }}>
        <div className="row" style={{ gap: 6, flexWrap: "wrap", alignItems: "center" }}>
          <small>标签分类：</small>
          {(item.tag_items || item.tags || []).length === 0 ? (
            <small>暂无标签</small>
          ) : item.tag_items?.length ? (
            item.tag_items.map((ti: { id: string; label: string }) => (
              <button
                key={ti.id}
                type="button"
                className="key small"
                title="点击移除该标签"
                onClick={() => void removeSingleTag(ti.label, ti.id)}
              >
                {ti.label} ×
              </button>
            ))
          ) : (
            (item.tags || []).map((tag: string) => (
              <button
                key={tag}
                type="button"
                className="key small"
                title="点击移除该标签"
                onClick={() => void removeSingleTag(tag)}
              >
                {tag} ×
              </button>
            ))
          )}
        </div>
        <div className="row" style={{ gap: 6, marginTop: 8 }}>
          <input
            aria-label="添加分类标签"
            className="full"
            value={tagDraft}
            onChange={(e) => setTagDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                void addTagsFromDraft();
              }
            }}
            placeholder="输入标签（支持逗号分隔与 项目:名, 类型:bug, 问题:名, 解法:名）…"
          />
          <button type="button" className="key blue" onClick={() => void addTagsFromDraft()}>
            贴标签
          </button>
        </div>
      </div>
      <div className="actions">
        <InlineEdit
          label="整理标本"
          fields={[
            ["name", "名称"],
            ["description", "说明", "area"],
            ["usage_instructions", "使用方式", "area"],
            ["add_tags", "添加标签", "tags"],
          ]}
          initial={item}
          revision={item.rev}
          onSave={(b, r) => change("edit_asset", b, path, r)}
        />
        <button className="key" onClick={() => (adding ? protect(() => add(false)) : add(true))}>
          <ScanEye size={16} />
          添加这版的验证依据
        </button>
      </div>
      {adding && (
        <Form
          fields={[
            [
              "validation_type",
              "依据",
              {
                rendered_image: "成图",
                python_test_result: "Python 测试",
                runtime_log: "运行记录",
                build_log: "构建记录",
                video_output: "视频",
                mcp_tool_call_result: "工具调用",
              },
            ],
            ["result", "结果", { partial: "部分通过", passed: "通过", failed: "未通过" }],
            ["details", "观察到什么", "area", true],
          ]}
          onSave={(b) => change("validate_asset", { ...b, asset_version_id: v }, path, item.rev)}
          afterSave={() => add(false)}
        />
      )}
      {proof.items.map((p) => (
        <blockquote key={p.id}>
          <small>
            {date(p.created_at)} · {p.result}
          </small>
          <p>{p.details}</p>
        </blockquote>
      ))}
      <More res={proof} />
      <Hits items={item.related} />
    </>
  );
}
export function Lightbox() {
  const { id, filters, tab } = useDesk((s) => s.place);
  const [q, set] = useState(""),
    [facet, pick] = useState(tab === "project" ? "" : filters?.join(",") || "");
  const res = usePages("assets", {
    q: useDelay(q) || undefined,
    facet: facet ? facet.split(",") : undefined,
    project_id: tab === "project" ? filters?.[0] : undefined,
  });
  const read = useRead("asset", { asset_id: id }, {}, !!id);
  const [cols, resize] = useState(5),
    box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const obs = new ResizeObserver(([e]) => resize(Math.max(2, Math.floor(e.contentRect.width / 214))));
    obs.observe(box.current!);
    return () => obs.disconnect();
  }, []);
  const v = useVirtualizer({
    count: Math.ceil(res.items.length / cols),
    getScrollElement: () => box.current,
    estimateSize: () => 222,
    overscan: 2,
  });
  const rows = v.getVirtualItems(),
    last = rows.at(-1)?.index;
  useEffect(() => {
    if (
      last !== undefined &&
      (last + 3) * cols >= res.items.length &&
      res.hasNextPage &&
      !res.isFetching &&
      !res.isError
    )
      void res.fetchNextPage();
  }, [last, res.items.length, cols, res.isFetching]);
  return (
    <main className="lightbox">
      <Head title="标本灯箱" kicker={"04 / " + (res.total ?? "—") + " 件标本"}>
        <Filter value={q} set={set} placeholder="名称、标签或用途" />
        <Classic area="github" label="来源" />
      </Head>
      <Tabs items={{ "": "全部", ...facets }} value={facet} set={pick} />
      <div className="tray" ref={box}>
        <Result res={res} hint="没有匹配的标本，试试换个分类或查看来源。">
          <div style={{ height: v.getTotalSize(), position: "relative" }}>
            {rows.map((row) => (
              <div
                key={row.index}
                style={{
                  position: "absolute",
                  inset: "0 0 auto",
                  transform: "translateY(" + row.start + "px)",
                  display: "grid",
                  gridTemplateColumns: "repeat(" + cols + ",minmax(0,1fr))",
                }}
              >
                {res.items.slice(row.index * cols, (row.index + 1) * cols).map((item) => (
                  <button
                    key={item.id}
                    className="tile"
                    aria-label={item.name + "，空格预览"}
                    onClick={() => desk().go("asset", item.id)}
                  >
                    <Thumbnail item={item} />
                    <b>{item.name}</b>
                    <small>
                      {facets[item.facet]} · {statuses[item.validation_status]}
                      {item.user_rating ? " · " + RATING_LABELS[item.user_rating] : ""}
                    </small>
                  </button>
                ))}
              </div>
            ))}
          </div>
        </Result>
      </div>
      {id && (
        <Detail wide>
          <Result res={read}>{read.data && <Editions key={id} item={read.data} />}</Result>
        </Detail>
      )}
    </main>
  );
}
