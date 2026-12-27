import { useEffect, useRef, useState } from "react";
import { ChevronDown, ShieldCheck, SquareTerminal, Terminal } from "lucide-react";
import { native, useDesk } from "./bridge";

const shells=["cmd","powershell"] as const;
type Shell=(typeof shells)[number];
const labels={cmd:"命令提示符 · CMD",powershell:"Windows PowerShell"};
const names={cmd:"命令行 cmd 命令提示符",powershell:"PowerShell PS"};
function launch(shell:Shell, admin:boolean) {
  native("terminal:"+(admin?"admin":"user")+":"+shell);
}

// 面板搜索只匹配预设操作，输入的其余文字不会交给任何 Shell。
export function terminalChoices(phrase:string) {
  const q=phrase.toLowerCase().replace(/\s+/g,"");
  return [false,true].flatMap(admin=>shells.filter(shell=>
    (names[shell]+" 终端 terminal "+(admin?"管理员 admin":"普通"))
      .toLowerCase().split(" ").some(alias=>alias.includes(q)) ||
    ((admin?"管理员":"普通")+labels[shell]+(admin?"管理员":"普通")).toLowerCase().replace(/\s+/g,"").includes(q) ||
    (admin && ["管理员"+shell,shell+"管理员",shell+"admin","admin"+shell].includes(q))
  ).map(shell=>({label:labels[shell]+(admin?" · 管理员":""),group:"终端",
    hint:admin?"需要系统授权":"普通权限",action:()=>launch(shell,admin)})));
}

export function TerminalMenu(){
  const [open,show]=useState(false), [admin,asAdmin]=useState(false);
  const group=useRef<HTMLDivElement>(null),trigger=useRef<HTMLButtonElement>(null);
  const search=useDesk(s=>s.search);
  const panel=useDesk(s=>s.nativePanel);
  useEffect(()=>{
    if(!open)return;
    asAdmin(false);
    const outside=(event:Event)=>{if(!(event.target instanceof Node) || !group.current?.contains(event.target))show(false)};
    document.addEventListener("pointerdown",outside,true);
    document.addEventListener("focusin",outside,true);
    window.addEventListener("blur",outside);
    group.current?.querySelector<HTMLButtonElement>("[data-shell]")?.focus();
    return ()=>{
      document.removeEventListener("pointerdown",outside,true);
      document.removeEventListener("focusin",outside,true);
      window.removeEventListener("blur",outside);
    };
  },[open]);
  useEffect(()=>{show(false)},[search,panel]);
  function close(){
    show(false);
    trigger.current?.focus({preventScroll:true});
  }
  return <div ref={group} className="terminal-menu" onKeyDown={e=>{
    if(e.key==="Escape"&&open){e.preventDefault();close();return}
    if(e.key==="ArrowDown"||e.key==="ArrowUp"){
      e.preventDefault();
      if(!open)return show(true);
      const buttons=Array.from(group.current!.querySelectorAll<HTMLButtonElement>(".terminal-pop button"));
      const now=buttons.indexOf(document.activeElement as HTMLButtonElement);
      buttons[(now+buttons.length+(e.key==="ArrowDown"?1:-1))%buttons.length]?.focus();
    }
  }}>
    <button className="key terminal-trigger" ref={trigger} title="打开终端 · CMD / PowerShell" aria-expanded={open}
      aria-label="打开终端" aria-controls={open?"terminal-options":undefined} onClick={()=>show(!open)}>
      <SquareTerminal size={18}/><ChevronDown size={13}/>
    </button>
    {open && <div className="terminal-pop" id="terminal-options" role="group" aria-label="选择终端">
      <small>打开终端</small>
      {shells.map(shell=><button key={shell} data-shell={shell} onClick={()=>{close();launch(shell,admin)}}>
        {shell==="cmd"?<Terminal size={17}/>:<SquareTerminal size={17}/>}
        {labels[shell]}{admin&&<ShieldCheck size={16} className="admin-mark"/>}
      </button>)}
      <button type="button" className="privilege" role="switch" aria-checked={admin} onClick={()=>asAdmin(!admin)}>
        <ShieldCheck size={16}/>以管理员身份打开<i className="switch" aria-hidden/>
      </button>
      {admin && <small className="admin-mark">仅限本次，需 Windows 授权</small>}
    </div>}
  </div>
}
