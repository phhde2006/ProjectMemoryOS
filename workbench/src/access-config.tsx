import { useState } from "react";
import { ArrowUpRight, ChevronDown, KeyRound, Server, ShieldCheck, Unplug } from "lucide-react";
import { native, protect, type Row } from "./bridge";
import { rowKeys } from "./console-sync";

const providers = [
  ["openai", "OpenAI", "文本分析与知识提取"],
  ["gemini", "Gemini", "长文档和图像理解"],
  ["github", "GitHub", "只读访问已登记的仓库"],
  ["local_api", "本机 REST API", "供这台电脑上的程序访问工作台"],
] as const;

export function configuredClients(system?: Row): string[] {
  // 配置状态独立于历史调用、模型授权和本机 API 令牌。
  return (system?.mcp_clients ?? []).filter((item: Row) => item.read_configured === true)
    .map((item: Row) => item.client);
}

export function ApiConfig({system, blocked}: {system: Row; blocked: boolean}) {
  const clients = configuredClients(system);
  // 插拔客户端或切换库后恢复新配置的默认状态，普通刷新保留用户的展开选择。
  return <AccessPanel key={clients.join("/")} clients={clients} values={system.configured} blocked={blocked}/>;
}

function AccessPanel({clients, values, blocked}: {clients: string[]; values: Row; blocked: boolean}) {
  const [expanded, toggle] = useState(false);
  const foldable = clients.length > 0;
  const show = !foldable || expanded;
  return <section className="api-config" aria-label="API 配置">
    {foldable
      ? <button type="button" className="api-toggle" aria-expanded={show} aria-controls="api-services"
          aria-label="API 配置" onClick={()=>toggle(value=>!value)}>
          <KeyRound size={18} aria-hidden/>
          <strong>API 配置</strong>
          <span>已配置 MCP · {clients.join("、")}</span>
          <ChevronDown size={18} aria-hidden/>
        </button>
      : <div className="api-heading"><KeyRound size={18} aria-hidden/><h3>API 配置</h3></div>}
    <div id="api-services" hidden={!show}>
      {show && <>
        <div className="ops-credentials" data-console-list="">
          {providers.map(([provider, name, purpose])=>{
            const ready = values?.[provider] === true;
            const local = provider === "local_api";
            const Icon = local ? Server : KeyRound;
            const Status = ready ? ShieldCheck : Unplug;
            const action = local ? (ready ? "更换令牌" : "生成令牌") : (ready ? "更新凭据" : "配置凭据");
            return <div key={provider} className="ops-credential">
              <Icon size={16} aria-hidden/>
              <div><strong>{name}</strong><small>{purpose}</small></div>
              <span className={ready?"configured":""}><Status size={15} aria-hidden/>{ready?"已配置":"未配置"}</span>
              <button className="key" type="button" data-write="" data-console-row="" data-provider={provider}
                aria-label={name+" · "+action} onKeyDown={e=>rowKeys(e)} disabled={blocked}
                onClick={()=>protect(()=>native("credential:"+provider))}>{action}</button>
            </div>
          })}
        </div>
        <div className="console-between api-footer">
          <small>凭据由 Windows 加密保存在本机。配置状态仅表示已保存。</small>
          <button className="text" type="button" onClick={()=>protect(()=>native("ai"))}>
            模型路由与用量<ArrowUpRight size={15} aria-hidden/>
          </button>
        </div>
      </>}
    </div>
  </section>;
}
