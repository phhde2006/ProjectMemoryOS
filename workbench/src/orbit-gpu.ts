import orbit from "./art/orbit.json";
import { height, seedDisc, width } from "./orbit-particles";

// 粒子数据只上传一次。每帧传入旋转角，在盘面坐标中旋转、投影并剔除被星球遮住的冰尘。
const orbitVertex = `#version 300 es
precision highp float;
layout(location=0) in vec3 source;
layout(location=1) in vec2 energy;
uniform vec2 spin;
uniform vec2 tilt;
uniform vec2 size;
uniform vec2 center;
uniform vec2 disc;
flat out vec3 kernel;
void main() {
  float u=source.x*spin.x-source.y*spin.y;
  float v=(source.x*spin.y+source.y*spin.x)*disc.x+source.z;
  vec2 pixel=center+2.0*vec2(tilt.x*u-tilt.y*v,tilt.y*u+tilt.x*v);
  if((v<0.0 && u*u+v*v<disc.y) || any(lessThan(pixel,vec2(4.0))) ||
     any(greaterThanEqual(pixel,size-4.0))) {
    gl_Position=vec4(2.0,2.0,0.0,1.0);
    gl_PointSize=1.0;
    kernel=vec3(0.0);
    return;
  }
  float dir=u*energy.x;
  float edge=min(1.0,min((pixel.x-3.0)/60.0,(size.x-pixel.x-3.0)/68.0));
  float intensity=energy.y*(0.68+0.53*dir*dir)*(v<0.0?0.81:1.0)*edge;
  bool bright=energy.y>5.5;
  float sigma=bright?1.27:0.65;
  float diameter=bright?7.0:3.0;
  kernel=vec3(intensity/(6.28318531*sigma*sigma),-0.5/(sigma*sigma),diameter);
  gl_PointSize=diameter;
  gl_Position=vec4((pixel/size*2.0-1.0)*vec2(1.0,-1.0),0.0,1.0);
}`;

const iceFragment = `#version 300 es
precision highp float;
flat in vec3 kernel;
out vec4 dst;
void main() {
  vec2 p=(gl_PointCoord-0.5)*kernel.z;
  dst=vec4(kernel.x*exp(dot(p,p)*kernel.y),0.0,0.0,1.0);
}`;

// 同一像素上的星尘先累加能量，再统一映射为蓝白色。中间纹理和结果都留在显存。
const quadVertex = `#version 300 es
void main() {
  vec2 p=vec2(gl_VertexID==1?3.0:-1.0,gl_VertexID==2?3.0:-1.0);
  gl_Position=vec4(p,0.0,1.0);
}`;
const lightFragment = `#version 300 es
precision highp float;
uniform highp sampler2D light;
out vec4 color;
void main() {
  float v=texelFetch(light,ivec2(gl_FragCoord.xy),0).r;
  float white=pow(clamp((v-0.09)/1.25,0.0,1.0),0.72);
  vec3 rgb=(vec3(134.0,188.0,244.0)+vec3(109.0,62.0,11.0)*white)/255.0;
  float alpha=0.99216*(1.0-exp(-v*1.55));
  color=vec4(rgb*alpha,alpha);
}`;

export interface GpuDisc {
  adapter:string;
  draw:(angle:number)=>boolean;
  dispose:()=>void;
}

function deviceName(gl:WebGL2RenderingContext) {
  const ext=gl.getExtension("WEBGL_debug_renderer_info");
  const raw=String(gl.getParameter(ext?ext.UNMASKED_RENDERER_WEBGL:gl.RENDERER)??"").trim();
  if(/swiftshader|llvmpipe|softpipe|software|microsoft basic|warp\b|swrast|lavapipe/i.test(raw))return null;
  // 每次创建渲染上下文时读取实际适配器。隐私模式可能仅返回通用名称，此时省略型号。
  const model=raw.replace(/^ANGLE \([^,]*,\s*/i,"")
    .replace(/^ANGLE \((.*)\)$/i,"$1")
    .split(/\s+(?:\(0x|Direct3D|OpenGL|Vulkan)|,\s*/i)[0].trim();
  if(!model||/^(?:WebKit(?: WebGL)?|WebGL(?: \d(?:\.\d)?)?|ANGLE|GPU|unknown|default|generic|masked|NVIDIA|AMD|Intel|Apple|Google Inc\.?)$/i.test(model))return "";
  return model.slice(0,96);
}

export function gpuDisc(canvas:HTMLCanvasElement,onLoss:()=>void):GpuDisc|null {
  canvas.width=width;
  canvas.height=height;
  let gl:WebGL2RenderingContext|null;
  try {
    gl=canvas.getContext("webgl2",{
      alpha:true,antialias:false,depth:false,stencil:false,premultipliedAlpha:true,
      failIfMajorPerformanceCaveat:true,powerPreference:"high-performance",
    });
  } catch {return null}
  if(!gl)return null;
  const g=gl;
  const release:(()=>void)[]=[];
  let disposed=false;
  function dispose(){
    if(disposed)return;
    disposed=true;
    canvas.removeEventListener("webglcontextlost",onLoss);
    if(g.isContextLost())return;
    for(const free of release.reverse())free();
    g.getExtension("WEBGL_lose_context")?.loseContext();
  }
  function program(vertex:string,fragment:string){
    const p=g.createProgram();
    if(!p)throw Error();
    release.push(()=>g.deleteProgram(p));
    for(const [type,src] of [[g.VERTEX_SHADER,vertex],[g.FRAGMENT_SHADER,fragment]] as const){
      const shader=g.createShader(type);
      if(!shader)throw Error();
      g.shaderSource(shader,src);
      g.compileShader(shader);
      g.attachShader(p,shader);
      g.deleteShader(shader);
    }
    g.linkProgram(p);
    if(!g.getProgramParameter(p,g.LINK_STATUS))throw Error();
    return p;
  }
  try {
    const adapter=deviceName(g);
    if(adapter===null||g.getParameter(g.ALIASED_POINT_SIZE_RANGE)[1]<7||
       !(g.getExtension("EXT_color_buffer_float")||g.getExtension("EXT_color_buffer_half_float")))throw Error();
    const ice=program(orbitVertex,iceFragment),light=program(quadVertex,lightFragment);
    const texture=g.createTexture(),frame=g.createFramebuffer(),buffer=g.createBuffer();
    release.push(()=>g.deleteTexture(texture),()=>g.deleteFramebuffer(frame),()=>g.deleteBuffer(buffer));
    if(!texture||!frame||!buffer)throw Error();
    g.bindTexture(g.TEXTURE_2D,texture);
    g.texParameteri(g.TEXTURE_2D,g.TEXTURE_MIN_FILTER,g.NEAREST);
    g.texParameteri(g.TEXTURE_2D,g.TEXTURE_MAG_FILTER,g.NEAREST);
    g.texStorage2D(g.TEXTURE_2D,1,g.R16F,width,height);
    g.bindFramebuffer(g.FRAMEBUFFER,frame);
    g.framebufferTexture2D(g.FRAMEBUFFER,g.COLOR_ATTACHMENT0,g.TEXTURE_2D,texture,0);
    if(g.checkFramebufferStatus(g.FRAMEBUFFER)!==g.FRAMEBUFFER_COMPLETE)throw Error();
    const points=seedDisc();
    g.bindBuffer(g.ARRAY_BUFFER,buffer);
    g.bufferData(g.ARRAY_BUFFER,points,g.STATIC_DRAW);
    g.vertexAttribPointer(0,3,g.FLOAT,false,20,0);
    g.vertexAttribPointer(1,2,g.FLOAT,false,20,12);
    g.enableVertexAttribArray(0);
    g.enableVertexAttribArray(1);
    g.useProgram(ice);
    const spin=g.getUniformLocation(ice,"spin"),tilt=orbit.tilt*Math.PI/180;
    g.uniform2f(g.getUniformLocation(ice,"tilt"),Math.cos(tilt),Math.sin(tilt));
    g.uniform2f(g.getUniformLocation(ice,"center"),2*orbit.cx,2*(orbit.cy-96));
    g.uniform2f(g.getUniformLocation(ice,"size"),width,height);
    g.uniform2f(g.getUniformLocation(ice,"disc"),orbit.ry/orbit.rx,(orbit.planetRadius+1)**2);
    g.viewport(0,0,width,height);
    g.blendFunc(g.ONE,g.ONE);
    g.clearColor(0,0,0,0);
    canvas.addEventListener("webglcontextlost",onLoss);
    let checked=false;
    function draw(angle:number){
      if(disposed||g.isContextLost())return false;
      const theta=angle*Math.PI/180;
      g.useProgram(ice);
      g.bindFramebuffer(g.FRAMEBUFFER,frame);
      g.clear(g.COLOR_BUFFER_BIT);
      g.enable(g.BLEND);
      g.uniform2f(spin,Math.cos(theta),Math.sin(theta));
      g.drawArrays(g.POINTS,0,points.length/5);
      g.disable(g.BLEND);
      g.bindFramebuffer(g.FRAMEBUFFER,null);
      g.useProgram(light);
      g.drawArrays(g.TRIANGLES,0,3);
      if(!checked){
        checked=true;
        return g.getError()===g.NO_ERROR;
      }
      return true;
    }
    return {adapter,draw,dispose};
  } catch {
    dispose();
    return null;
  }
}
