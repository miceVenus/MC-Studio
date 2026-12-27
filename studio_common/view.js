/* Local 3D review. All geometry uses a right-handed, Y-up world. */
(function(root){
 'use strict';
 const {mix,mul,add,sub,norm,cross,rad,color,TAU,clamp,basis}=StudioCore;
 const STRIDE=10;
 class Mesh {
   constructor(size=1024){this.data=new Float32Array(size*STRIDE);this.n=0;this.version=0;}
   reset(){this.n=0;this.version++;return this;}
   vertex(p,k,a=1,u=0,v=0,m=0){
     if(this.n+STRIDE>this.data.length){
       const b=new Float32Array(this.data.length*2);b.set(this.data);this.data=b;
     }
     const b=this.data;let i=this.n;
     b[i++]=p[0];b[i++]=p[1];b[i++]=p[2];b[i++]=k[0];b[i++]=k[1];b[i++]=k[2];
     b[i++]=a;b[i++]=u;b[i++]=v;b[i++]=m;
     this.n=i;
   }
   tri(p,q,r,k,a=1){this.vertex(p,k,a);this.vertex(q,k,a);this.vertex(r,k,a);}
   quad(p,q,r,s,k,a=1){this.tri(p,q,r,k,a);this.tri(p,r,s,k,a);}
   panel(p,q,r,s,colors,alpha=1){
     for(const i of [0,1,2,0,2,3])this.vertex([p,q,r,s][i],colors[i],alpha);
   }
   sprite(p,r,u,k,a,kind=1){
     const P=sub(sub(p,r),u),Q=add(sub(p,u),r),R=add(add(p,r),u),S=add(sub(p,r),u);
     this.vertex(P,k,a,-1,-1,kind);this.vertex(Q,k,a,1,-1,kind);this.vertex(R,k,a,1,1,kind);
     this.vertex(P,k,a,-1,-1,kind);this.vertex(R,k,a,1,1,kind);this.vertex(S,k,a,-1,1,kind);
   }
   box(x,y,z,w,h,d,k,a=1,bottom=false){
     const p=[x,y+h,z],q=[x+w,y+h,z],r=[x+w,y+h,z+d],s=[x,y+h,z+d];
     const m=[x,y,z],n=[x+w,y,z],u=[x+w,y,z+d],v=[x,y,z+d];
     this.quad(p,q,r,s,k,a);this.quad(p,m,n,q,mul(k,.55),a);this.quad(q,n,u,r,mul(k,.68),a);
     this.quad(s,r,u,v,mul(k,.79),a);this.quad(s,v,m,p,mul(k,.52),a);
     if(bottom)this.quad(m,n,u,v,mul(k,.42),a);
   }
   ribbon(p,q,offset,k,a){
     this.quad(sub(p,offset),add(p,offset),add(q,offset),sub(q,offset),k,a);
   }
   tube(p,q,radius,k,a=1,sides=5,taper=1){
     const dir=norm(sub(q,p)),r=norm(cross(dir,Math.abs(dir[1])>.99?[1,0,0]:[0,1,0])),u=cross(r,dir);
     let prev=mul(r,radius);
     for(let i=1;i<=sides;i++){
       const f=TAU*i/sides;
       const now=add(mul(r,Math.cos(f)*radius),mul(u,Math.sin(f)*radius));
       this.quad(add(p,prev),add(q,mul(prev,taper)),add(q,mul(now,taper)),add(p,now),
         mul(k,.8+.2*Math.cos(f)),a);prev=now;
     }
   }
 }
 const vs=`#version 300 es
 layout(location=0) in vec3 pos;
 layout(location=1) in vec4 tint;
 layout(location=2) in vec3 coords;
 uniform vec3 eye,right,up,dir;
 uniform vec2 scale,clip;
 out vec4 color;
 out vec3 uv;
 out float depth;
 void main(){
   vec3 d=pos-eye;
   float z=dot(dir,d);
   gl_Position=vec4(dot(right,d)*scale.x,dot(up,d)*scale.y,clip.x*z+clip.y,z);
   depth=z; uv=coords; color=tint;
 }`;
 const fs=`#version 300 es
 precision highp float;
 uniform vec3 fog;
 uniform float illumination;
 uniform vec2 range;
 uniform int mode;
 in vec4 color;
 in vec3 uv;
 in float depth;
 out vec4 frag;
 void main(){
   float a=color.a,kind=uv.z;
   vec2 p=abs(uv.xy);
   if(kind>.5){
     float r=dot(p,p);
     if(kind<1.5){a*=max(0.,exp(-r*4.)-.019);}
     else if(kind<2.5){a*=1.-smoothstep(.73,.99,max(p.x,p.y));}
     else if(kind<3.5){a*=max(exp(-r*10.),(1.-smoothstep(.07,.31,min(p.x,p.y)))*max(0.,1.-max(p.x,p.y)));}
     else if(kind<4.5){a*=1.-smoothstep(.65,1.,p.x+p.y);}
     else{a*=1.-smoothstep(.73,1.,r);}
   }
   if(a<.002)discard;
   float f=smoothstep(range.x,range.y,depth);
   frag=mode==2?vec4(color.rgb*a*(1.-f)*.89,1.):vec4(mix(color.rgb*illumination,fog,f),a);
 }`;
 const screenVS=`#version 300 es
 out vec2 uv;
 void main(){
   vec2 p=vec2(float((gl_VertexID<<1)&2),float(gl_VertexID&2));
   uv=p;gl_Position=vec4(p*2.-1.,0.,1.);
 }`;
 const skyFS=`#version 300 es
 precision highp float;
 in vec2 uv;
 uniform vec3 horizon,zenith,dir,right,up;
 uniform vec2 scale;
 uniform vec4 atmosphere;
 uniform float clock,cloudHeight;
 uniform sampler2D skybox;
 uniform int useBox;
 out vec4 frag;
 float hash21(vec2 p){
   vec3 q=fract(vec3(p.xyx)*vec3(.1031,.1030,.0973));q+=dot(q,q.yzx+33.33);return fract((q.x+q.y)*q.z);
 }
 void main(){
   vec2 d=(uv*2.-1.)/scale;
   vec3 ray=normalize(dir+d.x*right+d.y*up);
   vec3 sky=mix(horizon,zenith,smoothstep(-.28,.68,ray.y));
   if(useBox>0)sky=texture(skybox,vec2(atan(ray.z,ray.x)/6.283185+.5,acos(clamp(ray.y,-1.,1.))/3.14159)).rgb;
   float a=atmosphere.z;
   vec3 sun=normalize(vec3(cos(a),sin(a),-.4));
   vec2 dist=vec2(length(ray-sun),length(ray+sun));
   sky+=atmosphere.w*(vec3(1.,.69,.37)*(.4*exp(-dist.x*7.)+.76*(1.-smoothstep(.063,.068,dist.x)))+
     vec3(.66,.8,1.)*(.31*exp(-dist.y*7.)+.72*(1.-smoothstep(.048,.053,dist.y))));
   if(atmosphere.x>.01){
     vec2 q=vec2(atan(ray.x,ray.z),asin(ray.y))*145.;
     float s=hash21(floor(q));float b=length(fract(q)-.5);
     if(s>.986)sky+=vec3(.78,.85,1.)*smoothstep(-.18,.24,ray.y)*atmosphere.x*(1.-smoothstep(.04,.22,b))*(.8+.19*sin(s*8000.+clock*1.4));
   }
   if(atmosphere.y>0.&&ray.y>.008){
     vec2 xy=ray.xz*cloudHeight/ray.y+vec2(clock*.04,0.);
     float m=hash21(floor(xy/vec2(7.,4.)))+.54*hash21(floor(xy/2.))+.22*hash21(floor(xy));
     sky=mix(sky,vec3(.88,.93,1.),atmosphere.y*smoothstep(.9,1.3,m)*smoothstep(0.,.23,ray.y));
   }
   frag=vec4(sky,1.);
 }`;
 const finalFS=`#version 300 es
 precision highp float;
 in vec2 uv;
 uniform sampler2D scene;
 uniform float bloom,vignette,aspect;
 uniform vec4 ripple;
 out vec4 frag;
 void main(){
   vec2 coord=uv;
   if(ripple.w>0.){
     vec2 delta=coord-ripple.xy;delta.x*=aspect;
     float d=length(delta)-ripple.z;
     coord+=normalize(delta+.000001)*sin(d*83.)*exp(-abs(d)*38.)*ripple.w;
   }
   vec3 c=textureLod(scene,coord,0.).rgb;
   if(bloom>.0){
     vec3 a=textureLod(scene,coord,2.7).rgb;
     vec3 b=textureLod(scene,coord,4.5).rgb;
     c+=bloom*(a*a*a*.42+b*b*.33);
   }
   vec2 v=uv*2.-1.;
   c*=1.-vignette*dot(v,v)*.46;
   frag=vec4(c,1.);
 }`;
 class Renderer {
   constructor(canvas){
     this.canvas=canvas;
     const g=this.gl=canvas.getContext('webgl2',{alpha:false,antialias:false,preserveDrawingBuffer:true});
     if(!g)throw Error('需要支持 WebGL 2 的浏览器。请使用启用了硬件加速的 Chrome 或 Edge。');
     this.objects=new Map();
     this.gpu=this.program(vs,fs);
     this.sky=this.program(screenVS,skyFS);this.post=this.program(screenVS,finalFS);
     this.frame=g.createFramebuffer();this.texture=g.createTexture();this.depth=g.createRenderbuffer();
     this.box=g.createTexture();this.hasBox=false;this.draws=0;this.triangles=0;
     g.bindTexture(g.TEXTURE_2D,this.box);
     g.texImage2D(g.TEXTURE_2D,0,g.RGBA,1,1,0,g.RGBA,g.UNSIGNED_BYTE,new Uint8Array(4));
     g.texParameteri(g.TEXTURE_2D,g.TEXTURE_MIN_FILTER,g.LINEAR);
   }
   setBox(image){
     const g=this.gl;this.hasBox=!!image;
     if(image){
       g.bindTexture(g.TEXTURE_2D,this.box);g.texImage2D(g.TEXTURE_2D,0,g.RGBA,g.RGBA,g.UNSIGNED_BYTE,image);
       g.texParameteri(g.TEXTURE_2D,g.TEXTURE_WRAP_T,g.CLAMP_TO_EDGE);
     }
   }
   program(v,f){
     const g=this.gl,p=g.createProgram();
     for(const [type,source] of [[g.VERTEX_SHADER,v],[g.FRAGMENT_SHADER,f]]){
       const s=g.createShader(type);
       g.shaderSource(s,source);g.compileShader(s);
       if(!g.getShaderParameter(s,g.COMPILE_STATUS))throw Error(g.getShaderInfoLog(s));
       g.attachShader(p,s);g.deleteShader(s);
     }
     g.linkProgram(p);
     if(!g.getProgramParameter(p,g.LINK_STATUS))throw Error(g.getProgramInfoLog(p));
     const loc={};
     for(let i=0;i<g.getProgramParameter(p,g.ACTIVE_UNIFORMS);i++){
       const name=g.getActiveUniform(p,i).name;loc[name]=g.getUniformLocation(p,name);
     }
     return {p,...loc};
   }
   resize(w,h){
     const g=this.gl,c=this.canvas;w=Math.max(2,Math.round(w));h=Math.max(2,Math.round(h));
     if(w===this.width&&h===this.height)return;
     this.width=c.width=w;this.height=c.height=h;
     g.viewport(0,0,w,h);
     g.bindTexture(g.TEXTURE_2D,this.texture);
     g.texImage2D(g.TEXTURE_2D,0,g.RGBA8,w,h,0,g.RGBA,g.UNSIGNED_BYTE,null);
     g.texParameteri(g.TEXTURE_2D,g.TEXTURE_MAG_FILTER,g.LINEAR);
     g.texParameteri(g.TEXTURE_2D,g.TEXTURE_WRAP_S,g.CLAMP_TO_EDGE);
     g.texParameteri(g.TEXTURE_2D,g.TEXTURE_WRAP_T,g.CLAMP_TO_EDGE);
     g.bindRenderbuffer(g.RENDERBUFFER,this.depth);
     g.renderbufferStorage(g.RENDERBUFFER,g.DEPTH_COMPONENT24,w,h);
     g.bindFramebuffer(g.FRAMEBUFFER,this.frame);
     g.framebufferTexture2D(g.FRAMEBUFFER,g.COLOR_ATTACHMENT0,g.TEXTURE_2D,this.texture,0);
     g.framebufferRenderbuffer(g.FRAMEBUFFER,g.DEPTH_ATTACHMENT,g.RENDERBUFFER,this.depth);
     if(g.checkFramebufferStatus(g.FRAMEBUFFER)!==g.FRAMEBUFFER_COMPLETE)throw Error('无法分配画布');
   }
   fit(maxScale=1.65){
     const scale=Math.min(maxScale,devicePixelRatio||1);
     this.resize(this.canvas.clientWidth*scale,this.canvas.clientHeight*scale);
   }
   begin(camera,env={}){
     const g=this.gl;this.env=env;
     if(!this.width)this.fit();
     const aspect=this.width/this.height;
     const b=this.basis=basis(camera,aspect);
     const view=pg=>{
       g.useProgram(pg.p);g.uniform3fv(pg.right,b.r);g.uniform3fv(pg.up,b.up);g.uniform3fv(pg.dir,b.dir);
       g.uniform2f(pg.scale,1/(aspect*b.slope),1/b.slope);
     };
     this.draws=0;this.triangles=0;
     g.bindFramebuffer(g.FRAMEBUFFER,this.frame);
     g.disable(g.BLEND);g.disable(g.DEPTH_TEST);g.depthMask(true);g.clear(g.DEPTH_BUFFER_BIT);
     const sky=this.sky;view(sky);
     g.uniform3fv(sky.zenith,color(env.sky||'#07101f'));g.uniform3fv(sky.horizon,color(env.horizon||'#263b48'));
     g.uniform4f(sky.atmosphere,env.stars??.7,env.clouds??0,rad(env.sun??42),env.celestial??0);
     g.uniform1f(sky.cloudHeight,env.cloudHeight??14);g.uniform1f(sky.clock,env.time??0);
     g.bindTexture(g.TEXTURE_2D,this.box);g.uniform1i(sky.useBox,this.hasBox?1:0);g.drawArrays(g.TRIANGLES,0,3);
     const pg=this.gpu;view(pg);
     g.uniform3fv(pg.eye,b.eye);g.uniform3fv(pg.fog,color(env.fog||env.horizon||'#263b48'));
     g.uniform1f(pg.illumination,env.illumination??1);
     g.uniform2f(pg.range,env.near??16,env.far??60);
     const near=Math.max(.012,camera.distance*.001),far=Math.max(100,camera.distance*120);
     g.uniform2f(pg.clip,(far+near)/(far-near),-2*far*near/(far-near));
     g.enable(g.DEPTH_TEST);g.depthFunc(g.LEQUAL);
     return b;
   }
   draw(mesh,mode=0){
     if(!mesh||mesh.n===0)return;
     const g=this.gl;
     let ob=this.objects.get(mesh);
     if(!ob){
       const vao=g.createVertexArray(),buf=g.createBuffer();
       g.bindVertexArray(vao);g.bindBuffer(g.ARRAY_BUFFER,buf);
       for(const [loc,n,start] of [[0,3,0],[1,4,3],[2,3,7]]){
         g.enableVertexAttribArray(loc);
         g.vertexAttribPointer(loc,n,g.FLOAT,false,STRIDE*4,start*4);
       }
       ob={vao,buf,version:-1};this.objects.set(mesh,ob);
     }
     g.bindVertexArray(ob.vao);
     if(ob.n!==mesh.n||ob.version!==mesh.version){
       g.bindBuffer(g.ARRAY_BUFFER,ob.buf);
       g.bufferData(g.ARRAY_BUFFER,mesh.data.subarray(0,mesh.n),mesh.version?g.DYNAMIC_DRAW:g.STATIC_DRAW);
       ob.version=mesh.version;ob.n=mesh.n;
     }
     g.uniform1i(this.gpu.mode,mode);
     if(!mode){g.disable(g.BLEND);g.depthMask(true);}
     else{g.enable(g.BLEND);if(mode===2)g.blendFunc(g.ONE_MINUS_DST_COLOR,g.ONE);else g.blendFunc(g.SRC_ALPHA,g.ONE_MINUS_SRC_ALPHA);g.depthMask(false);}
     g.drawArrays(g.TRIANGLES,0,mesh.n/STRIDE);
     this.draws++;this.triangles+=mesh.n/(STRIDE*3);g.bindVertexArray(null);
   }
   end(ripple=[0,0,0,0]){
     const g=this.gl,s=this.post;
     g.depthMask(true);g.disable(g.BLEND);g.disable(g.DEPTH_TEST);
     g.bindFramebuffer(g.FRAMEBUFFER,null);g.useProgram(s.p);
     g.bindTexture(g.TEXTURE_2D,this.texture);
     const bloom=this.env.bloom??.44;
     g.texParameteri(g.TEXTURE_2D,g.TEXTURE_MIN_FILTER,bloom>0?g.LINEAR_MIPMAP_LINEAR:g.LINEAR);
     if(bloom>0)g.generateMipmap(g.TEXTURE_2D);
     g.uniform1f(s.bloom,bloom);g.uniform1f(s.vignette,this.env.vignette??.25);
     g.uniform1f(s.aspect,this.width/this.height);g.uniform4fv(s.ripple,ripple);
     g.drawArrays(g.TRIANGLES,0,3);
     this.stats={drawCalls:this.draws+2,triangles:this.triangles+2};
     return this.stats;
   }
 }
 function orbit(canvas,get,onchange,limits=[1,500],tap=null){
   let p=null;
   canvas.addEventListener('contextmenu',e=>e.preventDefault());
   canvas.addEventListener('pointerdown',e=>{
     if(p)return;
     canvas.setPointerCapture(e.pointerId);
     p={id:e.pointerId,x:e.clientX,y:e.clientY,cam:structuredClone(get()),pan:e.button===2||e.shiftKey};
   });
   canvas.addEventListener('pointermove',e=>{
     if(!p||p.id!==e.pointerId)return;
     const v=get(),dx=e.clientX-p.x,dy=e.clientY-p.y,c=p.cam;
     if(Math.abs(dx)+Math.abs(dy)<3)return;
     if(p.pan){
       const b=basis(c,1),k=c.distance*b.slope*2/canvas.clientHeight;
       v.target=add(c.target,add(mul(b.r,-dx*k),mul(b.up,dy*k)));
     }else{
       v.yaw=(c.yaw-dx*.36)%360;v.pitch=clamp(c.pitch+dy*.31,-85,89);
     }
     onchange();
   });
   canvas.addEventListener('pointerup',e=>{
     if(p&&e.pointerId===p.id&&Math.hypot(e.clientX-p.x,e.clientY-p.y)<3&&tap)tap(e);
     p=null;
   });
   canvas.addEventListener('lostpointercapture',()=>p=null);
   canvas.addEventListener('wheel',e=>{
     e.preventDefault();const c=get();
     c.distance=clamp(c.distance*Math.exp(clamp(e.deltaY,-250,250)*.0014),limits[0],limits[1]);
     onchange();
   },{passive:false});
 }
 root.StudioView={Renderer,Mesh,orbit};
})(globalThis);
