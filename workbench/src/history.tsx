import { useState, useMemo } from "react";
import { ArchiveRestore, ChevronDown, History as HistoryIcon } from "lucide-react";
import { change, desk, protect, time, useDesk, useRead, type Row } from "./bridge";
import { Detail, Result } from "./ui";

const label={
  create:"创建",update:"修改",confirm:"本人确认",review_checked:"核实",downgrade:"降级",
  merge:"合并",rollback:"回退",archive:"归档",restore:"恢复",expire:"过期",sync:"同步",revoke:"撤回",
};
function Version({v,item,kind,close}){
  const [open,set]=useState(false);
  const path=kind==="article"?{knowledge_id:item.id}:{memory_id:item.id};
  const read=useRead(kind==="article"?"article_revision":"memory_revision",{...path,number:v.number},{},open);
  const busy=useDesk(s=>s.busy);
  const [confirm,ask]=useState(false);
  const data=read.data;
  const prior=v.number!==item.rev && v.number!==item.current_revision;
  return <article className="history-row">
    <button className="row" onClick={()=>set(!open)} aria-expanded={open}>
      <span className="num">V{v.number}</span><b>{label[v.operation]||"修订"}</b>
      <small>{v.author==="user"?"本人":v.author==="system"?"系统":v.author}</small>
      <time>{time(v.at)}</time><ChevronDown size={15}/>
    </button>
    {open&&<Result res={read}>{data&&<div>
      <small>{v.reason||"未附说明"}</small>
      {prior&&<><h4>当前内容</h4><p>{item.content}</p><h4>所选版本</h4></>}
      <p>{data.content}</p>
      {prior&&<button className="key" data-write disabled={data.content==="内容已隐藏"} onClick={()=>ask(true)}>
        <ArchiveRestore size={16}/>回退到此前</button>}
      {confirm&&<div className="veil centered"><section role="dialog" aria-label="回退版本" aria-modal="true" className="paper confirm-leave">
        <h3>回退「{item.title}」到 {time(v.at)} 的内容？</h3>
        <p>当前内容会保留在历史中，回退会新增一条记录，可再次回退。</p>
        <div className="actions"><button className="key" autoFocus data-close onClick={()=>ask(false)}>取消</button>
          <button className="key blue" disabled={busy} data-write onClick={async()=>{
            const r=await change("rollback_"+kind,{target_revision:v.number,reason:"恢复第 "+v.number+" 版"},path,item.rev,"已回退 · "+new Date().toTimeString().slice(0,5));
            ask(false);if(r)close();
          }}>回退</button></div>
      </section></div>}
    </div>}</Result>}
  </article>
}
// 对照以行为单位。长文先剥离共同首尾，大块变更直接列出，限制内存占用。
function difference(left:string,right:string){
  const a=left.split(/\r?\n/),b=right.split(/\r?\n/);
  type Entry=[string,string];
  const lines:Entry[]=[];
  let i=0,j=0,m=a.length,n=b.length;
  while(i<m && j<n && a[i]===b[j]){lines.push(["same",a[i++]]);j++}
  const suffix:Entry[]=[];
  while(m>i&&n>j&&a[m-1]===b[n-1]){suffix.push(["same",a[--m]]);n--}
  if((m-i)*(n-j)>550000 || i===m || j===n){
    for(;i<m;i++)lines.push(["removed",a[i]]);
    for(;j<n;j++)lines.push(["inserted",b[j]]);
  } else {
    const x0=i,y0=j;
    const grid=Array.from({length:m-i+1},()=>new Uint16Array(n-j+1));
    for(let x=m-1;x>=i;x--)for(let y=n-1;y>=j;y--){
      const r=x-x0,c=y-y0;
      grid[r][c]=a[x]===b[y]?1+grid[r+1][c+1]:Math.max(grid[r+1][c],grid[r][c+1]);
    }
    while(i<m||j<n){
      if(i<m&&j<n&&a[i]===b[j]){lines.push(["same",a[i++]]);j++}
      else if(j===n||(i<m&&grid[i+1-x0][j-y0]>=grid[i-x0][j+1-y0]))lines.push(["removed",a[i++]]);
      else lines.push(["inserted",b[j++]]);
    }
  }
  return lines.concat(suffix.reverse());
}

export function NoteDiff({left,right}){
  const lines=useMemo(()=>difference(left,right),[left,right]);
  if(left===right)return <p>两版正文相同。</p>
  return <div className="note-diff">{lines.map(([kind,line],i)=><div key={i} className={kind}>
    <span>{kind==="removed"?"−":kind==="inserted"?"+":" "}</span>{line||" "}</div>)}</div>
}

function CompareVersions({item,close}){
  const list=[...item.revisions].sort((a,b)=>b.number-a.number);
  const [first,from]=useState(list[1]?.number||list[0].number);
  const [second,to]=useState(list[0].number);
  const [target,choose]=useState(0);
  const busy=useDesk(s=>s.busy);
  const path={knowledge_id:item.id};
  const a=useRead("article_revision",{...path,number:first}),b=useRead("article_revision",{...path,number:second});
  const select=(value,set,name)=><label>{name}
    <select value={value} onChange={e=>set(Number(e.target.value))}>
      {list.map(v=><option value={v.number} key={v.number}>V{v.number} · {time(v.at)}</option>)}
    </select>
  </label>;
  return <div className="compare-versions">
    <div>{select(first,from,"对照版本")}{select(second,to,"比较版本")}</div>
    <Result res={a}><Result res={b}>
      {a.data&&b.data&&<>
        {a.data.title!==b.data.title&&<p>{a.data.title} → {b.data.title}</p>}
        <small>V{first} → V{second}　<span className="removed">− 删除</span>　<span className="inserted">+ 新增</span></small>
        <NoteDiff left={a.data.content} right={b.data.content}/>
        {Array.from(new Set([first,second])).filter(v=>v!==item.rev).map(v=><div className="row" key={v}>
          <small>第 {v} 版</small>
          <button className="key" data-write disabled={busy||(v===first?a:b).data.content==="内容已隐藏"} onClick={()=>choose(v)}>回退到此版本</button>
        </div>)}
        {target>0&&<div className="veil centered"><section className="paper confirm-leave" role="dialog" aria-modal="true" aria-label="确认回退">
          <h3>回退到第 {target} 版？</h3><p>会新增一条修订，保留现有历史。</p>
          <div className="actions"><button className="key" autoFocus data-close onClick={()=>choose(0)}>取消</button>
          <button data-write disabled={busy} className="key blue" onClick={async()=>{
            const result=await change("rollback_article",{target_revision:target,reason:"恢复第 "+target+" 版"},path,item.rev,"已回退到第 "+target+" 版");
            choose(0);if(result)close();
          }}>回退</button></div></section></div>}
      </>}
    </Result></Result>
  </div>
}

export function History({item,kind}:{item:Row;kind:"memory"|"article"}){
  const [open,set]=useState(false);
  return <><button className="text history" data-focus-key="history" onClick={()=>protect(()=>set(true))}>
    <HistoryIcon size={15}/>查看历史（{item.revisions.length} 次变更）</button>
    {open&&<Detail label="修订历史" className="history-drawer" close={()=>set(false)}>
      <small>修订历史</small><h2>{item.title}</h2>
      {item.revisions.length===0&&<p>还没有记录变更。</p>}
      {kind==="article"&&item.revisions.length>1&&<CompareVersions item={item} close={()=>set(false)}/>}
      {item.revisions.map(v=><Version key={v.number} item={item} v={v} kind={kind} close={()=>set(false)}/>)}
    </Detail>}
  </>
}
