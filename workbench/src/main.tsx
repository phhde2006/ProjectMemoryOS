import { useState, useEffect, Component } from "react";
import { createRoot } from "react-dom/client";
import { QueryClientProvider, useQuery } from "@tanstack/react-query";
import {
  Orbit,
  PanelsTopLeft,
  Stamp,
  Layers3,
  Waypoints,
  UsersRound,
  Radio,
  SlidersHorizontal,
  Search,
  Plus,
  RefreshCw,
  LockKeyhole,
  ArrowUpRight,
  X,
} from "lucide-react";
import { desk, useDesk, useDelay, db, connect, call, native, jump, open, lock } from "./bridge";
import { Home, Star } from "./home";
import { Memories, Projects, People, Compose } from "./records";
import { Atlas } from "./atlas";
import { Lightbox } from "./lightbox";
import { Signals, Operations, Sync } from "./console";
import { Classic, LiveClock, kindNames } from "./ui";
import brand from "../../app/desktop/resources/pmos.svg?inline";
import "./ui.css";
const views = {
  home: Home,
  project: Projects,
  memory: Memories,
  asset: Lightbox,
  person: People,
  knowledge: Atlas,
  source: Atlas,
  signals: Signals,
  sync: Sync,
  ops: Operations,
};
const nav: [string, string, any][] = [
  ["home", "星仪", Orbit],
  ["project", "项目", PanelsTopLeft],
  ["memory", "记忆", Stamp],
  ["asset", "灯箱", Layers3],
  ["knowledge", "知识", Waypoints],
  ["person", "人脉", UsersRound],
  ["signals", "信号桥", Radio],
  ["sync", "同步", RefreshCw],
  ["ops", "检修", SlidersHorizontal],
];
function Dial({ quick }) {
  const [s, set] = useState(""),
    [idx, pick] = useState(0);
  const text = useDelay(s);
  const res = useQuery({
    queryKey: ["find", text],
    queryFn: () => call("find", { body: { text } }),
    enabled: !!text,
    gcTime: 0,
  });
  const actions = [
    ["记一笔", "memory"],
    ["新建项目", "project"],
    ["添加名片", "person"],
    ["整理手稿", "inbox"],
  ].map(([label, k]) => ({
    label,
    hint: "新建",
    do: () => (k === "inbox" ? desk().go("knowledge", undefined, "inbox") : desk().modal(k)),
  }));
  const picks = quick
    ? actions
    : [...actions, ...nav.map(([k, label]) => ({ label, hint: "打开", do: () => desk().go(k) }))];
  const results = [
    ...(res.data || []).map((h) => ({ label: h.label, hint: kindNames[h.kind], do: () => jump(h) })),
    ...picks.filter((p) => p.label.includes(text)),
  ];
  return (
    <div
      className="veil centered"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) desk().back();
      }}
    >
      <section className="dial" role="dialog" aria-label="命令盘">
        <div className="row">
          <Search />
          <input
            autoFocus
            placeholder={quick ? "要记点什么？" : "找项目、记忆、标本，或输入命令"}
            value={s}
            onChange={(e) => {
              set(e.target.value);
              pick(0);
            }}
            onKeyDown={(e) => {
              if (e.nativeEvent.isComposing) return;
              if (e.key === "Enter") results[idx]?.do();
              if (["ArrowDown", "ArrowUp"].includes(e.key)) {
                e.preventDefault();
                const next =
                  (idx + (e.key === "ArrowDown" ? 1 : -1) + results.length) % (results.length || 1);
                pick(next);
                document.getElementById("cmd" + next)?.scrollIntoView({ block: "nearest" });
              }
            }}
          />
          <button aria-label="关闭" onClick={desk().back}>
            <X size={18} />
          </button>
        </div>
        <div className="choices">
          {results.map((r, i) => (
            <button key={i} id={"cmd" + i} className="line" aria-pressed={i === idx} onClick={r.do}>
              <small>{r.hint}</small>
              <b>{r.label}</b>
              <ArrowUpRight size={16} />
            </button>
          ))}
          {!results.length && <p>{res.isFetching ? "正在找…" : "没找到，试试少输几个字。"}</p>}
        </div>
      </section>
    </div>
  );
}
class Guard extends Component<any, { error: boolean }> {
  state = { error: false };
  static getDerivedStateFromError() {
    return { error: true };
  }
  render() {
    return this.state.error ? (
      <main>
        <h2>这张工作面暂时没能展开</h2>
        <button className="key" onClick={() => desk().go("home")}>
          回到星仪
        </button>{" "}
        <Classic />
      </main>
    ) : (
      this.props.children
    );
  }
}
function Workbench() {
  const { place, go, modal, pop, msg, busy, locked, simple } = useDesk();
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (locked) return;
      if (e.ctrlKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        desk().modal("search");
      }
      if (e.key === "Escape") {
        if (desk().pop) {
          desk().back();
          return;
        }
        const closer = document.querySelectorAll<HTMLButtonElement>(".veil .x");
        if (closer.length) closer[closer.length - 1].click();
        else desk().back();
      }
      if (e.key === "Tab") {
        const dialogs = document.querySelectorAll("[role=dialog]");
        const d = dialogs[dialogs.length - 1];
        if (!d) return;
        const elements = d.querySelectorAll<HTMLElement>("button:not(:disabled),input,textarea,select");
        const first = elements[0],
          last = elements[elements.length - 1];
        if (!d.contains(document.activeElement) || (!e.shiftKey && document.activeElement === last)) {
          e.preventDefault();
          first?.focus();
        } else if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last?.focus();
        }
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [locked]);
  const View = views[place.space] || Home;
  return (
    <div className={"app " + (simple ? "simple" : "")}>
      {locked ? (
        <div className="locked">
          <img src={brand} />
          <h2>记忆工坊</h2>
          <div className="actions">
            <button className="key blue" onClick={open}>
              连接本机
            </button>
            <Classic />
          </div>
        </div>
      ) : (
        <>
          <header>
            <button className="brand" onClick={() => go("home")}>
              <img alt="" src={brand} />
              记忆工坊
            </button>
            <button className="command" onClick={() => modal("search")}>
              <Search size={17} />
              找一找，或执行命令<kbd>Ctrl K</kbd>
            </button>
            <div className="toolbar">
              <LiveClock />
              <button
                aria-label="锁定"
                className="text"
                onClick={() => {
                  native("lock");
                  lock();
                }}
              >
                <LockKeyhole size={16} />
              </button>
              <button className="key small" title="新建" aria-label="新建" onClick={() => modal("quick")}>
                <Plus size={20} />
              </button>
            </div>
          </header>
          <Guard key={[place.space, place.tab].join("/")}>
            <View />
          </Guard>
          <footer>
            <nav>
              {nav.map(([k, name, Icon]) => (
                <button
                  className={
                    "key " +
                    (place.space === k || (k === "knowledge" && place.space === "source") ? "blue" : "")
                  }
                  key={k}
                  onClick={() => go(k)}
                >
                  <Icon strokeWidth={1.75} size={18} />
                  {name}
                </button>
              ))}
            </nav>
          </footer>
          {pop &&
            (pop === "quick" || pop === "search" ? (
              <Dial quick={pop === "quick"} />
            ) : (
              <Compose kind={pop} />
            ))}
        </>
      )}
      {(busy || msg) && (
        <div role="status" className="toast">
          {busy ? "正在核对…" : msg}
        </div>
      )}
    </div>
  );
}
createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={db}>
    <Workbench />
  </QueryClientProvider>,
);
connect();
