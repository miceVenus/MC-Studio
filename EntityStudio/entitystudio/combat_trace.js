'use strict';
const $ = key => document.getElementById(key);
const data=JSON.parse($('data').textContent), frames=data.frames, model=data.model;
const mint='#64e7bd', red='#ff736c', pink='#f69cf8', gold='#ffd277', blue='#76c3ff', gray='#31445a';
const names={modelOnly:'仅模型接触',volumeOnly:'仅判定覆盖'};
const enabled={}, layers=[
 ['body','实体','#adbdcd'],['bones','攻击骨骼',mint],['socket','挂点',gold],['shape','判定区',red],
 ['legacy','固定根回推','#b3a7fa'],['player','玩家',blue],['observed','外部记录','#60f3fa'],['grid','站位','#93a4bd']
];
const frac=(x,n=3)=>x==null?'—':Number(x.toFixed(n)).toString();
const add=(a,b)=>a.map((v,i)=>v+b[i]), sub=(a,b)=>a.map((v,i)=>v-b[i]), scale=(a,s)=>a.map(v=>v*s);
const dot=(a,b)=>a.reduce((v,x,i)=>v+x*b[i],0);
const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
const unit=a=>scale(a,1/(Math.hypot(...a)||1));
const axes=[[1,0,0],[0,1,0],[0,0,1]];
const at=(p,b,q)=>q.reduce((v,n,i)=>add(v,scale(b[i],n)),p);
const mid=b=>scale(add(b.slice(0,3),b.slice(3)),.5);
const size=b=>sub(b.slice(3),b.slice(0,3));
const corners=(p,b,s)=>Array.from({length:8},(_,i)=>at(p,b,s.map((d,j)=>d*((i>>j&1)-.5))));
const index=new Map(model.map(([name],i)=>[name,i]));
const selected=new Set(data.attackBones);
const samples=new Map(data.players.map(p=>[p.id,p]));
let player=data.players[0].id, n=data.worstPath ? frames.findIndex(f=>f.tick===data.worstPath.tick):0;
let yaw=.44,pitch=.44,zoom=1.2,follow=false,playing=false,last=0,playtime=0;
let w,h,k,focus,ex,ey,ez;
const floor=$('floor').getContext('2d'),pen=$('overlay').getContext('2d');
const project=p=>{const a=sub(p,focus);return [w*.5+k*dot(ex,a),h*.53-k*dot(ey,a),dot(ez,a)]};
const hi=[-Infinity,-Infinity,-Infinity],lo=[Infinity,Infinity,Infinity];
function fit(p,extra=0){for(let i=0;i<3;i++){hi[i]=Math.max(hi[i],p[i]+extra);lo[i]=Math.min(lo[i],p[i]-extra)}}
for(const f of frames){
 fit(f.position);
 for(const bone of f.rig)fit(bone[0],.5);
 for(const c of Object.values(f.contacts)){fit(c.box);fit(c.box.slice(3))}
 for(const a of Object.values(f.sockets))fit(a.pos);
 if(f.shape){
  const s=f.shape;fit(s.pos,Math.max(s.radius||0,(s.height||0)/2,...(s.size||[]).map(x=>x/2)));
  if(s.tip)fit(s.tip);
  for(const p of s.path||[])fit(p,s.radius);
 }
}
const span=Math.max(3,Math.hypot(...sub(hi,lo))),center=scale(add(hi,lo),.5);
const ground=frames[0].position[1];
function line(pts,color,width=1,dashed=false,ctx=pen){
 if(!pts.length)return;
 ctx.beginPath();ctx.strokeStyle=color;ctx.lineWidth=width;ctx.setLineDash(dashed?[5,4]:[]);
 for(let i=0;i<pts.length;i++){const [x,y]=project(pts[i]);if(i)ctx.lineTo(x,y);else ctx.moveTo(x,y)}
 ctx.stroke();ctx.setLineDash([]);
}
let labels=[];
function mark(p,color,r,label){
 const [x,y]=project(p);pen.fillStyle=color;pen.beginPath();pen.arc(x,y,r,0,7);pen.fill();
 if(label){pen.font='12px Consolas,monospace';pen.lineWidth=3;pen.strokeStyle='#060d18';
  const width=pen.measureText(label).width;
  const x0=Math.max(6,Math.min(w-width-6,x+12));
  let y0=y-8;
  while(labels.some(([a,b,d])=>Math.abs(y0-b)<16&&x0<a+d&&x0+width>a))y0+=17;
  if(y0>h-8)return;
  labels.push([x0,y0,width]);
  lineToLabel(x,y,x0,y0,color);
  pen.strokeText(label,x0,y0);pen.fillText(label,x0,y0)}
}
function lineToLabel(x,y,x0,y0,color){
 if(Math.abs(y0-y)<11)return;
 pen.save();pen.strokeStyle=color;pen.lineWidth=.7;pen.beginPath();pen.moveTo(x,y);pen.lineTo(x0-2,y0-3);pen.stroke();pen.restore();
}
function wire(p,b,s,color,width=1){
 const v=corners(p,b,s);
 v.forEach((v0,i)=>{for(const bit of [1,2,4])if(!(i&bit))line([v0,v[i|bit]],color,width)});
}
function ring(p,a,b,r,color,arc=Math.PI){
 const pts=Array.from({length:41},(_,i)=>{let t=arc*(i/20-1);return at(p,[a,b],[r*Math.sin(t),r*Math.cos(t)])});
 if(arc<Math.PI)pts.push(p,pts[0]);line(pts,color,1.25);
}
function region(s,color){
 if(!s)return;
 const p=s.pos,b=s.axes,r=s.radius||0;
 if(s.kind==='box'){wire(p,b,s.size,color,2);return}
 if(s.height){
  const arc=(s.angle||360)*Math.PI/360;
  for(const sign of [-1,1])ring(add(p,scale(b[1],s.height*sign/2)),b[0],b[2],r,color,arc);
  for(let i=0;i<=6;i++){
   const t=arc*(i/3-1),v=at(p,[b[0],b[2]],[r*Math.sin(t),r*Math.cos(t)]);
   line([add(v,scale(b[1],-s.height/2)),add(v,scale(b[1],s.height/2))],color+'99');
  }return;
 }
 const path=s.path||(s.tip?[p,s.tip]:[p]);
 // Orthographic projection of a union of capsules has round caps and joins.
 pen.lineCap=pen.lineJoin='round';
 if(r&&path.length>1)line(path,color+'32',Math.max(1,2*k*r));
 line(path,color,2);
 if(r)for(const i of new Set([0,path.length-1])){
  const v=path[i];ring(v,ex,ey,r,color);ring(v,axes[0],axes[2],r,color+'aa');
  ring(v,axes[1],axes[2],r,color+'aa');
 }
}

// Depth-tested orthographic mesh. Canvas fallback keeps local reports usable without WebGL.
function meshRenderer(canvas){
 const gl=canvas.getContext('webgl2',{antialias:true,alpha:true,preserveDrawingBuffer:true});
 let fallback,buf;
 if(gl){
  const program=gl.createProgram();
  for(const [type,src] of [
    [gl.VERTEX_SHADER,'layout(location=0) in vec3 p;layout(location=1) in vec3 color;out vec3 rgb;void main(){gl_Position=vec4(p,1.);rgb=color;}'],
    [gl.FRAGMENT_SHADER,'precision mediump float;in vec3 rgb;out vec4 outColor;void main(){outColor=vec4(rgb,1.);}']]){
   const sh=gl.createShader(type);gl.shaderSource(sh,'#version 300 es\n'+src);gl.compileShader(sh);
   if(!gl.getShaderParameter(sh,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(sh));
   gl.attachShader(program,sh);
  }
  gl.linkProgram(program);gl.useProgram(program);buf=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,buf);
  for(let i=0;i<2;i++){gl.enableVertexAttribArray(i);gl.vertexAttribPointer(i,3,gl.FLOAT,false,24,12*i)}
  gl.enable(gl.DEPTH_TEST);
 }else fallback=canvas.getContext('2d');
 const faces=[[0,4,6,2],[1,3,7,5],[0,1,5,4],[2,6,7,3],[0,2,3,1],[4,5,7,6]];
 const lamp=unit([-.4,1,.7]);
 return (f,c)=>{
  const tris=[],polys=[];
  if(enabled.body)model.forEach(([name,parent,boxes],i)=>{
   const [p,...basis]=f.rig[i];
   boxes.forEach(([ctr,dim,tint],j)=>{
    const pts=corners(at(p,basis,ctr),basis,dim),screen=pts.map(project);
    let rgb=[1,3,5].map(j=>parseInt(tint.slice(j,j+2),16)/255);
    if(selected.has(name)&&enabled.bones)rgb=rgb.map((x,i)=>x*.42+[.12,.56,.41][i]);
    if(c.part&&name===c.part[0]&&j===c.part[1])rgb=[1,.38,.9];
    for(const face of faces){
     const [a,b,c0]=face.map(x=>pts[x]),normal=unit(cross(sub(b,a),sub(c0,a)));
     if(dot(normal,ez)<=0)continue;
     const tone=.60+.45*dot(normal,lamp)+.17*dot(normal,ez);
     const color=rgb.map(v=>Math.max(.05,Math.min(1,v*tone+.035)));
     if(gl)for(const u of [0,1,2,0,2,3]){
      const [x,y,z]=screen[face[u]];tris.push(2*x/w-1,1-2*y/h,-z/(2*span),...color);
     }else polys.push([face.map(x=>screen[x]),color]);
    }
   });
  });
  if(gl){
   gl.viewport(0,0,canvas.width,canvas.height);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
   gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(tris),gl.DYNAMIC_DRAW);gl.drawArrays(gl.TRIANGLES,0,tris.length/6);
  }else{
   fallback.setTransform(canvas.width/w,0,0,canvas.height/h,0,0);fallback.clearRect(0,0,w,h);
   polys.sort((x,y)=>x[0][0][2]-y[0][0][2]);
   for(const [face,color] of polys){
    fallback.fillStyle='rgb('+color.map(x=>Math.round(x*255)).join(',')+')';
    fallback.beginPath();face.forEach(([x,y])=>fallback.lineTo(x,y));fallback.fill();
   }
  }
 };
}
const mesh=meshRenderer($('model'));
function draw(){
 labels=[];
 const f=frames[n],c=f.contacts[player];
 const rect=$('view').getBoundingClientRect();w=rect.width;h=rect.height;
 const dpr=Math.min(devicePixelRatio,2);
 for(const id of ['floor','model','overlay']){
  const cv=$(id);
  if(cv.width!==Math.round(w*dpr)||cv.height!==Math.round(h*dpr)){
   cv.width=Math.round(w*dpr);cv.height=Math.round(h*dpr);
  }
 }
 for(const ctx of [pen,floor]){ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,w,h)}
 focus=follow?mid(c.box):center;
 k=.94*Math.min(w,h)*zoom/(follow?Math.min(4,span):span);
 ex=[Math.cos(yaw),0,-Math.sin(yaw)];
 ez=[Math.sin(yaw)*Math.cos(pitch),Math.sin(pitch),Math.cos(yaw)*Math.cos(pitch)];
 ey=cross(ez,ex);
 const step=Math.max(1,Math.ceil(25/k)),rad=step*25;
 for(let i=-25;i<=25;i++){
  const x=Math.round(focus[0]/step)*step+i*step,z=Math.round(focus[2]/step)*step+i*step;
  line([[x,ground,focus[2]-rad],[x,ground,focus[2]+rad]],'#273d5066',1,false,floor);
  line([[focus[0]-rad,ground,z],[focus[0]+rad,ground,z]],'#273d5066',1,false,floor);
 }
 line(frames.map(q=>q.position),'#6886a6',1.5,true,floor);
 mesh(f,c);
 if(enabled.grid)for(const cell of data.grid){
  const cc=f.contacts[cell.id];mark(cell.position,cc.issue?(cc.referencePart?pink:red):cc.selected?mint:'#7897b6',3);
 }
 if(enabled.bones){
  for(const name of selected){
   const i=index.get(name),p=f.rig[i][0],j=index.get(model[i][1]);
   if(j!=null)line([f.rig[j][0],p],mint,2);
   mark(p,mint,3);
   if(selected.size<=6)line(frames.map(q=>q.rig[i][0]),mint+'ab',1.3,true);
  }
 }
 if(enabled.shape)region(f.shape,red);
 if(enabled.legacy&&f.legacyPath){
  line(f.legacyPath,'#cbb2ff',2,true);
  if(f.pathError.distance>.0001){
   line([f.pathError.moving,f.pathError.legacy],pink,1.7,true);
   mark(f.pathError.legacy,pink,3,frac(f.pathError.distance,2)+' 格');
  }
 }
 if(enabled.socket)for(const [key,anchor] of Object.entries(f.sockets)){
  line(frames.map(q=>q.sockets[key].pos),gold+'bb',1.7);
  line([anchor.pos,add(anchor.pos,scale(anchor.forward,.42))],gold,2);
  mark(anchor.pos,gold,4,key);
 }
 if(enabled.player){
  const p=mid(c.box);
  wire(p,axes,size(c.box),blue,1.7);mark(p,blue,3);
  line(frames.map(q=>mid(q.contacts[player].box)),blue,1.3,true);
  if(c.issue)mark([p[0],c.box[4],p[2]],pink,5);
 }
 if(enabled.observed)for(const e of f.observations){
  if(e.kind==='server')region(e.shape,'#60f3fa');
  if(e.position){
   mark(e.position,'#60f3fa',4,e.kind==='vfx'?'VFX':e.bone||e.socket);
   if(e.kind==='bones')line([e.position,f.rig[index.get(e.bone)][0]],'#60f3fa',2,true);
   else if(e.follow)line([e.position,f.sockets[e.socket].pos],'#60f3fa',2,true);
  }
 }
}
const bool=x=>x==null?'未知':x?'是':'否';
const tick=t=>t==null?'—':frac(t)+' t';
const events=frames.map((f,i)=>f.observations.length||f.damageCue?i:null).filter(i=>i!=null);
const policyNames={legacy:'固定根 · 中心点',center:'历史轨迹 · 中心点',aabb:'历史轨迹 · 整箱',swept:'同步移动扫掠',custom:'外部判定区 · 整箱'};
function values(id,items){
 $(id).replaceChildren();
 for(const [label,value] of items){
  const a=document.createElement('dt'),b=document.createElement('dd');
  a.textContent=label;b.textContent=value;$(id).append(a,b);
 }
}
function show(){
 const f=frames[n],r=f.contacts[player];
 $('seek').value=n;
 $('time').textContent=tick(f.tick);
 $('counter').textContent=(n+1)+' / '+frames.length;
 $('current').style.color=r.issue?pink:r.selected?mint:'#bccfe3';
 $('current').textContent=(names[r.issue]||(r.selected==null?'判定未知':r.selected?'同步覆盖':'未接触'))+(f.damageCue?' · 伤害事件刻':'');
 values('checks',[
  ['动画刻 / 身体朝向',tick(f.poseTick)+' / '+frac(f.yaw,1)+'°'],
  ['接触部件',r.part?r.part.join(' · '):'—'],
  ['固定根中心点 / 移动中心点',bool(r.legacy)+' / '+bool(r.center)],
  ['当前整箱 / 同步扫掠',bool(r.aabb)+' / '+(r.swept==null?'—':bool(r.swept))],
  ['本帧历史最大差距',f.pathError?frac(f.pathError.distance)+' 格':'—'],
  ['外部判定区覆盖整箱',bool(r.custom)]
 ]);
 const notes=['结算记录  '+(r.hits.map(h=>h.result+(h.damage==null?'':' · '+h.damage)).join(' / ')||'未知')];
 if(r.outcomeDiff)notes.push('结算与所选策略不符 · 请核对判定逻辑和时钟');
 for(const e of f.observations){
  if(e.kind==='vfx')notes.push('VFX '+e.socket+'  '+(e.follow?frac(e.error)+' 格':'已脱离'));
  if(e.kind==='server'){
   notes.push('服务端锚点偏移  '+frac(e.anchorError)+' 格');
   if(e.pathError!=null)notes.push('服务端扫掠偏移  '+frac(e.pathError)+' 格');
   if(e.sizeError>data.tolerance)notes.push('形状边界偏移  '+frac(e.sizeError)+' 格');
   if(e.shapeMismatch)notes.push('服务端与本地判定类型或窗口不同');
  }
  if(e.kind==='bones'||e.kind==='sockets')notes.push((e.bone||e.socket)+' 偏移  '+frac(e.error)+' 格');
 }
 $('observation').textContent=notes.join('\n');
 draw();
}
function pause(){playing=false;$('play').textContent='播放'}
function go(i){pause();n=Math.min(frames.length-1,Math.max(i,0));show()}
function jumpBox(label,i){
 const btn=document.createElement('button');btn.textContent=label;btn.onclick=()=>go(i);$('jumps').append(btn);
}
function selectPlayer(id){
 player=id;$('target').value=id;
 const p=samples.get(id);
 values('stats',[
  ['首次模型接触',tick(p.firstModel)],['首次几何覆盖',tick(p.firstRegion)],
  ['时间差 · 覆盖减接触',tick(p.delay)],['首次结算命中',tick(p.firstServerHit)]
 ]);
 $('bands').replaceChildren();$('jumps').replaceChildren();
 frames.forEach((f,i)=>{
  const v=f.contacts[id],el=document.createElement('i');
  el.style.background=v.issue?(v.referencePart?pink:red):v.selected?mint:gray;
  if(f.damageCue)el.style.borderTop='3px solid '+gold;
  el.title=tick(f.tick)+' '+(names[v.issue]||'');el.onclick=()=>go(i);$('bands').append(el);
 });
 for(const row of p.intervals)jumpBox(names[row.kind]+'   '+frac(row.start)+' – '+tick(row.end),frames.findIndex(f=>f.tick===row.start));
 if(!p.intervals.length)$('jumps').textContent='没有已知的几何差异';
 for(const i of events)if(frames[i].contacts[id].outcomeDiff)jumpBox('结算差异   '+tick(frames[i].tick),i);
 for(const i of events.filter(i=>frames[i].damageCue||frames[i].contacts[id].hits.length||frames[i].observations.some(e=>e.kind==='server'||e.kind==='vfx')).slice(0,100))
  jumpBox((frames[i].damageCue?'伤害事件刻':'外部观测')+'   '+tick(frames[i].tick),i);
 for(const el of $('heat').children)el.classList.toggle('on',el.dataset.id===id);
 $('issue').disabled=!p.intervals.length;
 show();
}
$('asset').textContent=data.entity+'   /   '+data.animation;
$('config').textContent=policyNames[data.policy]+' · '+data.volume+' · 每刻 '+data.substeps+' 等分';
$('evidence').textContent=data.evidence.identity?'外部输入 · '+data.evidence.identity.dimension+' / '+data.evidence.identity.cast:'离线几何推演 · 未导入结算记录';
const warnings={unverifiedRevision:'模型版本未核实',synthetic:'模拟记录',heldRootOutsideCapture:'移动超出记录时段',partialSweepWindow:'窗口未包含完整扫掠',estimatedAim:'按朝向及最大射程估计落点',
 heldPlayerOutsideCapture:'玩家超出记录时段',reviewVolumeDiffersFromDamageCue:'检查区域与伤害事件不同',
 observationsOutsideWindow:'部分记录在窗口外',missingServerSamples:'缺失服务端采样'};
if(data.evidence.warnings.length)$('evidence').textContent+=' · '+data.evidence.warnings.map(k=>warnings[k]||k).join(' · ');
$('footnote').textContent='仅比较选定骨骼与判定区。覆盖时间不代表扣血时间。模型采用材质基础色。时间条按采样帧等距显示，播放按游戏时间推进。';
$('seek').max=frames.length-1;
$('seek').oninput=e=>go(+e.target.value);
$('target').onchange=e=>selectPlayer(e.target.value);
for(const p of data.players)$('target').add(new Option(p.id,p.id));
for(const [key,label,color] of layers){
 enabled[key]=key!=='grid';
 if((key==='grid'&&!data.grid.length)||(key==='legacy'&&!data.worstPath)||(key==='observed'&&!data.evidence.identity))continue;
 const el=document.createElement('label'),box=document.createElement('input');el.style.color=color;
 box.type='checkbox';box.checked=enabled[key];box.style.accentColor=color;
 box.onchange=()=>{enabled[key]=box.checked;draw()};el.append(box,label);$('layers').append(el);
}
if(data.grid.length){
 const nx=Math.max(...data.grid.map(p=>p.i))+1;
 $('heat').style.gridTemplateColumns='repeat('+nx+',minmax(9px,1fr))';
 for(const q of data.grid){
  const cell=document.createElement('button'),count=samples.get(q.id).counts;
  cell.style.background=count.modelOnly&&count.volumeOnly?gold:count.modelOnly?pink:count.volumeOnly?red:count.covered?mint:gray;
  cell.title=q.id+' · '+q.position.map(x=>frac(x)).join(', ');cell.dataset.id=q.id;cell.setAttribute('aria-label',cell.title);
  cell.onclick=()=>selectPlayer(q.id);$('heat').append(cell);
 }
}else $('map').hidden=true;
$('prev').onclick=()=>go(n-1);$('next').onclick=()=>go(n+1);
$('worst').disabled=!data.worstPath;
$('worst').onclick=()=>go(frames.findIndex(f=>f.tick===data.worstPath.tick));
$('issue').onclick=()=>{
 const list=samples.get(player).intervals;
 const t=(list.find(r=>r.start>frames[n].tick)||list[0]).start;
 go(frames.findIndex(f=>f.tick===t));
};
$('focus').onclick=()=>{follow=!follow;zoom=1;draw()};
$('top').onclick=()=>{pitch=Math.PI/2;yaw=0;draw()};
$('home').onclick=()=>{zoom=1.2;pitch=.44;yaw=.44;follow=false;draw()};
function loop(now){
 if(!playing)return;
 playtime+=Math.min(100,now-last)*.02*Number($('speed').value);last=now;
 const before=n;
 while(n+1<frames.length&&frames[n+1].tick<=playtime)n++;
 if(n!==before)show();
 if(n+1===frames.length)pause();else requestAnimationFrame(loop);
}
$('play').onclick=()=>{
 if(playing){pause();return}
 if(n+1===frames.length)go(0);
 playing=true;playtime=frames[n].tick;last=performance.now();$('play').textContent='暂停';requestAnimationFrame(loop);
};
window.addEventListener('keydown',e=>{
 if(['SELECT','INPUT','BUTTON'].includes(e.target.tagName))return;
 if(e.key===' '){e.preventDefault();$('play').click()}
 if(e.key==='ArrowRight')go(n+1);if(e.key==='ArrowLeft')go(n-1);
});
const pad=$('overlay');let drag;
pad.onpointerdown=e=>{pad.setPointerCapture(e.pointerId);drag=[e.clientX,e.clientY,yaw,pitch]};
pad.onpointermove=e=>{
 if(!drag)return;
 yaw=drag[2]-(e.clientX-drag[0])*.009;pitch=Math.max(-1.5,Math.min(Math.PI/2,drag[3]+(e.clientY-drag[1])*.009));draw();
};
pad.onlostpointercapture=()=>{drag=null};
pad.onwheel=e=>{e.preventDefault();zoom=Math.max(.2,Math.min(16,zoom*Math.exp(-e.deltaY*.001)));draw()};
new ResizeObserver(draw).observe($('view'));
selectPlayer(player);
window.EntityStudioTrace={seek:go,select:id=>{if(samples.has(id))selectPlayer(id)},state:()=>({frame:n,player,tick:frames[n].tick})};
