import { QueryClient, useQuery, useInfiniteQuery } from "@tanstack/react-query";
import { create } from "zustand";
import { useEffect, useState } from "react";

export const db = new QueryClient({
  defaultOptions: {
    queries: { retry: false, staleTime: 8_000, gcTime: 60_000, refetchOnWindowFocus: false },
  },
});
export type Row = Record<string, any>;
export type Place = {
  space: string; id?: string; tab?: string; filters?: string[]; at?: number;
  focus?: string; index?: number; scrolls?: number[]; state?: Row; selected?: string;
};
type State = {
  place: Place; trail: Place[]; pop: string; editingId?:string; search: boolean; msg: string; busy: boolean;
  locked: boolean; opening: boolean; expired: boolean; offline: boolean; lastRead: number; version: string;
  nativePanel: string; authorizing: boolean; installingDrive: boolean;
  railWidth?: number;
  preferGpu: boolean;
  effects: {backend:"pending"|"gpu"|"cpu"|"paused"|"static"; adapter?:string; fallback?:boolean};
  leave: (() => void) | null; saveLeave: (() => void) | null; simple: boolean; skipSplash: boolean;
  angle: number; recent: Row[]; ignoredInbox: string[]; previous?: Place; errors: boolean; undo?:()=>void;
  go: (space: string, id?: string, tab?: string, filters?: string[]) => void;
  back: () => void; modal: (s: string) => void;
};
export const focusSelector = 'button:enabled, a[href], input:enabled, textarea:enabled, select:enabled, [tabindex="0"]';
export function snapshot(place: Place): Place {
  const viewport = document.querySelector<HTMLElement>(".viewport");
  if (!viewport) return place;
  const active = document.activeElement as HTMLElement;
  const inPage = viewport.contains(active);
  return { ...place, at: viewport.scrollTop,
    focus: inPage ? active.dataset.focusKey : place.focus,
    index: inPage ? Array.from(viewport.querySelectorAll(focusSelector)).indexOf(active) : place.index,
    scrolls: Array.from(viewport.querySelectorAll<HTMLElement>("[data-scroll]"), el => el.scrollTop) };
}
export const useDesk = create<State>((set, get) => ({
  place: { space: "home" }, trail: [], pop: "", search:false, msg: "", busy: false, locked: true,
  opening:true, expired:false, offline:false, lastRead:0, version:"", leave:null, saveLeave:null,
  nativePanel:"", authorizing:false, installingDrive:false,
  simple:false, skipSplash:false, preferGpu:true, effects:{backend:"pending"},
  angle:0, recent:[], ignoredInbox:[], errors:false,
  go: (space, id, tab, filters) =>
    protect(() => {
      const { place, trail } = get();
      if (!space) return;
      if(space==="project" && id && tab==="progress") {
        set({pop:"progress",editingId:id,search:false}); return;
      }
      const preserve = !!id && place.space === space;
      set({
        place: { space, id, tab: tab ?? (preserve ? place.tab : undefined),
          filters: filters ?? (preserve ? place.filters : undefined) },
        trail: [...trail.slice(-31), snapshot(place)], pop:"", search:false,
      });
    }),
  back: () => {
    if (get().nativePanel) return native("tool-close");
    if (get().search) return set({search:false});
    if (["quick","menu"].includes(get().pop)) return set({pop:""});
    protect(() => set((s) => s.pop ? { pop: "" } :
      {place:s.trail.at(-1) || {space:s.place.id ? s.place.space : "home"},trail:s.trail.slice(0,-1)}));
  },
  modal: (pop) => {
    closeTool();
    if (pop === "search") set((s)=>({search:!s.search, pop:s.pop==="quick"?"":s.pop}));
    else protect(() => set({pop,search:false}));
  },
}));
export const desk = useDesk.getState;
export function closeTool() {
  if (desk().nativePanel) native("tool-close");
}
export function goPage(space:string) {
  closeTool();
  protect(()=>useDesk.setState({place:{space},trail:[],search:false,pop:""}));
}
export function remember(place: Partial<Place>) {
  useDesk.setState(s=>({place:{...s.place,...place}}));
}
export function rememberEntity(kind:string,id:string,label:string) {
  if (!id || !label || desk().locked) return;
  useDesk.setState(s=>({recent:[{kind,id,label},...s.recent.filter(r=>r.kind!==kind||r.id!==id)].slice(0,5)}));
}
let timer = 0;
export function pauseToast() {window.clearTimeout(timer)}
export function dismissToast(){pauseToast();useDesk.setState({ msg:"",errors:false,undo:undefined })}
export function resumeToast(){
  pauseToast();
  timer = window.setTimeout(dismissToast,desk().errors ? 7000 : 4000);
}
export function offerUndo(action:()=>any){
  pauseToast();
  useDesk.setState({undo:()=>{dismissToast();void action()}});
  timer=window.setTimeout(dismissToast,8000);
}
export function say(msg: string, errors = false) {
  if (desk().locked && !desk().opening) return;
  useDesk.setState({ msg,errors,undo:undefined });
  resumeToast();
}
let channel: any;
let generation = 0;
const pending = new Map<string, { resolve: (v: any) => void; reject: (e: Error) => void; t: number }>();
export const native = (action: string) => channel?.native(action);
export function setSimple(simple:boolean) {
  useDesk.setState({simple});
  native("preference:simple:" + Number(simple));
}
export function setSkipSplash(skipSplash:boolean) {
  useDesk.setState({skipSplash});
  native("preference:skip_splash:" + Number(skipSplash));
}
export function setGpuAcceleration(preferGpu:boolean) {
  if (desk().locked || desk().preferGpu===preferGpu) return;
  useDesk.setState({preferGpu,effects:{backend:"pending"}});
  native("preference:gpu_acceleration:" + Number(preferGpu));
}
export function setRailWidth(railWidth?: number) {
  if (desk().locked || desk().railWidth === railWidth) return;
  useDesk.setState({railWidth});
  native("preference:rail_width:" + (railWidth ?? "auto"));
}
// 只向宿主传递是否有草稿，正文仅存在于本次编辑期间。
const drafts = new Map<HTMLFormElement, () => void>();
let leaving: { form: HTMLFormElement; next:()=>void } | null = null;
export function markDraft(form: HTMLFormElement, discard?: () => void) {
  const before = drafts.size;
  if (discard) drafts.set(form, discard);
  else drafts.delete(form);
  if (!!before !== !!drafts.size) native(drafts.size ? "dirty" : "clean");
}
export function finishDraft(form:HTMLFormElement){
  if (leaving?.form !== form) return false;
  const next = leaving.next;
  leaving=null;
  if (!desk().locked) next();
  return true;
}
export function cancelLeave(){
  leaving=null;
  useDesk.setState({leave:null,saveLeave:null});
}
export function protect(next: () => void, scope?: Element | null) {
  const targets = [...drafts.keys()].filter((form) => form.isConnected && (!scope || scope.contains(form)));
  if (!targets.length) return next();
  if (desk().busy) return say("正在保存，请稍等");
  const form = targets[0];
  useDesk.setState({
    saveLeave:targets.length===1 ? () => {
      cancelLeave();
      if(!form.reportValidity())return;
      leaving={form,next};
      form.requestSubmit();
    } : null,
    leave: () => {
      cancelLeave();
      for (const item of targets) { drafts.get(item)?.(); markDraft(item); }
      next();
    },
  });
}
export function requestLock(){
  protect(()=> {native("lock");lock()});
}
export function lock(expired=false) {
  generation++;
  drafts.clear(); leaving=null; pauseToast();
  for (const p of pending.values()) {
    clearTimeout(p.t);
    p.reject(new Error("工作台已锁定"));
  }
  pending.clear();
  db.clear();
  const {place}=desk();
  // 仅将重新定位所需的路由保留在内存里，清除正文、筛选词、草稿、搜索记录与历史。
  const previous = desk().locked ? desk().previous : {space:place.space,id:place.id,tab:place.tab,
    at:document.querySelector(".viewport")?.scrollTop || 0,selected:place.selected};
  useDesk.setState({locked:true, opening:false, expired, offline:false, previous,ignoredInbox:[],
    nativePanel:"",authorizing:false,installingDrive:false,
    leave:null,saveLeave:null,place:{space:"home"},trail:[],pop:"",editingId:undefined,search:false,msg:"",busy:false,
    angle:0,recent:[],lastRead:0,errors:false,undo:undefined});
}
let connecting=false;
export async function open() {
  if(connecting) return;
  connecting=true;
  const current=generation;
  useDesk.setState({opening:true});
  try {
    const result=await call("open_session", { body: { protocol: 1, build: "porcelain-1" } });
    if(current!==generation)return;
    useDesk.setState({ locked:false, opening:false, expired:false, offline:false, msg:"",
      version:result.app_version,simple:!!result.display?.simple,skipSplash:!!result.display?.skip_splash,
      railWidth:result.display?.rail_width,preferGpu:result.display?.gpu_acceleration!==false,
      place:desk().previous || {space:"home"}, previous:undefined,lastRead:Date.now()});
  } catch(e) {
    if(current!==generation)return;
    useDesk.setState({opening:false,msg:(e as Error).message || "本机服务还未就绪，请重试"});
    native("first-frame-failed");
  } finally {connecting=false}
}
export async function reconnect(){
  try {
    await call("session");
    useDesk.setState({offline:false,lastRead:Date.now()});
    await db.invalidateQueries();
    say("已重新连接本机");
  } catch {say("连接尚未恢复，请稍后重试",true)}
}
// 顶栏挂载之后再读取坐标，避免启动时把锁屏的拖动范围留给搜索和新建按钮。
export function bindWindowDrag() {
  if (!channel) return;
  const bar = document.querySelector(".topbar");
  if (!bar) return;
  const back = bar.querySelector(".back")!, search = bar.querySelector(".command")!;
  const syncDrag = () => {
    if (!bar.isConnected) return;
    const origin = document.querySelector(".content")?.getBoundingClientRect();
    if(origin)channel.setToolOrigin(Math.round(origin.left),Math.round(origin.top));
    if(channel.windowControlsWidth)channel.setDragSpan(Math.ceil(back.getBoundingClientRect().right), Math.floor(search.getBoundingClientRect().left));
  };
  const size = new ResizeObserver(syncDrag);
  size.observe(bar);
  size.observe(bar.querySelector(".crumb")!);
  syncDrag();
  return () => {
    size.disconnect();
    channel.setDragSpan(0, 32767);
  };
}
export function connect() {
  const w = window as any;
  if (!w.qt || !w.QWebChannel) {
    useDesk.setState({opening:false,msg:"请从记忆工坊桌面端打开"});
    return;
  }
  new w.QWebChannel(w.qt.webChannelTransport, (ch: any) => {
    channel = ch.objects.workbench;
    if (channel.windowControlsWidth > 0) {
      const root = document.documentElement;
      root.dataset.windowControls = "true";
      root.style.setProperty("--window-controls", channel.windowControlsWidth + "px");
      channel.setDragSpan(0, 32767);
    }
    channel.reply.connect((s: string) => {
      const { requestId, status, data } = JSON.parse(s),
        p = pending.get(requestId);
      if (!p) return;
      clearTimeout(p.t);
      pending.delete(requestId);
      if (status >= 400) {
        p.reject(Object.assign(new Error(data.message || "读取未完成，请稍后重试"),{status,code:data.code,data}));
        if (status === 401) lock(true);
      } else p.resolve(data);
    });
    channel.changed.connect((s: string) => {
      if (s === "lock" || s === "expired") return lock(s==="expired");
      if (desk().locked) return;
      if (s === "copied") {
        window.dispatchEvent(new Event("pmos-copied"));
        return say("已复制引用");
      }
      if (s === "recent-projects") return void db.resetQueries({queryKey:["orrery"]});
      if (s === "recent-projects-failed") return say("本次打开记录未能保存在本机",true);
      if (s === "copy-failed") return say("记录已变化，请刷新后再复制",true);
      if (s === "terminal-cancelled") return say("未获得管理员权限，终端未启动");
      if (s === "report-copied") return say("已复制报告摘要");
      if (s === "log-copied") return say("已复制脱敏日志");
      if (s === "hide-contact") return void window.dispatchEvent(new Event("pmos-hide-contact"));
      if (s === "skill-drag-start" || s === "skill-drag-end") return void window.dispatchEvent(new Event(s));
      if (s === "request-close") return protect(()=>native("close-window"));
      if (s === "request-search") return desk().modal("search");
      if(!s.startsWith("[")&&!s.startsWith("{"))return;
      const notice=JSON.parse(s);
      if (typeof notice.skill_installed==="string") {
        void db.invalidateQueries({predicate:q=>["assets","asset","asset_source","find","orrery"].includes(String(q.queryKey[0]))});
        if(desk().place.space==="asset"){
          desk().go("asset",notice.skill_installed,"",[]);
          remember({state:{scope:"all",facet:"skill_code",skillScope:"skills"},selected:notice.skill_installed,at:0});
        }
        const n=Number(notice.skill_count);
        const scope=n>0 && n<=3 ? ` ${n} 个适用工具` : "适用工具";
        return say(notice.skill_created?`已部署到${scope}，并在灯箱中打开`:"所有适用工具已是同版，已在灯箱中打开");
      }
      if(typeof notice.native_panel==="string"){
        useDesk.setState(notice.native_panel?{nativePanel:notice.native_panel,search:false,pop:""}:{nativePanel:""});
        if(!notice.native_panel)void db.invalidateQueries();
        return;
      }
      if(notice.tool_error)return say("未能打开该工具，请刷新后重试",true);
      if(notice.credential_notice){
        void db.invalidateQueries({predicate:q=>["system","notion","suite"].includes(String(q.queryKey[0]))});
        return say(notice.credential_notice,notice.failed===true);
      }
      if(notice.drive_notice){
        useDesk.setState({authorizing:notice.authorizing===true,installingDrive:notice.installing===true});
        if(!notice.authorizing&&!notice.installing)void db.invalidateQueries({predicate:q=>["drive","drive_receipts","system"].includes(String(q.queryKey[0]))});
        return say(notice.drive_notice,notice.failed===true);
      }
      if(notice.display){
        useDesk.setState({simple:notice.display.simple,skipSplash:notice.display.skip_splash,
          railWidth:notice.display.rail_width,preferGpu:notice.display.gpu_acceleration!==false});
        if(notice.failed)say("未能保存显示设置，已恢复原值",true);
        return;
      }
      if(!Array.isArray(notice))return;
      const topics: string[] = notice;
      const noisy = topics.every((v) => ["job", "sync", "activity", "wiki"].includes(v));
      db.invalidateQueries({
        predicate: (q) =>
          !["thumbnail", "preview", "find"].includes(String(q.queryKey[0])) &&
          (!noisy ||
            [
              "system", "jobs", "recent_work", "orrery",
              "job",
              "suite", "drive", "drive_receipts",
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
    if(channel.startLocked)useDesk.setState({opening:false});
    else void open();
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
export function call(op: string, args: Row = {}, requestId = requestNumber(), timeout=90000): Promise<any> {
  if (!channel || (desk().offline && op!=="session" && op!=="open_session" && op!=="receipt")) return Promise.reject(new Error("连接中断"));
  if (desk().locked && op!=="open_session") return Promise.reject(new Error("工作台已锁定"));
  if(pending.has(requestId))return Promise.reject(new Error("正在处理相同请求，请稍等"));
  return new Promise((resolve, reject) => {
    const t = window.setTimeout(() => {
      pending.delete(requestId);
      if (op==="session") useDesk.setState({offline:true});
      reject(Object.assign(new Error("未收到回执，请先刷新核对"),{code:"timeout"}));
    }, timeout);
    pending.set(requestId, { resolve, reject, t });
    try {channel.post(JSON.stringify({ op, requestId, ...args }))}
    catch {
      clearTimeout(t);pending.delete(requestId);
      useDesk.setState({offline:true});
      reject(new Error("与工作台服务的连接中断"));
    }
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
  if (desk().busy || desk().locked) return;
  if (desk().offline) return say("连接中断，请重试连接",true);
  const current=generation;
  useDesk.setState({busy:true});
  try {
    const result = await call(op, { body, path, rev }, requestId);
    if (current!==generation) return;
    say(result.approval_id ? "已送到修改审批，原文保留" : msg);
    void db.invalidateQueries({
      predicate: (q) => !["thumbnail", "preview"].includes(String(q.queryKey[0])),
    });
    return result;
  } catch (e) {
    if (current===generation) say((e as Error).message,true);
  } finally {
    if(current===generation) useDesk.setState({ busy: false });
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
    // 客户端内的归档变更不会触发工作台事件，重新进入项目册时立即核对。
    ...(op==="directory"?{staleTime:0,refetchOnWindowFocus:true}:{}),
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
    const t = setTimeout(() => set(text), 200);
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
