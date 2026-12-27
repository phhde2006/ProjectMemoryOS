import orbit from "./art/orbit.json";
import { discHeight } from "./orbit-layout";

// 与离线环带的冰尘分布一致。所有颗粒绕同一盘面法线转动，再投影成圆形亮斑。
// 在投影时剔除球体背面的颗粒，以单张透明画布完成前后遮挡，不旋转整张位图。
const bands=[
  [202,1.15,920,1.34,.19],[214,4.65,1570,1.50,.3],[230,1.22,846,1.75,.28],
  [244,6.2,4760,1.86,.60],[259,7.0,7150,2.84,.91],[271,1.54,1340,2.06,.54],
  [287,4.05,3840,2.12,.46],[299,7.80,6520,2.51,.91],[312,2.65,1680,1.83,.82],
  [325,8.10,2370,1.28,1.5],[341,13.2,1680,.85,3.6],[294,51.4,3850,.83,15],
  [317,56.6,1900,.47,29],[293,44,820,6.5,11],[204,3.7,275,9.5,1],
  [350,42,650,2.8,10],[293,46,222,26,11],[346,38,175,13,9],[300,54,46,40,13],
];
// 画布在星球两侧各覆盖 460 个设计单位，按双倍分辨率投影。
export const width=1840,height=discHeight*2;
const slope=orbit.ry/orbit.rx;
const tilt=orbit.tilt*Math.PI/180,c=Math.cos(tilt),s=Math.sin(tilt);

let cachedDisc:Float32Array|undefined;
export function seedDisc(){
  if(cachedDisc)return cachedDisc;
  let seed=20261226;
  const uniform=()=>((seed=(Math.imul(seed,1664525)+1013904223)>>>0)+.5)/4294967296;
  const normal=()=>Math.sqrt(-2*Math.log(uniform()))*Math.cos(Math.PI*2*uniform());
  const points=new Float32Array(bands.reduce((n,b)=>n+2*b[2],0)*5);
  let index=0;
  for(const [i,[center,spread,count,lum,thickness]] of bands.entries()){
    for(let k=0;k<count*2;k++){
      const phi=uniform()*Math.PI*2,radius=Math.max(1,center+spread*normal());
      const gap=radius>277&&radius<281 ? 0.35 : radius>292&&radius<294 ? 0.46 : 1;
      points[index++]=radius*Math.cos(phi);
      points[index++]=radius*Math.sin(phi);
      points[index++]=normal()*thickness;
      points[index++]=1/radius;
      points[index++]=lum*Math.exp(-.4+.91*normal())*gap*(i>=13 ? 0.85 : 1+.12*Math.sin(13*phi)+.13*Math.cos(5*phi+1.7));
    }
  }
  cachedDisc=points;
  return points;
}

// 重用八分之一像素步长的点扩散核，拖动时只做坐标投影和能量累加。
function kernels(size:number,sigma:number){
  const radius=(size-1)/2,weights=new Float32Array(64*size*size);
  for(let fy=0;fy<8;fy++)for(let fx=0;fx<8;fx++){
    const start=(8*fy+fx)*size*size;
    let sum=0;
    for(let j=0;j<size;j++)for(let i=0;i<size;i++){
      const x=i-radius-(fx-3.5)/8,y=j-radius-(fy-3.5)/8;
      const value=Math.exp(-(x*x+y*y)/(2*sigma*sigma));
      weights[start+j*size+i]=value;
      sum+=value;
    }
    for(let j=0;j<size*size;j++)weights[start+j]/=sum;
  }
  return weights;
}

export function cpuDisc(canvas:HTMLCanvasElement){
  canvas.width=width;
  canvas.height=height;
  const ctx=canvas.getContext("2d",{alpha:true});
  if(!ctx)return null;
  const points=seedDisc(),small=kernels(3,.65),large=kernels(7,1.27);
  const intensity=new Float32Array(width*height);
  const image=new ImageData(width,height);
  const colors=new Uint32Array(image.data.buffer),palette=new Uint32Array(1024);
  for(let i=0;i<palette.length;i++){
    const v=i/160,white=Math.min(1,Math.max(0,(v-.09)/1.25))**.72;
    const a=Math.round(253*(1-Math.exp(-v*1.55)));
    const red=Math.round(134+109*white),green=Math.round(188+62*white),blue=Math.round(244+11*white);
    palette[i]=(a<<24)|(blue<<16)|(green<<8)|red;
  }
  const occluded=(orbit.planetRadius+1)**2;
  return (angle:number)=>{
    const theta=angle*Math.PI/180,co=Math.cos(theta),si=Math.sin(theta);
    intensity.fill(0);
    for(let n=0;n<points.length;n+=5){
      const u=points[n]*co-points[n+1]*si;
      const v=(points[n]*si+points[n+1]*co)*slope+points[n+2];
      if(v<0&&u*u+v*v<occluded)continue;
      const x=width/2+2*(c*u-s*v),y=height/2+2*(s*u+c*v);
      if(x<4||x>=width-4||y<4||y>=height-4)continue;
      const ix=x|0,iy=y|0;
      const direction=u*points[n+3];
      const energy=points[n+4]*(.68+.53*direction*direction)*(v<0 ? 0.81 : 1);
      const bright=points[n+4]>5.5,dim=bright?7:3,half=bright?3:1,kernel=bright?large:small;
      let offset=(((y-iy)*8|0)*8+((x-ix)*8|0))*dim*dim;
      for(let j=-half;j<=half;j++){
        let target=(iy+j)*width+ix-half;
        for(let i=0;i<dim;i++)intensity[target++]+=energy*kernel[offset++];
      }
    }
    for(let k=0;k<colors.length;k++)colors[k]=palette[Math.min(1023,intensity[k]*160|0)];
    ctx.putImageData(image,0,0);
    return true;
  };
}
