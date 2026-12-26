import { useEffect } from "react";
import { native } from "./bridge";

// 数据和首屏按钮就绪后，再等两帧。加载失败保留原进程供启动器重试。
export function useFirstFrame(ready:boolean, failed:boolean) {
  useEffect(()=>{
    if (failed) { native("first-frame-failed"); return; }
    if (!ready) return;
    let frame = requestAnimationFrame(()=>{
      frame = requestAnimationFrame(()=>native("first-frame"));
    });
    return ()=> cancelAnimationFrame(frame);
  },[ready,failed]);
}
