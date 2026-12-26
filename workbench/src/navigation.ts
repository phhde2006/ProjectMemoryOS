import { Orbit, PanelsTopLeft, Stamp, Layers3, Waypoints, UsersRound, Radio, SlidersHorizontal, RefreshCw } from "lucide-react";

// 主导航、页头、命令搜索、回执共同使用这份有序定义。
export const pages = [
  { key: "home", name: "星仪", title: "星仪", icon: Orbit },
  { key: "project", name: "项目", title: "项目册", icon: PanelsTopLeft },
  { key: "memory", name: "记忆", title: "记忆", icon: Stamp },
  { key: "asset", name: "灯箱", title: "灯箱", icon: Layers3 },
  { key: "knowledge", name: "知识", title: "知识", icon: Waypoints },
  { key: "person", name: "人脉", title: "人脉", icon: UsersRound },
  { key: "signals", name: "跨 AI 共享", title: "跨 AI 共享", icon: Radio },
  { key: "sync", name: "备份", title: "备份", icon: RefreshCw },
  { key: "ops", name: "设置", title: "设置", icon: SlidersHorizontal },
].map((p, index) => ({...p, kicker:["最近工作","工作记录","个人档案","素材","知识与手稿","朋友与合作伙伴","客户端与权限","Google 云端硬盘","系统与偏好"][index], number: String(index + 1).padStart(2, "0")}));
export const pageOf = (key:string) => pages.find(p=>p.key===(key==="source"?"knowledge":key)) || pages[0];
