const $=id=>document.getElementById(id), canvas=$("viewport");
const query=new URLSearchParams(location.search), controls=[...document.querySelectorAll("[data-view]")];
const origin=[sx/2,sy/2,sz/2], diagonal=Math.hypot(sx,sy,sz), pi=Math.PI;
let renderer, current, mode="hero", yaw=.60, pitch=.465, zoom=1, pan=[0,0,0], eye, fov=68, inverted=false;
let night=query.get("night")==="1", gridOn=query.get("grid")==="1", marks=false, selected=null;
let clay=query.get("gray")==="1", fixed=null;
const keysDown=new Set(), pointers=new Map();
let moved=false, raf=0, dirty=true, lastTime=0, messageTimer;
const views={hero:[.60,.465],iso:[pi/4,Math.asin(1/Math.sqrt(3))],front:[0,0],
             top:[0,pi/2],right:[pi/2,0],left:[-pi/2,0],back:[pi,0]};
let bounds;
function getBounds() {
  let vertices=[];
  for(const i of visible()){
    const p=xyz(i);
    if(directions.every(([x,y,z])=>at(p[0]+x,p[1]+y,p[2]+z))) continue;
    vertices.push(p[0]+.5,p[1]+.5,p[2]+.5);
  }
  if(data.trace?.beam)for(const line of Object.values(data.trace))for(const p of line)vertices.push(...p);
  bounds=vertices;
}
function fitted(right,up,aspect) {
  let a=Infinity,b=-Infinity,c=Infinity,d=-Infinity;
  for(let i=0;i<bounds.length;i+=3){
    const x=bounds[i],y=bounds[i+1],z=bounds[i+2];
    const u=right[0]*x+right[1]*y+right[2]*z,v=up[0]*x+up[1]*y+up[2]*z;
    a=Math.min(a,u);b=Math.max(b,u);c=Math.min(c,v);d=Math.max(d,v);
  }
  if(!bounds.length) return [origin,diagonal*.65];
  const shots=query.has("shots");
  const padY=shots ? 1.14 : clamp(canvas.clientHeight/(canvas.clientHeight-220),1.33,1.68);
  const padX=shots ? 1.14 : aspect<.85?1.26:1.18;
  const size=Math.max((b-a+1.5)*padX/aspect,(d-c+1.6)*padY)*.5;
  const offset=add(mul(right,(a+b)*.5-dot(origin,right)),mul(up,(c+d)*.5-dot(origin,up)));
  return [add(origin,offset),size];
}
function direction() {
  return [Math.sin(yaw)*Math.cos(pitch),Math.sin(pitch),Math.cos(yaw)*Math.cos(pitch)].map(a=>Math.abs(a)<1e-12?0:a);
}
function makeCamera(){
  const ratio=canvas.width/canvas.height;
  const back=direction();
  if(fixed){
    const far=Math.max(diagonal*16,Math.hypot(...sub(fixed.eye,origin))+diagonal*2);
    return camera(add(fixed.eye,pan),fixed.back,fixed.half/zoom,ratio,false,far);
  }
  if(eye) return camera(eye,back,Math.tan(fov*pi/360),ratio,true,diagonal*16,inverted);
  const right=Math.abs(back[1])===1?[1,0,0]:norm(cross([0,1,0],back)), up=cross(back,right);
  const [target,half]=fitted(right,up,ratio);
  const shift=mul(up,query.has("shots") ? 0 : -.034*half);
  return camera(add(add(add(target,pan),shift),mul(back,diagonal*3)),back,half/zoom,ratio,false,diagonal*16);
}
function orientLookAt(from,to) {
  eye=from.slice();
  const d=norm(sub(from,to));
  yaw=Math.atan2(d[0],d[2]); pitch=Math.asin(clamp(d[1],-1,1));
}
function setCamera(c){
  inverted=!!c.inverted;
  orientLookAt(c.eye,c.target);fov=c.fov||68;
  fixed=null;
  if(c.projection==="ortho"){
    fixed={eye:eye.slice(),back:norm(sub(c.eye,c.target)),half:c.ortho_height*.5};eye=null;
  }
}
function cameraRecord(){
  return {eye:current.eye,target:sub(current.eye,current.back),
          ...(inverted?{inverted:true}:{}),
          ...(current.perspective?{projection:"perspective",fov}:{projection:"ortho",ortho_height:2*current.vertical}),
          width:canvas.width,height:canvas.height,night,grid:gridOn,gray:clay,group:focusGroup,
          clip:[...crop.slice(0,4),Math.min(crop[4],cap),crop[5]],through:query.get("through")==="1"};
}
function startAt(marker){
  const facing=marker?.facing||"north";
  eye=marker ? add(marker.at,[.5,1.62,.5]) : [sx*.5,Math.min(3,sy*.42),sz+sx*.30];
  yaw=({north:0,west:pi/2,east:-pi/2,south:pi})[facing]||0;
  pitch=marker ? -.18 : -.22;
}
function moveTo(view) {
  inverted=false;
  eye=null;fixed=null; pan=[0,0,0]; zoom=1; fov=68; mode=view;
  if (Object.hasOwn(views,view)) [yaw,pitch]=views[view];
  else if(view==="walk")startAt(Object.values(data.markers).find(m=>m.kind==="entrance"));
  else if(Object.hasOwn(data.cameras,view)){
    setCamera(data.cameras[view]);
  } else if(Object.hasOwn(data.markers,view))startAt(data.markers[view]);
  else throw Error("未知视角 "+view);
  updateUI();
}
function rebuild() {
  getBounds();
  renderer.load(makeMesh());
  $("slice").value=cap;
  $("slice").style.setProperty("--value",(100*cap/Math.max(1,sy-1))+"%");
  $("layer").textContent=cap===sy-1?"全部":"Y"+cap;
  $("slice").setAttribute("aria-valuetext","Y "+cap);
  $("summary").textContent=data.size.join(" × ")+"   ·   "+renderer.count.toLocaleString("en-US")+" 方块";
  dirty=true;
}
function updateUI(){
  document.body.classList.toggle("walk",!!eye);
  document.body.classList.toggle("dark",night);
  $("night").setAttribute("aria-pressed",night);
  $("pin").setAttribute("aria-pressed",marks);
  $("pins").hidden=!marks;
  for(const b of controls)b.setAttribute("aria-pressed",b.dataset.view===(eye?"walk":mode));
  const touch=matchMedia("(pointer:coarse)").matches;
  $("tip").textContent=eye?(touch?"拖动观察  ·  双指移动":"拖动观察  ·  WASD 移动  ·  Q / E 升降  ·  Esc 返回"):
     (touch?"单指环绕  ·  双指缩放与平移  ·  轻触查看方块":"拖动环绕  ·  滚轮缩放  ·  右键平移  ·  点击检查");
  dirty=true;
}
function message(text){
  $("note").textContent=text;$("note").classList.add("shown");
  clearTimeout(messageTimer);messageTimer=setTimeout(()=>$("note").classList.remove("shown"),1800);
}
function clearSelection(){ selected=null;$("pick").hidden=true; }
function inspect(i,normal=null) {
  clearSelection();
  if(i===undefined||i<0||!grid[i])return;
  selected=i;
  const mat=materials[grid[i]], el=$("pick");
  el.replaceChildren();
  const entries=[["strong",mat.name],["span",mat.id],["span",xyz(i).join("  ·  ")+"   /   "+(data.owners[owner[i]]||"root")]];
  if(data.origin.some(Boolean))entries.push(["span","世界 "+add(xyz(i),data.origin).join("  ·  ")]);
  const source=sourceOf(i);
  if(source)entries.push(["span",source.uid+"   ·   "+source.op],["span",source.source]);
  if(normal)entries.push(["span","法线 "+normal.map(n=>Number(n.toFixed(3))).join("  ·  ")]);
  for(const [tag,text] of entries) {
    const child=document.createElement(tag);
    child.textContent=text;
    el.append(child);
  }
  el.hidden=false;
}
function sourceOf(i){
  const runs=data.sources;
  let lo=0,hi=runs.length/3;
  while(lo<hi){
    const mid=(lo+hi)>>1,k=mid*3;
    if(i<runs[k])hi=mid;
    else if(i>=runs[k]+runs[k+1])lo=mid+1;
    else return data.operations[runs[k+2]];
  }
}
function pick(x,y,through) {
  const px=Math.floor(canvas.width*x/canvas.clientWidth),py=Math.floor(canvas.height*y/canvas.clientHeight);
  const hit=renderer.hit(current,px,py,through);
  inspect(hit?.index,hit?.normal);
}
let trail;
const arenaLines=[["boss","#6b56b4"],["sight","#1b5362"],["beam","#f05c2c"],["shift","#008374"]];
const walkLines=[["previous","#a288ee"],["planned","#ffbe56"],["actor","#ee6385"],["walked","#40f5d6"]];
if(data.trace?.beam && query.has("embed"))$("identity").style.visibility="hidden";
function drawTrail(){
  if(!trail){
    trail=document.createElement("canvas");
    trail.id=data.trace.beam?"arena-trail":"playtest-trail";
    trail.style.cssText="position:fixed;inset:0;width:100%;height:100%;pointer-events:none";
    canvas.after(trail);
    window.addEventListener("keydown",e=>{if(e.key.toLowerCase()==="t")trail.hidden=!trail.hidden;});
  }
  const w=trail.width=canvas.width,h=trail.height=canvas.height;
  const ctx=trail.getContext("2d"),scale=w/canvas.clientWidth;
  ctx.lineJoin="round";ctx.lineCap="round";
  const arena=!!data.trace.beam;
  for(const [key,color] of arena?arenaLines:walkLines){
    if(!data.trace[key]?.length)continue;
    if(arena && query.has("unlocked") && key!=="shift")continue;
    ctx.lineWidth=(key==="previous"?6:3)*scale;
    let end;
    ctx.beginPath();ctx.strokeStyle=color;
    ctx.setLineDash(["planned","sight","shift","boss"].includes(key)?[6*scale,5*scale]:[]);
    for(const p of data.trace[key]){
      const q=current.project(arena?p:add(p,[0,.12,0]));
      if(!q || p[1]>cap+1 || p.some((x,i)=>x<0||x>data.size[i])){end=null;continue;}
      const at=[(1+q[0])*w*.5,(1-q[1])*h*.5];
      if(arena){
        ctx.save();ctx.fillStyle=color;ctx.fillRect(at[0]-3*scale,at[1]-3*scale,6*scale,6*scale);ctx.restore();
      }
      if(end)ctx.lineTo(...at);else ctx.moveTo(...at);
      end=at;
    }
    ctx.stroke();
    if(end&&(key==="walked"||key==="beam")){
      ctx.beginPath();ctx.arc(...end,6*scale,0,2*Math.PI);
      ctx.fillStyle=data.trace.failed?"#ff4c47":color;ctx.fill();
      ctx.strokeStyle="#fff";ctx.lineWidth=1.5*scale;ctx.stroke();
    }
  }
}
function draw(){
  current=makeCamera();
  renderer.render(current,night,gridOn,clay);
  if(data.trace)drawTrail();
  if(marks) for(const pin of $("pins").children) {
    const m=data.markers[pin.dataset.key];
    const p=current.project(add(m.at,[.5,1.3,.5]));
    pin.hidden=!p || m.at[1]>cap || Math.abs(p[0])>.98 || Math.abs(p[1])>.95;
    if(!pin.hidden) {pin.style.left=(50+50*p[0])+"%";pin.style.top=(50-50*p[1])+"%";}
  }
  dirty=false;
}
function refresh(){
  dirty=true;
  if(!raf)raf=requestAnimationFrame(frame);
}
function frame(t) {
  raf=0;
  const elapsed=clamp((t-lastTime)/1000,0,.065);lastTime=t;
  if(eye && keysDown.size) {
    const speed=elapsed*(keysDown.has("shift")?12:5);
    const x=Number(keysDown.has("d"))-Number(keysDown.has("a"));
    const z=Number(keysDown.has("s"))-Number(keysDown.has("w"));
    const y=Number(keysDown.has("e"))-Number(keysDown.has("q"));
    eye=add(eye,mul([x*Math.cos(yaw)+z*Math.sin(yaw), y, z*Math.cos(yaw)-x*Math.sin(yaw)],speed));
    dirty=true;raf=requestAnimationFrame(frame);
  }
  if(dirty)draw();
}
function resize(){
  const dpr=Math.min(window.devicePixelRatio||1,2);
  canvas.width=Math.round(innerWidth*dpr);canvas.height=Math.round(innerHeight*dpr);refresh();
}
function cut(value){
  cap=clamp(Math.round(value),0,sy-1); clearSelection();
  rebuild();refresh();
}
function reset(){
  keysDown.clear(); clearSelection();$("shortcuts").hidden=true;
  clay=false;crop=[0,0,0,sx-1,sy-1,sz-1];selectGroup("");cut(sy-1);
  moveTo("hero");refresh();
}
function zoomBy(k) {
  if(eye) eye=add(eye,mul(direction(),-Math.log(k)*6));
  else zoom=clamp(zoom*k,.15,35);
}
function drag(dx,dy,shift){
  if(shift){
    const scale=eye ? .024 : 2*current.vertical/canvas.clientHeight;
    const change=add(mul(current.right,-dx*scale),mul(current.up,dy*scale));
    if(eye)eye=add(eye,change);else pan=add(pan,change);
  } else {
    fixed=null;
    yaw-=dx*.009;
    pitch=clamp(pitch+dy*.008,eye?-1.555:-.35,pi*.5-.0001);
    if(!eye && mode!=="hero"){mode="hero";updateUI();}
  }
}
function setupControls(){
  const pinList=Object.entries(data.markers).slice(0,128);
  $("pin").hidden=!pinList.length;
  for(const [key,m] of pinList){
    const node=document.createElement("button");
    node.dataset.key=key;node.textContent=key.split("/").pop();
    node.title=key+" · "+m.kind+" · "+m.at.join(", ");
    node.onclick=()=>{message(node.title);inspect(indexOf(...m.at));};
    $("pins").append(node);
  }
  canvas.oncontextmenu=e=>e.preventDefault();
  canvas.onpointerdown=e=>{
    canvas.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId,[e.clientX,e.clientY]);
    moved=pointers.size>1;
  };
  canvas.onpointermove=e=>{
    if(!pointers.has(e.pointerId))return;
    const p=pointers.get(e.pointerId), q=[e.clientX,e.clientY], dx=q[0]-p[0],dy=q[1]-p[1];
    if(!moved&&dx*dx+dy*dy<8)return;
    moved=true;
    if(pointers.size===2) {
      const other=[...pointers.entries()].find(([id])=>id!==e.pointerId)[1];
      const dist=a=>Math.max(2,Math.hypot(a[0]-other[0],a[1]-other[1]));
      zoomBy(dist(q)/dist(p));drag(dx*.5,dy*.5,true);
    }else drag(dx,dy,(e.buttons&6)!==0||e.shiftKey);
    pointers.set(e.pointerId,q);refresh();
  };
  canvas.onpointerup=e=>{
    if(!moved && e.button===0)pick(e.clientX,e.clientY,e.altKey);
    pointers.delete(e.pointerId);
  };
  canvas.onpointercancel=e=>pointers.delete(e.pointerId);
  canvas.addEventListener("wheel",e=>{
    e.preventDefault();zoomBy(Math.exp(-clamp(e.deltaY,-240,240)*.0015));refresh();
  },{passive:false});
  controls.forEach(b=>b.onclick=()=>{moveTo(b.dataset.view);clearSelection();refresh();});
  $("slice").oninput=e=>cut(Number(e.target.value));
  $("reset").onclick=reset;
  $("night").onclick=()=>{night=!night;updateUI();refresh();};
  $("pin").onclick=()=>{marks=!marks;updateUI();refresh();};
  $("full").onclick=async()=>{
    try{if(document.fullscreenElement)await document.exitFullscreen();else await document.documentElement.requestFullscreen();}
    catch {message("当前窗口不支持全屏");}
  };
  $("help").onclick=()=>{$("shortcuts").hidden=!$("shortcuts").hidden;};
  window.addEventListener("keydown",e=>{
    if(e.ctrlKey||e.altKey||e.metaKey)return;
    const k=e.key.toLowerCase();
    if(eye&&["w","a","s","d","q","e","shift"].includes(k)){keysDown.add(k);refresh();return;}
    if(e.repeat && k!=="["&&k!=="]")return;
    if(["1","2","3","4"].includes(k)) controls[Number(k)-1].click();
    else if(k==="r"||k==="escape")reset();
    else if(k==="n")$("night").click();
    else if(k==="m")$("pin").click();
    else if(k==="f")$("full").click();
    else if(k==="g"){gridOn=!gridOn;refresh();}
    else if(k==="c"){clay=!clay;refresh();}
    else if(k==="k"){
      const link=document.createElement("a");
      link.href="data:application/json;charset=utf-8,"+encodeURIComponent(JSON.stringify(cameraRecord(),null,2));
      link.download="camera.json";link.click();
    }
    else if(k==="?"||k==="/")$("help").click();
    else if(k==="[")cut(cap-1);
    else if(k==="]")cut(cap+1);
  });
  window.addEventListener("keyup",e=>keysDown.delete(e.key.toLowerCase()));
  window.addEventListener("blur",()=>{keysDown.clear();pointers.clear();});
  window.addEventListener("resize",resize);
}
function batch(){
  const shots=Object.create(null);
  canvas.width=clamp(Number(query.get("w"))||1280,128,4096);
  canvas.height=clamp(Number(query.get("h"))||896,128,4096);
  const initialNight=night, initialCap=cap, initialGray=clay;
  for(const key of query.get("shots").split(",")){
    const nextCap=key==="cut"&&!query.has("y")&&!query.has("clip")?Math.min(initialCap,Math.floor((sy-1)*.31)):initialCap;
    if(nextCap!==cap){cap=nextCap;rebuild();}
    night=key==="night"||initialNight;
    clay=key==="clay"||initialGray;
    moveTo(key==="night"||key==="clay"?"hero":key==="cut"?"iso":key);
    if(key==="cut")pitch=.95;
    if(query.get("eye") && query.get("target")){
      const xyzArg=k=>query.get(k).split(",").map(Number);
      setCamera({eye:xyzArg("eye"),target:xyzArg("target"),projection:query.has("ortho")?"ortho":"perspective",
                 inverted:query.get("inverted")==="1",ortho_height:Number(query.get("ortho"))});
    }
    if(query.has("fov"))fov=Number(query.get("fov"));
    if(query.has("zoom"))zoom=Number(query.get("zoom"));
    draw();
    shots[key]={png:canvas.toDataURL("image/png").split(",")[1],camera:cameraRecord(),
                pixels:renderer.pixelRuns(current,query.get("through")==="1")};
    const error=renderer.gl.getError();
    if(error!==renderer.gl.NO_ERROR)throw Error("WebGL error "+error);
  }
  const out=document.createElement("pre");out.id="report";out.textContent=JSON.stringify(shots);
  document.body.replaceChildren(out);
}
async function main(){
  $("title").textContent=data.title;
  $("slice").max=sy-1;$("slice").disabled=sy===1;
  $("profile").textContent=data.texture_hint;
  if(query.has("y"))cap=clamp(Number(query.get("y")),0,sy-1);
  if(query.has("clip"))crop=query.get("clip").split(",").map(Number);
  if(query.has("group"))selectGroup(query.get("group"));
  const images=await Promise.all(data.textures.map(url=>new Promise((resolve,reject)=>{
    const img=new Image();
    img.onload=()=>resolve(img);img.onerror=()=>reject(Error("材质读取失败"));
    img.src="data:image/png;base64,"+url;
  })));
  renderer=new Renderer(canvas,textureAtlas(images));
  rebuild();
  if(query.get("shots")){batch();return;}
  setupControls();
  moveTo(query.get("view")||"hero");
  if(query.has("zoom"))zoom=clamp(Number(query.get("zoom")),.15,35);
  resize();draw();
  $("loading").hidden=true;
  document.documentElement.dataset.ready="true";
}
main().catch(err=>{
  $("loading").textContent="预览加载失败 · "+err.message;
  $("loading").hidden=false;
  document.documentElement.dataset.ready="error";
  console.error(err);
});
