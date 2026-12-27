// Cameras use a right-handed basis. X is east, Z is south, Y is up.
function camera(eye,back,vertical,ratio,perspective,far,inverted=false) {
  const side=Math.hypot(back[0],back[2])<1e-8?[1,0,0]:norm(cross([0,1,0],back));
  const right=inverted?mul(side,-1):side, up=norm(cross(back,right));
  const near=.045, w=vertical*ratio;
  const x=mul(right,1/w), y=mul(up,1/vertical), z=mul(back,(perspective?far+near:2)/(near-far));
  const d=perspective?mul(back,-1):[0,0,0], bias=perspective?2*far*near/(near-far):(far+near)/(near-far);
  const matrix=new Float32Array([
    x[0],y[0],z[0],d[0], x[1],y[1],z[1],d[1], x[2],y[2],z[2],d[2],
    -dot(x,eye),-dot(y,eye),bias-dot(z,eye),perspective?dot(back,eye):1
  ]);
  function ray(u,v) {
    const offset=add(mul(right,u*w),mul(up,v*vertical));
    return perspective?[eye,norm(sub(offset,back))]:[add(eye,offset),mul(back,-1)];
  }
  function project(p) {
    const v=sub(p,eye), t=-dot(v,back);
    if (t<near) return null;
    const k=perspective?t:1;
    return [dot(v,right)/(w*k),dot(v,up)/(vertical*k)];
  }
  return {matrix,eye,back,right,up,w,vertical,perspective,ray,project};
}
const VS = `#version 300 es
layout(location=0) in vec3 position;
layout(location=1) in vec3 normal;
layout(location=2) in vec2 uv;
layout(location=3) in vec3 ink;
layout(location=4) in vec4 info;
layout(location=5) in vec4 style;
uniform mat4 vp;
flat out highp uint faceIndex;
out vec3 p,n,base;
out vec4 detail;
out vec2 st;
out vec4 f;
void main() {
  p=position;n=normal;st=uv;base=ink;f=info;detail=style;
  faceIndex=uint(gl_VertexID)/4u;
  gl_Position=vp*vec4(position,1.);
}`;
const TEXTURE = `
uniform sampler2D atlas;
uniform vec2 tiles;
vec4 texel(vec2 coord,float slot){
  if(slot<-.5) return vec4(1.);
  float col=tiles.x, unit=tiles.y, i=floor(slot+.5);
  vec2 cell=vec2(mod(i,col),floor(i/col));
  vec2 xy=cell*1.5+.25+clamp(coord,vec2(.002),vec2(.998));
  return texture(atlas,xy/(col*1.5));
}`;
// Resolve a face using the exact same vertex positions, projection, UVs and cutout test as the visible pass.
const ID_FS = `#version 300 es
precision highp float;
precision highp int;
in vec2 st;
in vec4 f;
flat in uint faceIndex;
uniform uint first;
out vec4 frag;
${TEXTURE}
void main(){
  if(texel(st,f.x).a<.11) discard;
  uint id=first+faceIndex;
  frag=vec4(float(id&255u),float((id>>8u)&255u),float((id>>16u)&255u),255.)/255.;
}`;
const SHADOW_FS = `#version 300 es
precision highp float;
in vec2 st;
in vec4 f;
${TEXTURE}
void main() {
  if(texel(st,f.x).a < .55) discard;
}`;
const SHADE = `
uniform mat4 sun;
uniform highp sampler2DShadow shadowMap;
uniform float shadowStep, night;
float sunlight(vec3 p, float bias) {
  vec3 q = (sun*vec4(p,1.)).xyz*.5+.5;
  if(q.x<=.002 || q.y<=.002 || q.x>=.998 || q.y>=.998 || q.z>=1. || q.z<=0.) return 1.;
  float value=0.;
  for(int i=-1;i<=1;i++)for(int j=-1;j<=1;j++){
    vec2 off=vec2(float(i),float(j))*shadowStep*1.25;
    value+=texture(shadowMap,vec3(q.xy+off,q.z-bias));
  }
  return value/9.;
}`;
const FS = `#version 300 es
precision highp float;
in vec3 p,n,base;
in vec4 detail;
in vec2 st;
in vec4 f;
uniform vec3 lightDir,eye;
uniform float playerView, underwater;
uniform bool clay;
out vec4 frag;
${TEXTURE}
${SHADE}
float hash(vec2 v){return fract(52.982*fract(dot(v,vec2(.06711056,.00583715))));}
void main(){
  vec3 N=normalize(n);
  vec4 t=texel(st,f.x);
  if(t.a<.11) discard;
  float ao=f.y, local=f.z, alpha=f.w;
  float emit=detail.x, style=detail.y;
  vec3 albedo=t.rgb*base;
  float diffuse=max(0.,dot(N,lightDir));
  float shadow=sunlight(p+N*.012,.00024+.00040*(1.-diffuse));
  float sky=clamp(.54+.4*N.y+.08*N.z,0.,1.);
  vec3 sunRGB=vec3(1.,.94,.79)*diffuse*shadow;
  vec3 ambient=mix(vec3(.57,.58,.64),vec3(.77,.83,.87),sky);
  vec3 daylight=ambient*mix(.67,1.,detail.w)+.49*sunRGB;
  daylight*=mix(1.,.90,playerView);
  vec3 moonlight=vec3(.28,.39,.60)*(.70+.44*sky)+vec3(.24,.31,.36)*diffuse*shadow;
  vec3 light=mix(daylight,moonlight*mix(.48,1.,detail.w),night);
  light+=vec3(1.0,.68,.38)*pow(local,2.25)*(.22+night*1.07+.26*(1.-detail.w));
  light*=mix(.95,1.04,detail.z)*ao;
  if(f.x<-.5){
    vec2 cell=floor(st*16.);
    float bit=hash(cell+floor(p.y)*29.);
    albedo*=.96+.08*bit;
    if(style>.5 && style<1.5) albedo*=.9+.15*hash(vec2(cell.y,floor(cell.x*.18)));
    if(style>2.5) albedo*=.80+.32*bit;
    if(style>1.5 && style<2.5){
      vec2 wave=floor(p.xz*vec2(2.,11.));
      float ripple=step(.89,hash(wave));
      albedo+=ripple*vec3(.10,.15,.14);
      albedo+=vec3(.055,.078,.084)*max(0.,N.y);
    }
    // A soft lip keeps individual blocks legible without an all-over wireframe.
    vec2 edge=abs(st-.5)*2.;
    albedo*=1.-.068*smoothstep(.920,1.,max(edge.x,edge.y));
    albedo+=vec3(.054)*smoothstep(.94,1.,1.-st.y);
  }
  vec3 color=albedo*light;
  float hot=smoothstep(.16,.95,max(albedo.r,max(albedo.g,albedo.b)));
  color=mix(color,albedo*(1.08+.14*night)+vec3(.11,.064,.023)*hot,emit*hot*.96);
  color=(color-.35)*1.055+.35;
  if(style>1.5 && style<2.5) color=mix(color,vec3(.63,.82,.86),.10*(1.-night));
  vec3 shoulder=max(color-vec3(.76),vec3(0.));
  color=min(color,vec3(.76))+.24*(1.-exp(-shoulder/.24));
  if(clay){
    float v=(.46+.215*sky+.28*diffuse*shadow)*ao;
    color=vec3(v);
  }else if(underwater>.5){
    float depth=distance(p,eye);
    color*=mix(vec3(1.),vec3(.55,.89,1.),1.-exp(-.13*depth));
    color=mix(color,vec3(.06,.32,.47)*(1.-.64*night),1.-exp(-.048*depth));
  }
  frag=vec4(max(color,vec3(.012)),clay?1.:alpha*t.a);
}`;
const SKY_VS=`#version 300 es
out vec2 coord;
void main(){
  coord=vec2(float((gl_VertexID<<1)&2),float(gl_VertexID&2))*2.-1.;
  gl_Position=vec4(coord,0.,1.);
}`;
const SKY_FS=`#version 300 es
precision highp float;
in vec2 coord;
out vec4 frag;
uniform vec3 eye, dx, dy, back, size;
uniform float gridOn, persp;
${SHADE}
void main(){
  vec3 offset=dx*coord.x+dy*coord.y;
  vec3 o=eye+offset*(1.-persp), d=-back+offset*persp;
  vec2 grad=coord*vec2(.8,.6)-vec2(-.08,.08);
  vec3 paper=mix(vec3(.963,.970,.959),vec3(.795,.848,.869),smoothstep(.1,1.35,length(grad)));
  paper+=vec3(.024,.014,.004)*coord.y;
  vec3 nightSky=mix(vec3(.129,.190,.281),vec3(.045,.074,.122),smoothstep(.06,1.3,length(grad)));
  vec3 col=mix(paper,nightSky,night);
  if(persp>.5){
    float altitude=normalize(d).y;
    vec3 air=mix(vec3(.71,.82,.98),vec3(.36,.56,.95),smoothstep(-.20,.85,altitude));
    vec3 dark=mix(vec3(.11,.16,.255),vec3(.026,.046,.100),smoothstep(-.2,.8,altitude));
    col=mix(air,dark,night);
  }
  float t=(-.04-o.y)/min(d.y,-.0001);
  vec3 p=o+d*t;
  vec2 dist=(p.xz/size.xz-.5)*2.;
  float radial=dot(dist,dist);
  vec2 lines=abs(fract(p.xz-.5)-.5)/max(fwidth(p.xz),vec2(.001));
  if(d.y<-.001 && t>0. && radial<18. && (persp<.5 || gridOn>.5)){
    float ao=.18*exp(-radial*.65);
    float shadow=(1.-sunlight(p,.0002))*.16*(1.-night*.35);
    float line=(1.-min(min(lines.x,lines.y),1.))*gridOn*exp(-radial*.23);
    col-=mix(vec3(.42,.45,.48),vec3(.13,.16,.19),night)*(ao+shadow);
    col+=mix(vec3(-.14),vec3(.15),night)*line;
  }
  frag=vec4(col,1.);
}`;

class Renderer {
  constructor(canvas,texture) {
    const gl=this.gl=canvas.getContext("webgl2",{antialias:true,alpha:false,preserveDrawingBuffer:true});
    if(!gl) throw Error("当前浏览器无法使用 WebGL 2，请在支持硬件加速的浏览器中打开。");
    function program(vs,fs){
      const prog=gl.createProgram();
      for (const [type,source] of [[gl.VERTEX_SHADER,vs],[gl.FRAGMENT_SHADER,fs]]) {
        const sh=gl.createShader(type);
        gl.shaderSource(sh,source); gl.compileShader(sh);
        if(!gl.getShaderParameter(sh,gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(sh));
        gl.attachShader(prog,sh); gl.deleteShader(sh);
      }
      gl.linkProgram(prog);
      if(!gl.getProgramParameter(prog,gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(prog));
      const uniforms={};
      for(let i=0;i<gl.getProgramParameter(prog,gl.ACTIVE_UNIFORMS);i++){
        const name=gl.getActiveUniform(prog,i).name;
        uniforms[name]=gl.getUniformLocation(prog,name);
      }
      return {prog,u:uniforms};
    }
    this.material=program(VS,FS);
    this.idProgram=program(VS,ID_FS);
    this.idBuffer=gl.createFramebuffer();
    this.idColor=gl.createRenderbuffer();this.idDepth=gl.createRenderbuffer();
    this.depth=program(VS,SHADOW_FS);
    this.sky=program(SKY_VS,SKY_FS);
    this.vao=[];
    this.tiles=[texture.columns,texture.unit];
    const map=gl.createTexture();
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D,map);
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,texture.atlas);
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAX_LEVEL,Math.log2(texture.unit)-2);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.NEAREST_MIPMAP_LINEAR);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.NEAREST);
    const dim=this.dim=Math.min(2048,gl.getParameter(gl.MAX_TEXTURE_SIZE));
    const shadow=gl.createTexture();
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D,shadow);
    gl.texImage2D(gl.TEXTURE_2D,0,gl.DEPTH_COMPONENT24,dim,dim,0,gl.DEPTH_COMPONENT,gl.UNSIGNED_INT,null);
    for (const [param,value] of [[gl.TEXTURE_MIN_FILTER,gl.LINEAR],[gl.TEXTURE_MAG_FILTER,gl.LINEAR],
      [gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE],[gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE],
      [gl.TEXTURE_COMPARE_MODE,gl.COMPARE_REF_TO_TEXTURE],[gl.TEXTURE_COMPARE_FUNC,gl.LEQUAL]])
        gl.texParameteri(gl.TEXTURE_2D,param,value);
    this.fb=gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER,this.fb);
    gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.DEPTH_ATTACHMENT,gl.TEXTURE_2D,shadow,0);
    gl.drawBuffers([gl.NONE]); gl.readBuffer(gl.NONE);
    if(gl.checkFramebufferStatus(gl.FRAMEBUFFER)!==gl.FRAMEBUFFER_COMPLETE) throw Error("阴影缓冲区不可用");
    gl.bindFramebuffer(gl.FRAMEBUFFER,null);
    this.sun=norm([-.57,1,.63]);
    const radius=Math.hypot(sx,sy,sz)*.6;
    this.sunCam=camera(add([sx*.5,sy*.42,sz*.5],mul(this.sun,radius*2)),this.sun,radius,1,false,4*radius);
  }
  load(mesh) {
    const gl=this.gl;
    for(const obj of this.vao) {
      gl.deleteVertexArray(obj.vao); gl.deleteBuffer(obj.vb); gl.deleteBuffer(obj.ib);
    }
    this.vao=[mesh.opaque,mesh.alpha].map(({vertices:buf,ids,normals},layer)=>{
      const vao=gl.createVertexArray(), vb=gl.createBuffer(), ib=gl.createBuffer();
      gl.bindVertexArray(vao);
      gl.bindBuffer(gl.ARRAY_BUFFER,vb);
      gl.bufferData(gl.ARRAY_BUFFER,buf,gl.STATIC_DRAW);
      let offset=0;
      [3,3,2,3,4,4].forEach((count,i)=>{
        gl.enableVertexAttribArray(i);
        gl.vertexAttribPointer(i,count,gl.FLOAT,false,STRIDE*4,offset*4); offset+=count;
      });
      const n=buf.length/(STRIDE*4);
      const indices=new Uint32Array(n*6);
      for(let i=0;i<n;i++){
        const v=4*i, j=6*i;
        indices[j]=v;indices[j+1]=v+1;indices[j+2]=v+2;
        indices[j+3]=v;indices[j+4]=v+2;indices[j+5]=v+3;
      }
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,ib);
      gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,indices,gl.STATIC_DRAW);
      gl.bindVertexArray(null);
      const centers=layer?new Float32Array(n*3):null;
      if(centers)for(let i=0;i<n;i++)for(let axis=0;axis<3;axis++){
        const k=i*4*STRIDE+axis;
        centers[3*i+axis]=(buf[k]+buf[k+2*STRIDE])*.5;
      }
      return {vao,vb,ib,count:indices.length,ids,normals,centers,indices:layer?indices:null};
    });
    gl.bindFramebuffer(gl.FRAMEBUFFER,this.fb);
    gl.viewport(0,0,this.dim,this.dim);
    gl.enable(gl.DEPTH_TEST); gl.disable(gl.BLEND); gl.disable(gl.CULL_FACE);
    gl.clear(gl.DEPTH_BUFFER_BIT);
    gl.useProgram(this.depth.prog);
    gl.uniformMatrix4fv(this.depth.u.vp,false,this.sunCam.matrix);
    gl.uniform1i(this.depth.u.atlas,0);
    gl.uniform2fv(this.depth.u.tiles,this.tiles);
    this.draw(0);
    gl.bindFramebuffer(gl.FRAMEBUFFER,null);
    this.count=mesh.count;
  }
  draw(i) {
    const gl=this.gl, entry=this.vao[i];
    gl.bindVertexArray(entry.vao);
    gl.drawElements(gl.TRIANGLES,entry.count,gl.UNSIGNED_INT,0);
    gl.bindVertexArray(null);
  }
  sortTransparent(cam){
    const obj=this.vao[1], gl=this.gl;
    if(!obj.count)return;
    const {centers,indices}=obj, count=centers.length/3, depth=new Float32Array(count);
    const order=new Uint32Array(count), [a,b,c]=cam.back;
    for(let i=0,j=0;i<count;i++,j+=3){
      depth[i]=centers[j]*a+centers[j+1]*b+centers[j+2]*c;
      order[i]=i;
    }
    order.sort((i,j)=>depth[i]-depth[j]);
    for(let i=0;i<count;i++){
      const v=order[i]*4, j=i*6;
      indices[j]=v;indices[j+1]=v+1;indices[j+2]=v+2;
      indices[j+3]=v;indices[j+4]=v+2;indices[j+5]=v+3;
    }
    gl.bindVertexArray(obj.vao);gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,obj.ib);
    gl.bufferSubData(gl.ELEMENT_ARRAY_BUFFER,0,indices);gl.bindVertexArray(null);
  }
  faceBuffer(cam,one=null,through=false){
    const gl=this.gl, w=gl.canvas.width,h=gl.canvas.height;
    gl.bindFramebuffer(gl.FRAMEBUFFER,this.idBuffer);
    if(this.idWidth!==w||this.idHeight!==h) {
      this.idWidth=w;this.idHeight=h;
      for(const [obj,format,slot] of [[this.idColor,gl.RGBA8,gl.COLOR_ATTACHMENT0],
                                      [this.idDepth,gl.DEPTH_COMPONENT24,gl.DEPTH_ATTACHMENT]]){
        gl.bindRenderbuffer(gl.RENDERBUFFER,obj);gl.renderbufferStorage(gl.RENDERBUFFER,format,w,h);
        gl.framebufferRenderbuffer(gl.FRAMEBUFFER,slot,gl.RENDERBUFFER,obj);
      }
      if(gl.checkFramebufferStatus(gl.FRAMEBUFFER)!==gl.FRAMEBUFFER_COMPLETE) throw Error("像素定位缓冲区不可用");
    }
    gl.viewport(0,0,w,h);gl.disable(gl.BLEND);gl.disable(gl.DITHER);
    gl.enable(gl.DEPTH_TEST);gl.depthMask(true);
    const x=one?one[0]:0,y=one?h-1-one[1]:0;
    if(one){gl.enable(gl.SCISSOR_TEST);gl.scissor(x,y,1,1);}
    gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
    const {prog,u}=this.idProgram;
    gl.useProgram(prog); gl.uniformMatrix4fv(u.vp,false,cam.matrix);
    gl.uniform1i(u.atlas,0); gl.uniform2fv(u.tiles,this.tiles);
    gl.enable(gl.CULL_FACE); gl.cullFace(gl.BACK);
    gl.uniform1ui(u.first,1); this.draw(0);
    gl.disable(gl.CULL_FACE);
    if(!through){gl.uniform1ui(u.first,1+this.vao[0].ids.length);this.draw(1);}
    const pixels=new Uint8Array(one?4:4*w*h);
    gl.readPixels(x,y,one?1:w,one?1:h,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
    gl.disable(gl.SCISSOR_TEST);gl.enable(gl.DITHER);gl.bindFramebuffer(gl.FRAMEBUFFER,null);
    return pixels;
  }
  hit(cam,x,y,through=false){
    const p=this.faceBuffer(cam,[x,y],through);
    let i=(p[0]+256*p[1]+65536*p[2])-1;
    if(i<0)return null;
    const b=i<this.vao[0].ids.length?this.vao[0]:this.vao[1];
    if(b===this.vao[1])i-=this.vao[0].ids.length;
    return {index:b.ids[i]-1,normal:[0,10,20].map(k=>(((b.normals[i]>>>k)&1023)-511)/511)};
  }
  pixelRuns(cam,through=false){
    const p=this.faceBuffer(cam,null,through), w=this.idWidth,h=this.idHeight;
    const first=this.vao[0],second=this.vao[1],boundary=first.ids.length;
    let values=new Uint32Array(65536),length=0;
    // [pixel count, local linear voxel + 1, surface normal SNORM 10:10:10], top row first.
    for(let y=h-1;y>=0;--y){
      let previous=-1,normal=-1;
      for(let x=0,k=4*w*y;x<w;x++,k+=4){
        let i=p[k]+256*p[k+1]+65536*p[k+2]-1;
        const buf=i<boundary?first:second;
        if(i>=boundary)i-=boundary;
        const cell=i<0?0:buf.ids[i], n=i<0?0:buf.normals[i];
        if(cell===undefined)throw Error("像素 ID 读取失败");
        if(cell===previous && n===normal){values[length-3]++;continue;}
        if(length+3>values.length){
          const bigger=new Uint32Array(2*values.length);bigger.set(values);values=bigger;
        }
        values[length++]=1;values[length++]=previous=cell;values[length++]=normal=n;
      }
    }
    const bytes=new Uint8Array(values.buffer,0,length*4);
    const parts=[];
    for(let i=0;i<bytes.length;i+=24576)parts.push(btoa(String.fromCharCode(...bytes.subarray(i,i+24576))));
    return parts.join("");
  }
  render(cam,night,gridOn,clay=false){
    const gl=this.gl;
    gl.viewport(0,0,gl.canvas.width,gl.canvas.height);
    gl.depthMask(true);
    gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
    gl.disable(gl.DEPTH_TEST);gl.disable(gl.BLEND);gl.disable(gl.CULL_FACE);
    const use=program=>{
      const u=program.u;
      gl.useProgram(program.prog);
      gl.uniformMatrix4fv(u.sun,false,this.sunCam.matrix);
      gl.uniform1i(u.shadowMap,1);gl.uniform1f(u.shadowStep,1/this.dim);
      gl.uniform1f(u.night,+night);gl.uniform3fv(u.eye,cam.eye);
      return u;
    };
    const sky=use(this.sky);
    gl.uniform3fv(sky.dx,mul(cam.right,cam.w));gl.uniform3fv(sky.dy,mul(cam.up,cam.vertical));
    gl.uniform3fv(sky.back,cam.back);gl.uniform3fv(sky.size,data.size);
    gl.uniform1f(sky.gridOn,+gridOn);gl.uniform1f(sky.persp,+cam.perspective);
    gl.drawArrays(gl.TRIANGLES,0,3);
    gl.enable(gl.DEPTH_TEST);
    const u=use(this.material);
    gl.uniform1f(u.playerView,+cam.perspective);
    const submerged=cam.perspective && materials[at(...cam.eye.map(Math.floor))]?.water;
    gl.uniform1f(u.underwater,submerged?1:0);
    gl.uniform1i(u.clay,+clay);
    gl.uniformMatrix4fv(u.vp,false,cam.matrix);
    gl.uniform3fv(u.lightDir,this.sun);
    gl.uniform1i(u.atlas,0);
    gl.uniform2fv(u.tiles,this.tiles);
    gl.enable(gl.CULL_FACE); gl.cullFace(gl.BACK);
    this.draw(0);
    gl.disable(gl.CULL_FACE);
    if(clay){this.draw(1);return;}
    this.sortTransparent(cam);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);
    gl.depthMask(false);
    this.draw(1);
    gl.depthMask(true); gl.disable(gl.BLEND);
  }
}
