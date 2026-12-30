'use strict';
const $=id=>document.getElementById(id);
document.title=d.name.zh_cn+' · EntityStudio';
document.querySelector('h1').textContent=d.name.zh_cn;
$('latin').textContent=d.name.en_us.toUpperCase();
$('gid').textContent=d.id;
$('revision').textContent='REV '+d.revision.slice(0,9);
$('stats').innerHTML=[[d.bones.length,'骨骼'],[d.bones.reduce((n,b)=>n+b.boxes.length,0),'方块'],[Object.keys(d.clips).length,'动作']].map(([n,k])=>'<div><strong>'+n+'</strong>'+k+'</div>').join('');
const attack=d.attack;
$('dimensions').textContent=d.atlas+' × '+d.atlas;
for(const [id,uri,suffix] of [['skin',d.texture,''],['glow',d.emission,'_glow']]){
 const a=$(id);a.href=a.querySelector('img').src=uri;a.download=d.id.split(':')[1]+suffix+'.png'
}
function error(e){$('warn').textContent='无法启动 3D 预览，请启用浏览器 WebGL 2。'+e;$('warn').style.display='block'}
async function boot(){
 const cv=$('gl'),gl=cv.getContext('webgl2',{antialias:true,alpha:true,preserveDrawingBuffer:true});
 if(!gl)throw Error('WebGL 2 unavailable');
 const ctx=$('hud').getContext('2d');
 const program=gl.createProgram();
 function shader(kind,code){
   const shader=gl.createShader(kind);gl.shaderSource(shader,code);gl.compileShader(shader);
   if(!gl.getShaderParameter(shader,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(shader));
   gl.attachShader(program,shader)
 }
 shader(gl.VERTEX_SHADER,`#version 300 es
 precision highp float;
 layout(location=0) in vec3 pos;
 layout(location=1) in vec3 normal;
 layout(location=2) in vec2 coords;
 uniform mat3 basis,view;
 uniform vec3 translation,focus;
 uniform float zoom,aspect,dist,ground,span,nearClip;
 out vec2 uv;out vec3 n;out vec3 world;
 flat out int face;
 void main(){
    face=gl_VertexID/6;
    world=basis*pos+translation;
    if(ground>.5)world.xz*=max(120.,span*2.5);
    vec3 v=view*(world-focus);
    vec2 scaled=v.xy*zoom/vec2(aspect,1.);
    float depth=max(0.02,1.-v.z/dist);
    if(nearClip>0.){
       float w=1.-v.z/dist;
       gl_Position=vec4(scaled,w-2.*nearClip/dist,w);
    }else gl_Position=vec4(scaled,-v.z/dist,depth);
    uv=coords;n=basis*normal;
 }`);
 shader(gl.FRAGMENT_SHADER,`#version 300 es
 precision highp float;
 precision highp int;
 uniform sampler2D tex,emit;
 uniform vec3 eye;
 uniform float ids,mannequin;
 flat in highp int face;
 uniform float night,highlight,ground,span,reach,radius,phase;
 in vec3 n,world;
 in vec2 uv;
 out vec4 color;
 void main(){
   if(ground>0.5){
      vec2 coord=world.xz/16.;
      vec2 edge=abs(fract(coord-.5)-.5)/max(fwidth(coord),vec2(.0001));
      float grid=1.-min(min(edge.x,edge.y),1.);
      float fade=1.-smoothstep(.48,1.6,length(world.xz)/span);
      float s=1.-smoothstep(.1,.59,length(world.xz*vec2(.83,1.25))/span);
      vec3 col=mix(vec3(.10,.19,.225),vec3(.19,.36,.39),grid*.56);
      col*=1.-.65*s;
      float opacity=(.54+.3*grid+.30*s)*fade;
      if(phase>=0.){
         float r=length(world.xz-vec2(0.,reach));
         float mask=1.-smoothstep(radius-.2,radius+.12,r);
         float line=1.-smoothstep(.28,.92,abs(r-radius+.55));
         float accent=1.-smoothstep(.10,.5,abs(r-phase*radius));
         vec3 tint=phase<1.?vec3(1.,.72,.19):vec3(1.,.27,.15);
         col=mix(col,tint,clamp(.22*mask+line+.32*accent,0.,1.));
         opacity=max(opacity,.73*mask+line);
      }
      color=vec4(col*(1.-night*.36),min(opacity,1.));return;
   }
   vec4 albedo=texture(tex,uv);
   if(mannequin<.5 && albedo.a<.1)discard;
   if(ids>.5){
     int k=mannequin>.5?0:face;
     if(ids>1.5){
       ivec2 extent=textureSize(tex,0);
       ivec2 p=clamp(ivec2(floor(uv*vec2(extent))),ivec2(0),extent-1);
       k=p.x|(p.y<<12);
     }
     color=vec4(vec3(k&255,(k>>8)&255,(k>>16)&255)/255.,1.);return;
   }
   vec3 base=mannequin>.5?vec3(.69,.80,.82)*mannequin:albedo.rgb;
   vec3 glow=mannequin>.5?vec3(0.):texture(emit,uv).rgb;
   vec3 norm=normalize(n);
   float key=max(0.,dot(norm,normalize(vec3(-.52,.91,.62))));
   float fill=max(0.,dot(norm,normalize(vec3(.4,.30,-.9))));
   float rim=pow(1.-abs(dot(norm,eye)),3.);
   vec3 lit=base*(.61+.48*key+.18*fill+norm.y*.08);
   lit=lit*mix(vec3(1.),vec3(.25,.35,.48),night)+rim*vec3(.045,.097,.12);
   lit+=glow*(.64+night*.35);
   color=vec4(mix(lit,vec3(.99,.66,.28),highlight*.56),1.);
 }`);
 gl.linkProgram(program);if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));
 gl.useProgram(program);
 const loc={};for(const name of 'ids mannequin basis view translation focus zoom aspect dist nearClip tex emit eye night highlight ground span reach radius phase'.split(' '))loc[name]=gl.getUniformLocation(program,name);
 const f=(k,v)=>gl.uniform1f(loc[k],v),v3=(k,v)=>gl.uniform3fv(loc[k],v),mat=(k,v)=>gl.uniformMatrix3fv(loc[k],false,v);
 for(const [i,id,name] of [[0,'skin','tex'],[1,'glow','emit']]){
   const image=$(id).querySelector('img');await image.decode();
   gl.activeTexture(gl.TEXTURE0+i);gl.bindTexture(gl.TEXTURE_2D,gl.createTexture());
   for(const e of [gl.TEXTURE_MIN_FILTER,gl.TEXTURE_MAG_FILTER])gl.texParameteri(gl.TEXTURE_2D,e,gl.NEAREST);
   gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,image);gl.uniform1i(loc[name],i)
 }
 const identity=[1,0,0,0,1,0,0,0,1],base={p:[0,0,0],m:identity};
 const vertices=[],parts=[],faces=[null];
 const span=Math.max(1,...[0,1,2].map(i=>d.extent[i+3]-d.extent[i]));
 const add=(a,b)=>a.map((n,i)=>n+b[i]),scale=(a,v)=>a.map(x=>x*v),dot=(a,b)=>a.reduce((n,v,i)=>n+v*b[i],0);
 const mul=(m,u)=>[m[0]*u[0]+m[3]*u[1]+m[6]*u[2],m[1]*u[0]+m[4]*u[1]+m[7]*u[2],m[2]*u[0]+m[5]*u[1]+m[8]*u[2]];
 const axes=angles=>{
    const [a,b,c]=angles.map(v=>v*Math.PI/180),x=Math.sin(a),y=Math.sin(b),z=Math.sin(c),A=Math.cos(a),B=Math.cos(b),C=Math.cos(c);
    return [[B*C,B*z,-y],[C*y*x-z*A,z*y*x+C*A,B*x],[C*y*A+z*x,z*y*A-C*x,B*A]]
 };
 function sample(keys,t){
    if(!keys)return [0,0,0,0,0,0];
    let n=0;while(n+1<keys.length&&keys[n+1][0]<=t)n++;
    const a=keys[n],b=keys[n+1];
    if(!b||a[0]>=t)return a.slice(1);
    let u=(t-a[0])/(b[0]-a[0]);if(d.clips[clip].curve!=='linear')u=u*u*(3-2*u);
    return a.slice(1).map((v,k)=>v+(b[k+1]-v)*u)
 }
 function rect(corners,order,normal,[x,y,w,h]){
    const tex=[[x+w,y],[x,y],[x,y+h],[x+w,y+h]];
    for(const k of [0,1,2,0,2,3]){
       const [u,v]=tex[k];vertices.push(...corners[order[k]],...normal,u/d.atlas,v/d.atlas)
    }
 }
 function cube(box){
       const [w,h,l]=box.uvSize||box.size,[u,v]=box.uv;
       const corners=[[-1,1,1],[1,1,1],[1,-1,1],[-1,-1,1],[-1,1,-1],[1,1,-1],[1,-1,-1],[-1,-1,-1]].map(sign=>sign.map((p,i)=>box.center[i]+p*box.size[i]*.5));
       rect(corners,[5,4,0,1],[0,1,0],[u+l,v,w,l]);
       rect(corners,[2,3,7,6],[0,-1,0],[u+l+w,v+l,w,-l]);
       rect(corners,[0,4,7,3],[-1,0,0],[u,v+l,l,h]);
       rect(corners,[1,0,3,2],[0,0,1],[u+l,v+l,w,h]);
       rect(corners,[5,1,2,6],[1,0,0],[u+l+w,v+l,l,h]);
       rect(corners,[4,5,6,7],[0,0,-1],[u+2*l+w,v+l,w,h]);
    }
 const extent=1;
 rect([[-extent,0,-extent],[extent,0,-extent],[extent,0,extent],[-extent,0,extent]],[0,1,2,3],[0,1,0],[0,0,0,0]);
 for(const bone of d.bones){
    const first=vertices.length/8;
    for(const [index,box] of bone.boxes.entries()){
       cube(box);
       for (const face of ['up','down','west','north','east','south']){
          faces.push({bone:bone.name,parent:bone.parent,box:index,material:box.material,face,
                      path:'bones.'+parts.length+'.boxes.'+index,uv:box.uv,size:box.size});
       }
    }
    parts.push({...bone,first,count:vertices.length/8-first});
    const opt=document.createElement('option');opt.value=bone.name;
    const parent=parts.find(item=>item.name===bone.parent);
    parts.at(-1).depth=parent?parent.depth+1:0;
    opt.textContent='　'.repeat(parts.at(-1).depth)+(parent?'↳ ':'')+bone.name+' · '+bone.boxes.length;$('select').append(opt)
 }
 // Original neutral block mannequin. Height is 1.8 blocks, at the same scale as the rig.
 const reference=vertices.length/8;
 for(const [x,y,w,h,l] of [[0,28,8,8,8],[0,18,8,12,4],[-6,18,4,12,4],[6,18,4,12,4],[-2.17,6,4,12,4],[2.17,6,4,12,4]]){
    cube({size:scale([w,h,l],.9),center:scale([x,y,0],.9),uv:[0,0]})
 }
 gl.bindBuffer(gl.ARRAY_BUFFER,gl.createBuffer());
 gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(vertices),gl.STATIC_DRAW);
 [3,3,2].forEach((n,i)=>{gl.enableVertexAttribArray(i);gl.vertexAttribPointer(i,n,gl.FLOAT,false,32,12*i)});
 gl.enable(gl.DEPTH_TEST);
 gl.enable(gl.BLEND);gl.blendFuncSeparate(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA,gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
 f('span',span);f('reach',16*attack.reach);f('radius',16*attack.radius);
 /*INTERACTION*/
}
boot().catch(error);
