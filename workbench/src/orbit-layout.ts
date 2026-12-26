import type { Row } from "./bridge";
import orbit from "./art/orbit.json";

const rad=Math.PI/180;
const tilt=orbit.tilt*rad, c=Math.cos(tilt), s=Math.sin(tilt);
const ratio=orbit.ry/orbit.rx;
export const projectStates:Record<string,string>={active:"进行中",paused:"暂停",completed:"已完成",archived:"已归档"};

// 仅在零角度按投影弧长均分。旋转后每颗星保持原始盘面相位，与环带使用同一角度。
const steps=1440, step=2*Math.PI/steps;
const distance=new Float64Array(steps+1);
for(let i=1;i<=steps;i++){
  const t=(i-.5)*step;
  distance[i]=distance[i-1]+step*Math.hypot(orbit.rx*Math.sin(t),orbit.ry*Math.cos(t));
}
const perimeter=distance[steps];
function arcAt(degrees:number){
  const sample=(((degrees%360)+360)%360)*steps/360;
  const i=Math.floor(sample);
  return distance[i]+(distance[i+1]-distance[i])*(sample-i);
}
function pointAt(length:number){
  const arc=(length%perimeter+perimeter)%perimeter;
  let lo=0,hi=steps;
  while(hi-lo>1){
    const mid=(lo+hi)>>1;
    if(distance[mid]>arc)hi=mid;else lo=mid;
  }
  return (lo+(arc-distance[lo])/(distance[hi]-distance[lo]))*step;
}
const clamp=(v:number,lo:number,hi:number)=>Math.min(Math.max(v,lo),hi);
type Bounds={x:number;y:number;w:number;h:number};
type Point={x:number;y:number};
type Link={a:Point;b:Point};
export type Field={scale:number;left:number;top:number;width:number;height:number;
  xmin:number;xmax:number;ymin:number;ymax:number;unit:number;size:number;line:number};
type Caption={text:string;lines:string[];w:number;h:number};

// 逆投影到未压缩的圆盘平面，在此平面内计算指针的连续相位。
export function phaseAt(dx:number,dy:number){
  return Math.atan2((dy*c-dx*s)/ratio,dx*c+dy*s)/rad;
}
export function phaseDelta(next:number,last:number){
  return (next-last+540)%360-180;
}

// 700px 画面两侧再给引线和标签留出横向空间，按照星球中心对齐容器。
export function fitField(w:number,h:number,footer:number):Field{
  const scale=Math.max(.1,Math.min(w/790,(h-Math.max(54,footer+6))/692));
  const width=700*scale,height=784*scale;
  const left=w/2-orbit.cx*scale,top=(h-footer)/2-orbit.cy*scale;
  const unit=clamp(scale,1,1.8);
  const size=Math.round(clamp(13*scale,12,24));
  const edge=Math.ceil(6*unit);
  return {scale,left,top,width,height,unit,size,line:Math.ceil(size*1.38),
    xmin:edge-left,xmax:w-left-edge,ymin:edge-top,ymax:h-top-footer-edge};
}

// 行内保留项目名的全部字符。先以英文单词为单位，过长的连续串再按字形拆行。
function wrap(text:string,limit:number,measure:(value:string)=>number){
  const separator=text.lastIndexOf(" · ");
  if(measure(text)>limit&&separator>0){
    for(const cut of [separator+3,separator+2,separator+1,separator]){
      const first=text.slice(0,cut),second=text.slice(cut);
      if(second&&measure(first)<=limit&&measure(second)<=limit)return [first,second];
    }
    // 三行时优先在英文单词边界换行，分隔点与首段留在一起。
    // 两侧的空格可挪到下一行，但不删除名称中的任何字符。
    const prefix=text.slice(0,separator+3),last=text.slice(separator+3);
    if(last&&measure(last)<=limit){
      let best=Infinity,at=0;
      for(let i=1;i<separator;i++){
        if(prefix[i]!==" "&&prefix[i-1]!==" ")continue;
        const left=measure(prefix.slice(0,i)),right=measure(prefix.slice(i));
        if(Math.max(left,right)<=limit&&Math.abs(left-right)<best){
          best=Math.abs(left-right);at=i;
        }
      }
      if(at)return [prefix.slice(0,at),prefix.slice(at),last];
    }
  }
  const lines:string[]=[];
  let part="";
  for(const token of text.match(/[A-Za-z0-9]+(?:[-_./][A-Za-z0-9]+)*[ \t]*|./gus)||[]){
    if(part && measure(part+token)>limit){lines.push(part);part=""}
    if(measure(token)<=limit){part+=token;continue}
    for(const ch of token){
      if(part && measure(part+ch)>limit){lines.push(part);part=""}
      part+=ch;
    }
  }
  if(part||!lines.length)lines.push(part);
  // 连续中文末行过短时平分余下的字，防止最后一个汉字单独成行。
  const tail=lines.length-1;
  if(tail>0&&/^\p{Script=Han}+$/u.test(lines[tail-1])&&/^\p{Script=Han}+$/u.test(lines[tail])){
    const chars=Array.from(lines[tail-1]+lines[tail]),half=Math.ceil(chars.length/2);
    const left=chars.slice(0,half).join(""),right=chars.slice(half).join("");
    if(Math.max(measure(left),measure(right))<=limit){
      lines[tail-1]=left;lines[tail]=right;
    }
  }
  return lines;
}

// 屏幕很宽而高度不足时，星仪按高度缩小。文字仍需保留完整的横向通道。
function sideClearance(scale:number,unit:number){
  // 在最小窗口里，较高的多行标签通过侧面时还要避开相邻的星点。
  const inset=25*unit+10*clamp((.61-scale)/.05,0,1);
  return (orbit.planetRadius+6)*scale+inset;
}

// 保守估计常见拉丁字母的宽度，避免将混排名称中的每个字符都按一个汉字折行。
function estimatedWidth(text:string,size:number){
  let width=0;
  for(const ch of text){
    if(/[\s·]/.test(ch))width+=.32;
    else if(/[ilI]/.test(ch))width+=.36;
    else if(/[MWmw]/.test(ch))width+=.96;
    else if(/[A-Z]/.test(ch))width+=.75;
    else if(/[a-z0-9]/.test(ch))width+=.6;
    else width+=1;
  }
  return width*size;
}

export function measureLabels(items:Row[],field:Field,family:string):Caption[]{
  // 二维画布不可用或中途丢失时，按字形数量估宽，标签和项目入口仍保留。
  let canvas:CanvasRenderingContext2D|null=null;
  try{
    canvas=document.createElement("canvas").getContext("2d");
    if(canvas)canvas.font="600 "+field.size+"px "+family;
  }catch{canvas=null}
  const measure=(v:string)=>{
    try{
      if(canvas)return canvas.measureText(v).width;
    }catch{canvas=null}
    return estimatedWidth(v,field.size);
  };
  const center=orbit.cx*field.scale;
  const side=Math.min(center-field.xmin,field.xmax-center);
  // 给球面、星点和引线留出贯通左右的通道。只在尺寸改变时换行，旋转途中不改变文字排版。
  const reserve=sideClearance(field.scale,field.unit);
  const available=Math.floor(side-reserve);
  return items.map(item=>{
    const text=String(item.label);
    const total=measure(text);
    const ideal=Math.max(field.size*13,Math.sqrt(total*field.line*2));
    const limit=Math.max(44,Math.min(available-16,ideal));
    const lines=wrap(text,limit,measure);
    const w=Math.ceil(Math.max(...lines.map(measure)))+16;
    const h=field.line*lines.length+8;
    return {text,lines,w,h};
  });
}

function intersects(a:Bounds,b:Bounds,gap:number){
  return Math.abs(a.x-b.x)*2<a.w+b.w+gap*2&&Math.abs(a.y-b.y)*2<a.h+b.h+gap*2;
}

export function leader(node:Bounds,box:Bounds):Link{
  // 最近边缘随标签连续移动，避免从横边切换到竖边时线头在角点附近骤然加速。
  const b={x:clamp(node.x,box.x-box.w/2,box.x+box.w/2),y:clamp(node.y,box.y-box.h/2,box.y+box.h/2)};
  const dx=b.x-node.x,dy=b.y-node.y;
  const fraction=(node.w/2-1)/Math.max(.001,Math.hypot(dx,dy));
  return {a:{x:node.x+dx*fraction,y:node.y+dy*fraction},b};
}

// 用线段法向量和矩形的两个轴检查分离条件，避免引线穿过标签或节点。
function through({a,b}:Link,box:Bounds,pad:number){
  const dx=b.x-a.x,dy=b.y-a.y;
  const x=(a.x+b.x)/2-box.x,y=(a.y+b.y)/2-box.y;
  const w=box.w/2+pad,h=box.h/2+pad;
  return Math.abs(x)<=w+Math.abs(dx)/2&&Math.abs(y)<=h+Math.abs(dy)/2&&
    Math.abs(x*dy-y*dx)<=w*Math.abs(dy)+h*Math.abs(dx);
}
const sideOf=({a,b}:Link,p:Point)=>(b.x-a.x)*(p.y-a.y)-(b.y-a.y)*(p.x-a.x);
const crosses=(l:Link,r:Link)=>sideOf(l,r.a)*sideOf(l,r.b)<0&&sideOf(r,l.a)*sideOf(r,l.b)<0;

// 在折点的两侧用二次曲线相接，保持位移与速度连续。
const ramp=(v:number,r:number)=>v<=-r?0:v>=r?v:(v+r)**2/(4*r);

export function placeNodes(items:Row[],labels:Caption[],field:Field,angle:number,active:number){
  if(!items.length)return [];
  const {scale,unit}=field,interval=perimeter/items.length;
  const side=36*unit;
  const cx=orbit.cx*scale,cy=orbit.cy*scale;
  const halo=orbit.planetRadius*scale+Math.max(12,19*scale);
  const reach=side/2+20*unit;
  // 计算文字矩形的最近边缘。只比较标签中心会让长名称的边角压在大气层上。
  const separation=(b:Bounds,x:number,y:number)=>Math.hypot(
    Math.max(0,Math.abs(b.x-x)-b.w/2),Math.max(0,Math.abs(b.y-y)-b.h/2));
  // 三、四颗星从长轴端点排起，四颗时恰好同时满足等弧长与盘面四等分。
  const first=arcAt(items.length>=3?180:141);
  const dots=items.map((item,i)=>{
    const t=pointAt(first-interval*i)+angle*rad;
    const u=orbit.rx*Math.cos(t),v=orbit.ry*Math.sin(t);
    const x=(orbit.cx+c*u-s*v)*scale,y=(orbit.cy+s*u+c*v)*scale;
    const du=-orbit.rx*Math.sin(t),dv=orbit.ry*Math.cos(t);
    const len=Math.hypot(du,dv);
    return {x,y,t,w:side,h:side,item,caption:labels[i],tx:(c*du-s*dv)/len,ty:(s*du+c*dv)/len,
      label:undefined as Bounds|undefined,tip:undefined as Bounds|undefined};
  });
  // 引线跟随投影后的星点。文字保持水平，按当前半径、可用边距和实际字宽调整距离。
  const order=dots.map((_,i)=>i).sort((a,b)=>a===active?-1:b===active?1:
    labels[b].w*labels[b].h-labels[a].w*labels[a].h);
  const occupied:Bounds[]=[...dots];
  const links:Link[]=[];
  const gap=Math.max(4,4*unit);
  for(const i of order){
    const dot=dots[i],{x,y,tx,ty,caption:{w,h}}=dot;
    const nx=ty,ny=-tx;
    const x0=field.xmin+w/2,x1=field.xmax-w/2,y0=field.ymin+h/2,y1=field.ymax-h/2;
    const candidate=(cx:number,cy:number)=>({x:clamp(cx,x0,x1),y:clamp(cy,y0,y1),w,h});
    let spare:Bounds|undefined,spareCost=Infinity;
    const valid=(b:Bounds)=>{
      if(separation(b,cx,cy)<halo-.01||separation(b,x,y)<reach-.01)return false;
      // 星点的碰撞区域是圆，不能用外接正方形的空角将经过的标签突然弹开。
      if(occupied.some((o,j)=>j<dots.length?separation(b,o.x,o.y)<o.w/2+gap:intersects(o,b,gap)))return false;
      const path=leader(dot,b);
      const hits=links.some(l=>through(l,b,2))||occupied.some((o,index)=>o!==dot&&through(path,o,index<dots.length?-4:2));
      const crossing=links.some(l=>crosses(l,path));
      if(!hits&&!crossing)return true;
      // 确实无无遮挡位置时仍保留完整项目名，优先选择仅有引线相交的近位。
      const cost=(hits?10000:0)+Math.hypot(b.x-x,b.y-y);
      if(cost<spareCost){spareCost=cost;spare=b}
      return false;
    };
    // 在右侧半圈计算标签轨迹，左侧由中心对称得到。标签在长轴两端走外侧，
    // 在短轴两端走球体上、下方，两侧可用高度独立受页脚和窗口上沿约束。
    const flip=Math.cos(dot.t)<0?-1:1;
    const t=Math.atan2(flip*Math.sin(dot.t),flip*Math.cos(dot.t))/rad;
    const span=Math.min(Math.max(325*scale,sideClearance(scale,unit)+w/2),flip>0?x1-cx:cx-x0);
    const height=Math.max(248*scale,halo+h/2+.1);
    const up=Math.min(height,flip>0?cy-y0:y1-cy);
    const down=Math.min(height,flip>0?y1-cy:cy-y0);
    const raw=1.5*Math.cos(dot.t)*flip;
    const u=raw-ramp(raw-1,.06);
    const bx=cx+flip*u*span;
    // 在倾斜椭圆的侧面先穿过相邻两星之间的空隙，再向另半圈展开。
    const mid=clamp(-146*scale+h/2+reach+8*unit,-.36*up,.1*up);
    const z=-up+(mid+up)*(ramp(t+60,4)-ramp(t+32,4))/28
      +(down-mid)*(ramp(t+32,4)-ramp(t-60,4))/92;
    const by=cy+flip*z;
    const primary=candidate(bx,by);
    if(valid(primary))dot.label=primary;
    const distance=reach+(Math.abs(nx)*w+Math.abs(ny)*h)/2;
    const step=Math.max(20*unit,(Math.abs(tx)*w+Math.abs(ty)*h)*.38);
    near:for(const extra of [0,h+gap,2*(h+gap),3*(h+gap),4*(h+gap)]){
      if(dot.label)break;
      for(const k of [0,1,-1,2,-2,3,-3]){
        const test=candidate(x+nx*(distance+extra)+tx*step*k,y+ny*(distance+extra)+ty*step*k);
        if(valid(test)){dot.label=test;break near}
      }
    }
    if(!dot.label){
      // 空位的边界来自相邻节点或已放置的标签。按距离择近，避免固定步长漏过窄缝。
      const xs=[x0,x1,clamp(x,x0,x1),bx],ys=[y0,y1,clamp(y,y0,y1),
        clamp(cy-halo-h/2-1,y0,y1),clamp(cy+halo+h/2+1,y0,y1)];
      for(const b of occupied){
        for(const sign of [-1,1]){
          xs.push(clamp(b.x+sign*((b.w+w)/2+gap+.1),x0,x1));
          ys.push(clamp(b.y+sign*((b.h+h)/2+gap+.1),y0,y1));
        }
      }
      let best=Infinity;
      for(const cx of xs)for(const cy of ys){
        const cost=(cx-x)**2+(cy-y)**2;
        if(cost<best&&valid({x:cx,y:cy,w,h})){dot.label={x:cx,y:cy,w,h};best=cost}
      }
    }
    // 极端长度也保留完整名称和接线，不退化为只能悬停才可见的提示。
    dot.label??=spare??primary;
    occupied.push(dot.label);
    links.push(leader(dot,dot.label));
  }
  return dots;
}
