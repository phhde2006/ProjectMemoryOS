import { QueryClient, useQuery, useInfiniteQuery } from "@tanstack/react-query";
import { create } from "zustand";
import { useEffect, useState } from "react";

export const db = new QueryClient({
  defaultOptions: {
    queries: { retry: false, staleTime: 8_000, gcTime: 60_000, refetchOnWindowFocus: false },
  },
});
export type Row = Record<string, any>;
export type Place = { space: string; id?: string; tab?: string; filters?: string[]; at?: number };
type State = {
  place: Place;
  trail: Place[];
  pop: string;
  msg: string;
  busy: boolean;
  locked: boolean;
  leave: (() => void) | null;
  simple: boolean;
  angle: number;
  go: (space: string, id?: string, tab?: string, filters?: string[]) => void;
  back: () => void;
  modal: (s: string) => void;
};
export const useDesk = create<State>((set, get) => ({
  place: { space: "home" },
  trail: [],
  pop: "",
  msg: "",
  busy: false,
  locked: true,
  leave: null,
  simple: false,
  angle: 0,
  go: (space, id, tab, filters) =>
    protect(() => {
      const { place, trail } = get();
      if (!space) return;
      const preserve = id && place.space === space;
      set({
        place: {
          space,
          id,
          tab: tab ?? (preserve ? place.tab : undefined),
          filters: filters ?? (preserve ? place.filters : undefined),
        },
        trail: [...trail.slice(-11), place],
        pop: "",
      });
    }),
  back: () => {
    if (["quick", "search"].includes(get().pop)) return set({ pop: "" });
    protect(() =>
      set((s) =>
        s.pop ? { pop: "" } : { place: s.trail.at(-1) || { space: "home" }, trail: s.trail.slice(0, -1) },
      ),
    );
  },
  modal: (pop) => {
    if (pop === "search" && (!get().pop || get().pop === "quick")) set({ pop });
    else protect(() => set({ pop }));
  },
}));
export const desk = useDesk.getState;
let timer = 0;
export function say(msg: string) {
  window.clearTimeout(timer);
  useDesk.setState({ msg });
  timer = window.setTimeout(() => useDesk.setState({ msg: "" }), 3300);
}
let channel: any;
const pending = new Map<string, { resolve: (v: any) => void; reject: (e: Error) => void; t: number }>();
export const native = (action: string) => channel?.native(action);
// Only the presence of unsaved work crosses the native boundary. Never persist a draft.
const drafts = new Map<HTMLFormElement, () => void>();
export function markDraft(form: HTMLFormElement, discard?: () => void) {
  const before = drafts.size;
  if (discard) drafts.set(form, discard);
  else drafts.delete(form);
  if (!!before !== !!drafts.size) native(drafts.size ? "dirty" : "clean");
}
export function protect(next: () => void, scope?: Element | null) {
  const targets = [...drafts.keys()].filter((form) => !scope || scope.contains(form));
  if (!targets.length) return next();
  if (desk().busy) return say("正在保存，请稍等");
  useDesk.setState({
    leave: () => {
      useDesk.setState({ leave: null });
      for (const form of targets) {
        drafts.get(form)?.();
        markDraft(form);
      }
      next();
    },
  });
}
export function lock() {
  drafts.clear();
  for (const p of pending.values()) {
    clearTimeout(p.t);
    p.reject(new Error("工作台已锁定"));
  }
  pending.clear();
  db.clear();
  useDesk.setState({
    locked: true,
    leave: null,
    place: { space: "home" },
    trail: [],
    pop: "",
    msg: "",
    busy: false,
    angle: 0,
  });
}
export async function open() {
  try {
    await call("open_session", { body: { protocol: 1, build: "porcelain-1" } });
    useDesk.setState({ locked: false, msg: "" });
  } catch {
    say("本机服务还未就绪，可重连或打开经典界面");
  }
}
export function connect() {
  const w = window as any;
  if (!w.qt || !w.QWebChannel) {
    say("请从 Project Memory OS 桌面端打开");
    return;
  }
  new w.QWebChannel(w.qt.webChannelTransport, (ch: any) => {
    channel = ch.objects.workbench;
    channel.reply.connect((s: string) => {
      const { requestId, status, data } = JSON.parse(s),
        p = pending.get(requestId);
      if (!p) return;
      clearTimeout(p.t);
      pending.delete(requestId);
      if (status >= 400) {
        p.reject(new Error(data.message || "读取未完成，请稍后重试"));
        if (status === 401) lock();
      } else p.resolve(data);
    });
    channel.changed.connect((s: string) => {
      if (s === "lock") {
        lock();
        return;
      }
      if (s === "copied") {
        say("已复制这一版的引用");
        return;
      }
      if (desk().locked) return;
      const topics: string[] = JSON.parse(s);
      const noisy = topics.every((v) => ["job", "sync", "activity", "wiki"].includes(v));
      db.invalidateQueries({
        predicate: (q) =>
          !["thumbnail", "preview", "find"].includes(String(q.queryKey[0])) &&
          (!noisy ||
            [
              "jobs",
              "job",
              "suite",
              "notion",
              "backups",
              "wiki_run",
              "activity",
              "agents",
              "mirror_conflicts",
              "vault_comparison",
              "vault_history",
              "vault",
              "backup_scope",
              "inbox",
            ].includes(String(q.queryKey[0]))),
      });
    });
    void open();
  });
}
export function requestNumber(): string {
  return (
    crypto.randomUUID?.() ||
    "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
      const x = crypto.getRandomValues(new Uint8Array(1))[0] & 15;
      return (c === "x" ? x : (x & 3) | 8).toString(16);
    })
  );
}
export function call(op: string, args: Row = {}, requestId = requestNumber()): Promise<any> {
  if (!channel) return Promise.reject(new Error("需要本机桌面连接"));
  return new Promise((resolve, reject) => {
    const t = window.setTimeout(() => {
      pending.delete(requestId);
      reject(new Error("未收到回执，请先刷新核对"));
    }, 90000);
    pending.set(requestId, { resolve, reject, t });
    channel.post(JSON.stringify({ op, requestId, ...args }));
  });
}
export async function change(
  op: string,
  body: Row = {},
  path: Row = {},
  rev?: number,
  msg = "已保存到本机",
  requestId?: string,
) {
  if (desk().busy) return;
  useDesk.setState({ busy: true });
  try {
    const result = await call(op, { body, path, rev }, requestId);
    say(result.approval_id ? "已送到修改审批，原文保留" : msg);
    void db.invalidateQueries({
      predicate: (q) => !["thumbnail", "preview"].includes(String(q.queryKey[0])),
    });
    return result;
  } catch (e) {
    say((e as Error).message);
  } finally {
    useDesk.setState({ busy: false });
  }
}
export function useRead(
  op: string,
  path: Row = {},
  q: Row = {},
  enabled = true,
  interval: number | false = false,
) {
  return useQuery<any, Error>({
    queryKey: [op, path, q],
    queryFn: () => call(op, { path, q }),
    enabled,
    refetchInterval: interval,
    gcTime: ["preview", "thumbnail"].includes(op) ? 5000 : 60000,
  });
}
export function usePages(op: string, q: Row = {}, path: Row = {}, enabled = true) {
  const resp = useInfiniteQuery<any, Error>({
    queryKey: [op, "pages", path, q],
    initialPageParam: undefined,
    queryFn: ({ pageParam }) => call(op, { path, q: { ...q, cursor: pageParam } }),
    enabled,
    getNextPageParam: (p) => p.next_cursor || undefined,
    maxPages: 0,
  });
  return {
    ...resp,
    items: resp.data?.pages.flatMap((p) => p.items) ?? [],
    total: resp.data?.pages[0].total,
  };
}
export function useDelay(text: string) {
  const [val, set] = useState(text);
  useEffect(() => {
    const t = setTimeout(() => set(text), 180);
    return () => clearTimeout(t);
  }, [text]);
  return val.trim();
}
export function jump(item: Row) {
  if (item.kind === "asset_group" || item.kind === "people_group")
    desk().go(item.kind === "asset_group" ? "asset" : "person", undefined, undefined, item.filter_keys);
  else desk().go(item.kind, item.entity_id || item.id);
}
export const date = (val?: string) =>
  val
    ? new Date(val).toLocaleDateString("zh-CN", { year: "numeric", month: "2-digit", day: "2-digit" })
    : "—";
export const time = (val?: string) =>
  val
    ? new Date(val).toLocaleString("zh-CN", {
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      })
    : "暂无记录";
