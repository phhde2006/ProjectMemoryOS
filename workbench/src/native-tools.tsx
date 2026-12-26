import { ArrowUpRight, Search, Share2, Network, FileText, HardDrive, FolderOpen } from "lucide-react";
import { native, protect } from "./bridge";
import "./native-tools.css";

const tools = [
  ["search", "智能检索", "全文、组合词和多维筛选", Search],
  ["assets", "素材管理", "文件来源、版本和验证记录", HardDrive],
  ["graph", "关系分析", "跨类型关系和知识冲突", Network],
  ["agents", "协作工具", "MCP、材料整理和复盘", Share2],
  ["tasks", "任务详情", "任务队列和执行记录", FileText],
  ["github", "数据源管理", "本机目录与 GitHub 仓库", FolderOpen],
] as const;

export function NativeTools(){
  return <section className="native-tools" aria-label="工作台工具">
    <h3>工作台工具</h3>
    <div>{tools.map(([key,title,detail,Icon])=>
      <button key={key} className="tool-link" onClick={()=>protect(()=>native(key))}>
        <Icon size={20}/><span><strong>{title}</strong><small>{detail}</small></span><ArrowUpRight size={16}/>
      </button>
    )}</div>
  </section>
}
