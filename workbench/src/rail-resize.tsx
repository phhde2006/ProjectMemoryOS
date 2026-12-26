import { useCallback, useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { setRailWidth, useDesk } from "./bridge";

const MIN = 56, MAX = 320;
// 1100 像素以下保留图标导航。大窗口拖窄以后仍保留用户选择，重新放大时再恢复。
function limits() {
  return {
    auto: matchMedia("(width < 1400px)").matches ? MIN : 184,
    max: Math.min(MAX, Math.max(MIN, window.innerWidth - 1044)),
  };
}

type Drag = { pointer: number; x: number; width: number };

export function RailResize() {
  const saved = useDesk(s => s.railWidth);
  const [bounds, setBounds] = useState(limits);
  const [preview, setPreview] = useState<number>();
  const grip = useRef<HTMLDivElement>(null);
  const drag = useRef<Drag | null>(null);
  const clamp = (value: number) => Math.max(MIN, Math.min(bounds.max, Math.round(value)));
  const width = clamp(preview ?? saved ?? bounds.auto);

  // 预览只改共享的布局变量，不在每次指针移动时写盘或重新渲染整个工作台。
  useLayoutEffect(() => {
    document.documentElement.style.setProperty("--rail", width + "px");
    const rail = grip.current!.parentElement!;
    rail.dataset.railLayout = width < 112 ? "icons" : width < 184 ? "compact" : "full";
  }, [width]);

  const cancel = useCallback(() => {
    const current = drag.current;
    if (!current) return;
    drag.current = null;
    setPreview(undefined);
    if (grip.current?.hasPointerCapture(current.pointer)) grip.current.releasePointerCapture(current.pointer);
  }, []);

  useLayoutEffect(() => {
    const resize = () => { cancel(); setBounds(limits()); };
    window.addEventListener("resize", resize);
    window.addEventListener("blur", cancel);
    document.addEventListener("visibilitychange", cancel);
    return () => {
      window.removeEventListener("resize", resize);
      window.removeEventListener("blur", cancel);
      document.removeEventListener("visibilitychange", cancel);
      document.documentElement.style.removeProperty("--rail");
    };
  }, [cancel]);

  function begin(e: PointerEvent<HTMLDivElement>) {
    if (e.button !== 0 || !e.isPrimary || drag.current || bounds.max === MIN) return;
    e.currentTarget.focus({preventScroll: true});
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = {pointer: e.pointerId, x: e.clientX, width};
    setPreview(width);
  }

  function move(e: PointerEvent<HTMLDivElement>, finish = false) {
    const start = drag.current;
    if (!start || start.pointer !== e.pointerId) return;
    const next = clamp(start.width + e.clientX - start.x);
    if (!finish) return setPreview(next);
    cancel();
    if (next !== start.width) setRailWidth(next);
  }

  function key(e: KeyboardEvent<HTMLDivElement>) {
    if (e.nativeEvent.isComposing || e.altKey || e.ctrlKey || e.metaKey) return;
    if (drag.current) {
      if (e.key !== "Escape") return;
      cancel();
    } else {
      const step = e.shiftKey ? 32 : 8;
      switch (e.key) {
        case "ArrowLeft": if (width > MIN) setRailWidth(clamp(width - step)); break;
        case "ArrowRight": if (width < bounds.max) setRailWidth(clamp(width + step)); break;
        case "Home": setRailWidth(MIN); break;
        case "End": setRailWidth(bounds.max); break;
        case "Enter": setRailWidth(); break;
        default: return;
      }
    }
    e.preventDefault();
    e.stopPropagation();
  }

  return <div ref={grip} className="rail-resize" hidden={bounds.max === MIN}
    role="separator" aria-orientation="vertical" aria-label="调整侧栏宽度" aria-controls="workbench-rail"
    aria-valuemin={MIN} aria-valuemax={bounds.max} aria-valuenow={width} aria-valuetext={width + " 像素"}
    tabIndex={0} title="拖动或按左右方向键调整宽度，双击或按回车恢复默认"
    data-dragging={preview !== undefined || undefined}
    onPointerDown={begin} onPointerMove={e => move(e)} onPointerUp={e => move(e, true)}
    onLostPointerCapture={cancel} onPointerCancel={cancel} onBlur={cancel} onKeyDown={key}
    onDoubleClick={() => { cancel(); setRailWidth(); }}/>
}
