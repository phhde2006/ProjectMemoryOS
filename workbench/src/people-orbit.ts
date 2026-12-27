import { useLayoutEffect, useRef, type RefObject } from "react";
import { useDesk } from "./bridge";

const turn = Math.PI * 2;

// 轨道先在自己的平面内等速旋转，投影后仅平移名片，文字始终水平。
export function orbitField(width: number, height: number, single: boolean, grouped: boolean) {
  const tilt = height < 400 ? -12 : -18;
  const cos = Math.cos(tilt * turn / 360), sin = Math.sin(tilt * turn / 360);
  const rx = Math.min(width / 2 - (single ? 62 : 46), (height / 2 - 66) * 2.35);
  const ry = Math.min(rx * (single ? .64 : .8),
    Math.sqrt(Math.max(0, (height / 2 - (single ? 74 : 66)) ** 2 - (rx * sin) ** 2)) / cos);
  const diameter = single ? Math.min(194, ry * 1.12) : grouped ? Math.min(130, ry * .92) : 72;
  // 同一条扁椭圆两端的单位弧长较短，多圈并列时拉开两端的相位。
  const spread = grouped && !single ? .55 * (rx - ry) / (rx + ry) : 0;
  return { rx, ry, tilt, cos, sin, diameter, spread };
}

type Field = ReturnType<typeof orbitField>;
type Satellite = { phase: number; scale: number };

export function useOrbitMotion(root: RefObject<HTMLDivElement | null>, field: Field, pins: Satellite[]) {
  const elapsed = useRef(0);
  const covered = useDesk(s => !!(s.simple || s.offline || s.pop || s.search || s.nativePanel || s.leave || s.locked));
  const accelerated = useDesk(s => s.preferGpu);
  useLayoutEffect(() => {
    const el = root.current;
    if (!el) return;
    const nodes = el.querySelectorAll<HTMLButtonElement>(".people-node");
    const light = el.querySelector<HTMLElement>(".people-breath")!;
    const glints = el.querySelectorAll<SVGCircleElement>(".people-glint");
    let visible = false, frame = 0, previous = 0;
    const interval = 1000 / (accelerated ? 24 : 12);
    function paint() {
      const angle = elapsed.current * turn / 144000;
      const pulse = (1 - Math.cos(elapsed.current * turn / 6400)) / 2;
      light.style.opacity = String(.24 + pulse * .52);
      pins.forEach(({ phase, scale }, i) => {
        const t = phase + angle + field.spread * Math.sin(2 * (phase + angle));
        const u = Math.cos(t) * field.rx * scale;
        const v = Math.sin(t) * field.ry * scale;
        const x = field.cos * u - field.sin * v, y = field.sin * u + field.cos * v;
        // 标签落在实际屏幕像素上，避免慢速移动时字形发虚。
        const ratio = window.devicePixelRatio;
        nodes[i].style.transform = "translate3d(" + Math.round(x*ratio)/ratio + "px," + Math.round(y*ratio)/ratio + "px,0)";
      });
      glints.forEach((dot, i) => {
        const t = i * 2.4 + angle * (1.25 + .4 * i), r = Number(dot.dataset.scale);
        dot.setAttribute("cx", String(field.rx * r * Math.cos(t)));
        dot.setAttribute("cy", String(field.ry * r * Math.sin(t)));
      });
    }
    const tick = (now: number) => {
      frame = requestAnimationFrame(tick);
      if (now - previous < interval) return;
      elapsed.current += Math.min(now - previous, 120);
      previous = now;
      paint();
    };
    // 复用工作台的系统减弱动效、切换窗口和后台标签状态。暂停时保留当前相位。
    const update = () => {
      const { paused, still } = document.documentElement.dataset;
      const running = visible && !covered && paused !== "true" && still !== "true" &&
        !el.matches(":has(button:hover, button:focus-visible, button:active)");
      el.dataset.motion = running ? "running" : "paused";
      if (running && !frame) {
        previous = performance.now();
        frame = requestAnimationFrame(tick);
      } else if (!running && frame) {
        cancelAnimationFrame(frame);
        frame = 0;
      }
    };
    const visibility = new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; update(); });
    const settings = new MutationObserver(update);
    visibility.observe(el);
    settings.observe(document.documentElement, {attributes:true, attributeFilter:["data-still","data-paused"]});
    const events = ["pointerenter","pointerleave","pointerdown","pointerup","pointercancel","focus","blur"];
    const buttons = el.querySelectorAll("button");
    buttons.forEach(b => events.forEach(event => b.addEventListener(event, update)));
    paint();
    update();
    return () => {
      cancelAnimationFrame(frame);
      visibility.disconnect();
      settings.disconnect();
      buttons.forEach(b => events.forEach(event => b.removeEventListener(event, update)));
    };
  }, [root, field, pins, covered, accelerated]);
}
