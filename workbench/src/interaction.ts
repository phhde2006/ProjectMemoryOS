import { useEffect, useLayoutEffect } from "react";
import { desk, useDesk, focusSelector, cancelLeave, call, lock, say } from "./bridge";

const visible = (e: HTMLElement) => e.getClientRects().length > 0 && !e.closest("[hidden],[inert]");
const controls = (el: Element) => Array.from(el.querySelectorAll<HTMLElement>(focusSelector)).filter(e=>e.tabIndex>=0 && visible(e));
const dialogs = () => Array.from(document.querySelectorAll<HTMLElement>('[role="dialog"]')).filter(visible);
export function useInteraction() {
  const {locked,offline,place}=useDesk();
  useEffect(()=>{
    if(locked)return;
    let checking=false;
    const ping=async()=>{
      if(checking || desk().locked || desk().offline || document.hidden) return;
      checking=true;
      try{
        await call("session",{},undefined,4800);
        if(!desk().locked) useDesk.setState({lastRead:Date.now()});
      }catch (e) {
        if((e as any).status===401)lock(true);
        else if(!desk().locked)useDesk.setState({offline:true});
      }finally{checking=false}
    };
    const id=window.setInterval(ping,12000);
    window.addEventListener("focus",ping);
    return ()=>{clearInterval(id);window.removeEventListener("focus",ping)};
  },[locked]);

  useLayoutEffect(()=>{
    if(locked || !offline)return;
    const buttons=new Map<HTMLButtonElement,string>();
    const update=()=>{
      document.querySelectorAll<HTMLButtonElement>("button[data-write],button[type=submit],.form button.blue").forEach(b=>{
        if(b.disabled)return;
        if(!buttons.has(b))buttons.set(b,b.title);
        b.title="连接中断";b.disabled=true;
      });
    };
    const observer=new MutationObserver(update);
    update();observer.observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:["disabled"]});
    return ()=>{observer.disconnect();buttons.forEach((title,b)=>{b.disabled=false;b.title=title})};
  },[offline,locked]);

  useLayoutEffect(()=>{
    if(locked)return;
    const viewport=document.querySelector<HTMLElement>(".viewport");
    if(!viewport)return;
    // 先恢复各滚动区。异步列表挂载后再定位原焦点，不夺取新的用户输入。
    let cancelled=false;
    const stop=()=>{cancelled=true};
    window.addEventListener("pointerdown",stop,true);
    window.addEventListener("keydown",stop,true);
    let attempt=0;
    let raf=0;
    function restore(){
      if(!viewport||cancelled||desk().locked)return;
      const lists=viewport.querySelectorAll<HTMLElement>("[data-scroll]");
      lists.forEach((el,i)=>el.scrollTop=place.scrolls?.[i]||0);
      viewport.scrollTop=place.at||0;
      const focus=place.focus && Array.from(viewport.querySelectorAll<HTMLElement>("[data-focus-key]")).find(e=>e.dataset.focusKey===place.focus);
      const fallback=place.index!==undefined && place.index>=0 ? viewport.querySelectorAll<HTMLElement>(focusSelector)[place.index] : null;
      const cta=viewport.querySelector<HTMLElement>(".continue,.home-empty .blue");
      const target=focus || (!place.focus || attempt>25 ? fallback:null) || (!place.focus && place.index==null && place.space==="home" ? cta : null);
      const modal=dialogs().at(-1);
      if(modal)return;
      if(target && visible(target)) target.focus({preventScroll:true});
      else if(!place.focus && place.index==null && place.space!=="home" && !attempt)viewport.focus({preventScroll:true});
      if(++attempt<100 && (viewport.scrollTop+1<(place.at||0) || (!target && (!!place.focus || place.space==="home" || fallback!==undefined && place.index!=null))))raf=requestAnimationFrame(restore);
    }
    raf=requestAnimationFrame(restore);
    return ()=>{cancelAnimationFrame(raf);window.removeEventListener("pointerdown",stop,true);window.removeEventListener("keydown",stop,true)};
  },[locked,place.space,place.id,place.tab,place.at]);

  useLayoutEffect(()=>{
    if(locked)return;
    let composing=false;
    const start=()=>{composing=true};
    const end=()=>{composing=false};
    let prior=dialogs(), lastFocus=document.activeElement as HTMLElement|null;
    const focusStack=new Map<HTMLElement,HTMLElement|null>();
    const track=(e:FocusEvent)=>{
      const t=e.target as HTMLElement;
      if(!t?.closest)return;
      const current=t.closest<HTMLElement>('[role="dialog"]');
      if(current && !focusStack.has(current))focusStack.set(current,lastFocus);
      lastFocus=t;
    };
    const observe=()=>{
      const next=dialogs();
      const top=next.at(-1);
      const old=prior.at(-1);
      if(top===old) return;
      prior=next;
      let back:HTMLElement|null|undefined;
      for(const [d,source] of focusStack){
        if(next.includes(d))continue;
        if(d===old)back=source;
        focusStack.delete(d);
      }
      if(back?.isConnected && visible(back) && (!top||top.contains(back)))back.focus({preventScroll:true});
      else if(top && !top.contains(document.activeElement)){
        if(!focusStack.has(top))focusStack.set(top,lastFocus);
        (top.querySelector<HTMLElement>("[data-initial],input:enabled,textarea:enabled")||controls(top)[0])?.focus({preventScroll:true});
      }
    };
    const observer=new MutationObserver(observe);
    observer.observe(document.body,{childList:true,subtree:true});
    const before=(e:KeyboardEvent)=>{
      if(composing || e.isComposing || e.keyCode===229){
        if(["Enter","Escape","ArrowRight","ArrowLeft","ArrowUp","ArrowDown"].includes(e.key))e.stopPropagation();
      }
    };
    const key=(e:KeyboardEvent)=>{
      if(e.defaultPrevented || composing || e.isComposing || e.keyCode===229 || desk().locked)return;
      const target=e.target as HTMLElement;
      // 先由已展开的选择框处理方向键、确认和 Esc，不同时触发抽屉或页面返回。
      if(target.closest("option,select:open") || document.querySelector("select:open"))return;
      const top=dialogs().at(-1);
      if(e.key==="Tab" && top){
        const stops=controls(top);
        const first=stops[0],last=stops.at(-1);
        if(!top.contains(document.activeElement)||(!e.shiftKey&&last===document.activeElement)){
          e.preventDefault();first?.focus();
        }else if(e.shiftKey&&first===document.activeElement){e.preventDefault();last?.focus()}
        return;
      }
      if(desk().leave){
        if(e.key==="Escape"){e.preventDefault();cancelLeave()}
        return;
      }
      if(e.ctrlKey && e.key.toLowerCase()==="k"){e.preventDefault();desk().modal("search");return}
      if(e.ctrlKey && e.key==="Enter" && target.matches("textarea")){
        e.preventDefault();(target as HTMLTextAreaElement).form?.requestSubmit();return;
      }
      if(e.key==="Escape" || e.altKey && e.key==="ArrowLeft"){
        e.preventDefault();
        if(desk().nativePanel||desk().search){desk().back();return}
        if(top){
          const closer=top.querySelector<HTMLButtonElement>(".x,[data-close]");
          if(closer)closer.click();
          else if(desk().pop)desk().back();
          return;
        }
        const expanded=document.querySelectorAll<HTMLButtonElement>('[data-collapsible][aria-expanded="true"]');
        if(e.key==="Escape" && expanded.length){expanded[expanded.length-1].click();return}
        if(desk().trail.length || desk().place.id || desk().pop)desk().back();
        else if(e.key==="Escape" && target.closest("form")) target.closest("form")?.querySelector<HTMLButtonElement>('button[type="button"]')?.click();
        return;
      }
      if(e.key==="F6"&&!top){
        const selectors=[".rail nav [aria-current=page]",".topbar button:enabled",".viewport"];
        const section=target.closest(".rail")?0:target.closest(".topbar")?1:2;
        e.preventDefault();document.querySelector<HTMLElement>(selectors[(section+1)%3])?.focus();return;
      }
      if(["ArrowDown","ArrowUp"].includes(e.key) && target.closest(".line, [data-row]")){
        const row=target.closest<HTMLElement>(".line, [data-row]")!;
        if(target.matches("input,select,textarea"))return;
        const rows=Array.from(row.parentElement!.querySelectorAll<HTMLElement>(":scope > .line,:scope > [data-row]")).filter(visible);
        if(rows.length>1){e.preventDefault();const n=rows[(rows.indexOf(row)+(e.key==="ArrowDown"?1:-1)+rows.length)%rows.length];(n.matches("button")?n:n.querySelector("button"))?.focus()}
      }
    };
    document.addEventListener("compositionstart",start,true);
    document.addEventListener("compositionend",end,true);
    document.addEventListener("focusin",track,true);
    window.addEventListener("keydown",before,true);
    window.addEventListener("keydown",key);
    return ()=>{
      observer.disconnect();document.removeEventListener("focusin",track,true);
      document.removeEventListener("compositionstart",start,true);document.removeEventListener("compositionend",end,true);
      window.removeEventListener("keydown",before,true);window.removeEventListener("keydown",key);
    };
  },[locked]);
}

export function useMotionPreference() {
  const simple=useDesk(s=>s.simple);
  useEffect(()=>{
    const media=matchMedia("(prefers-reduced-motion: reduce)");
    const update=()=>{
      document.documentElement.dataset.still=String(simple||media.matches);
      document.documentElement.dataset.paused=String(document.hidden||!document.hasFocus());
    };
    update();
    media.addEventListener("change",update);document.addEventListener("visibilitychange",update);
    window.addEventListener("blur",update);window.addEventListener("focus",update);
    return ()=>{media.removeEventListener("change",update);document.removeEventListener("visibilitychange",update);window.removeEventListener("blur",update);window.removeEventListener("focus",update)};
  },[simple]);
}
