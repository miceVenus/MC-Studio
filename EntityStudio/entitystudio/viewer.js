// One WebGL scene is shared by the interactive inspector and headless CLI captures.
const views={angle:[-.64,.34],front:[0,.035],side:[-Math.PI/2,.08],top:[0,Math.PI*.499],
             back:[Math.PI,.075],right:[Math.PI/2,.08],reverse:[.65,.34]};
const colors={combat:'#ffb171',fx:'#79e8d1',sound:'#caaffc',marker:'#b9d5e0',bones:'#88c2ee',
              attack:'#ff9569',hurt:'#61c3ff',weak:'#ff89cc',projectile:'#a8ef76',guide:'#e6c179'};
const names={start:'蓄力',lock:'锁定',warning:'预警',damage:'命中',knockback:'击退',end:'结束'};
const layers=['rig','bounds','dark','circle','regions','anchors','trail','player'];
const keys=Object.keys(d.clips);
const defaultMove=keys.find(k=>d.timelines[k]?.some(e=>e.track==='combat'&&e.action==='warning'&&e.tick>0));
let clip=d.motion?'__motion':defaultMove||'idle', t=0, yaw=views.angle[0],pitch=views.angle[1],scaleView=1,prev=performance.now();
let dirty=true,playing=false,fixed=null,clock={},picked=null,cache=new Map(),latest={},renderIds;
let interval='',lastRead='';
let locked=d.locked;
$('framing').value=d.framing||'entity';
$('framing').onchange=()=>{
    document.querySelector('.stage').classList.remove('combatEye');
    locked=$('framing').value==='fixed'?structuredClone(latest.camera):null;
    dirty=true
};
function view(key){
   if(!Object.hasOwn(views,key))throw Error('Unknown perspective '+key);
   [yaw,pitch]=views[key];scaleView=1;dirty=true;
   document.querySelectorAll('[data-view]').forEach(b=>b.classList.toggle('active',b.dataset.view===key))
}
function playingState(v){playing=v;prev=performance.now();$('toggle').textContent=v?'暂停':'播放';dirty=true}
function seek(target){playingState(false);t=Math.min(clock.length,Math.max(0,target));dirty=true}
function poseTime(time){
   if(!clock.rage)return time;
   return time<=clock.hit?time*clock.poseHit/clock.hit:
      clock.poseHit+(time-clock.hit)*(clock.poseLength-clock.poseHit)/(clock.length-clock.hit)
}
function retime(time){
   if(!clock.rage)return time;
   return Math.round(time<=clock.poseHit?time*clock.hit/clock.poseHit:
      clock.hit+(time-clock.poseHit)*(clock.length-clock.hit)/(clock.poseLength-clock.poseHit))
}
function select(key,stage=1){
   if(!Object.hasOwn(d.clips,key))throw Error('Unknown clip '+key);
   clip=key;t=0;dirty=true;interval='';cache.clear();lastRead='';queryControls();
   if($('zone').value&&d.volumes[$('zone').value]?.clip&&d.volumes[$('zone').value].clip!==key)$('zone').value='';
   document.querySelectorAll('[data-clip]').forEach(b=>b.classList.toggle('active',b.dataset.clip===key));
   const canRage=d.stage2&&key===attack.clip;
   $('stage').hidden=!canRage;
   if(stage===2&&!canRage)throw Error('This clip has no stage 2');
   $('stage').value=String(stage);
   const length=d.clips[key].length, events=d.timelines[key]||[];
   const contact=events.find(e=>e.track==='combat'&&e.action==='damage');
   clock=stage===2?{...d.stage2,rage:true}:{length,poseLength:length,events,hit:contact?.tick,poseHit:contact?.tick};
   clock.volume=contact?.volume;
   clock.warn=clock.events.find(e=>e.track==='combat'&&e.action==='warning')?.tick;
   const tune=clock.rage?d.boss.rage:attack;
   $('timeline').max=clock.length;
   $('hit').style.display=clock.hit?'block':'none';$('hit').style.left=(100*(clock.hit||0)/clock.length)+'%';
   $('frameInfo').textContent=(clock.length/20).toFixed(2)+' s';
   $('skill').replaceChildren();
   const stats=clock.hit?[tune.damage+' HP',clock.volume||tune.radius+' 格',clock.hit+' T 命中',tune.cooldown+' T 冷却']:
                            [clock.length+' T',d.clips[key].loop?'循环':'单次','20 T / 秒'];
   for(const stat of stats){let label=document.createElement('span');label.textContent=stat;$('skill').append(label)}
   lanes();
}
function lanes(){
   const parent=$('lanes');parent.replaceChildren();
   function lane(key,title,entries){
      const row=document.createElement('div'),label=document.createElement('span'),track=document.createElement('div');
      row.className='lane '+key;row.style.setProperty('--tone',colors[key]||'#87a1af');label.textContent=title;
      track.className='track';row.append(label,track);parent.append(row);
      track.onclick=e=>{if(e.target===track)seek(Math.round(clock.length*e.offsetX/track.clientWidth))};
      const groups=new Map();
      for(const e of entries){
         if(!groups.has(e.tick))groups.set(e.tick,[]);
         groups.get(e.tick).push(e)
      }
      const ticks=[...groups.keys()].sort((a,b)=>a-b);
      for(const [i,time] of ticks.entries()){
         const all=groups.get(time),isTime=key==='ruler';
         const b=document.createElement(isTime?'span':'button');
         const at=time/clock.length;
         b.style.left=100*at+'%';
         if(isTime){b.className='time';b.textContent=time;track.append(b);continue}
         const labels=all.map(e=>key==='combat'?names[e.action]:e.action);
         const room=Math.min(time-(ticks[i-1]??-clock.length),(ticks[i+1]??clock.length*2)-time)/clock.length;
         if(key==='bones'||room<.085)b.className='tick';
         else{
            if(at<.06)b.className='edge-left';else if(at>.94)b.className='edge-right';
            let node=document.createElement('span');node.textContent=labels[0].split('/').pop()+(labels.length>1?' +'+(labels.length-1):'');
            b.append(node);b.style.setProperty('--room',(room*85)+'%');
         }
         b.title=time+' T · '+labels.join(' / ');b.setAttribute('aria-label',b.title);
         b.dataset.tick=time;
         b.onclick=()=>seek(time);track.append(b)
      }
   }
   const ticks=new Set();
   for(let i=0;i<=5;i++)ticks.add(Math.round(clock.length*i/5));
   lane('ruler','刻',[...ticks].map(tick=>({tick})));
   const frames=[];
   for(const [bone,rows] of Object.entries(d.clips[clip].tracks)){
      if($('select').value&&$('select').value!==bone)continue;
      for(const frame of rows)frames.push({tick:retime(frame[0]),action:bone})
   }
   lane('bones','骨骼',frames);
   for(const [track,title] of Object.entries({combat:'战斗',fx:'特效',sound:'声音',marker:'标记'})){
      const items=clock.events.filter(e=>e.track===track);
      if(items.length)lane(track,title,items)
   }
}
function readout(){
   $('lanes').style.setProperty('--cursor',(100*t/clock.length)+'%');
   $('screen').textContent=(playing?Math.floor(t):+t.toFixed(4))+' / '+clock.length+' T';$('timeline').value=t;
   const read=clip+' '+Math.floor(t);
   if(lastRead===read)return;
   lastRead=read;
   $('lanes').querySelectorAll('button').forEach(b=>b.classList.toggle('now',Number(b.dataset.tick)===Math.floor(t)));
   const combat=clock.events.filter(e=>e.track==='combat'&&e.tick<=t);
   const motion=clip==='__motion'?d.motion[Math.floor(t)]:null;
   $('motionInfo').textContent=motion?motion.state+' · '+Math.round(motion.weight*100)+'%  /  '+motion.layers.join(' + '):'';
   $('phase').textContent=combat.length?(names[combat.at(-1).action]+'  ·  '+Math.floor(t)+' T'):'';
   const when=clock.events.filter(e=>e.tick<=t).at(-1)?.tick??clock.events[0]?.tick;
   if(interval===String(when))return;
   interval=String(when);
   const list=$('events');list.replaceChildren();
   if(when===undefined){
       const tip=document.createElement('small');tip.textContent='该动作没有事件轨道';list.append(tip);
   }
   for(const e of clock.events.filter(e=>e.tick===when)){
      const b=document.createElement('button');
      b.style.setProperty('--tone',colors[e.track]);
      const tick=document.createElement('span'),desc=document.createElement('span'),extra=document.createElement('small');
      tick.textContent=e.tick+' T';desc.textContent=e.track==='combat'?names[e.action]:e.action;
      extra.textContent=e.socket||e.volume||e.track;
      b.title=JSON.stringify(e);b.append(tick,desc,extra);list.append(b);
      b.onclick=()=>{seek(e.tick);
         if(e.socket){$('socket').value=e.socket;$('anchors').checked=true}
         if(e.volume){$('zone').value=e.volume;$('regions').checked=true}
      }
   }
}
for(const key of keys){
   const b=document.createElement('button');b.dataset.clip=key;
   b.textContent=key==='__motion'?'混合':key==='idle'?'待机':key==='walk'?'行走':key==='tidal_crush'?'潮汐重击':key===attack.clip?'攻击 · '+key:key;
   b.title=key;b.onclick=()=>{select(key);playingState(true)};$('clips').append(b)
}
for(const name of [...Object.keys(d.sockets),'$root','$aim'])$('socket').add(new Option(name,name));
for(const [name,v] of Object.entries(d.volumes))$('zone').add(new Option(name+' · '+v.kind,name));
document.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>view(b.dataset.view));
$('reset').onclick=()=>view('angle');
$('jump').onclick=()=>{if(!clock.hit)select(attack.clip);seek(clock.hit)};
$('toggle').onclick=()=>playingState(!playing);
$('timeline').oninput=e=>seek(Number(e.target.value));
$('prev').onclick=()=>seek(Math.ceil(t)-1);
$('next').onclick=()=>seek(Math.floor(t)+1);
$('stage').onchange=()=>{const fraction=t/clock.length;select(clip,Number($('stage').value));seek(Math.round(fraction*clock.length))};
document.addEventListener('keydown',e=>{
   if(['INPUT','SELECT'].includes(e.target.tagName))return;
   if(e.key===' '&&e.target.tagName!=='BUTTON')playingState(!playing);
   else if(e.key==='ArrowLeft')seek(Math.ceil(t)-1);
   else if(e.key==='ArrowRight')seek(Math.floor(t)+1);
   else return;
   e.preventDefault()
});
let down=null;
cv.tabIndex=0;
cv.onpointerdown=e=>{cv.setPointerCapture(e.pointerId);down=[e.clientX,e.clientY,yaw,pitch];cv.focus()};
cv.onlostpointercapture=()=>down=null;
cv.onpointermove=e=>{
   if(!down||Math.hypot(e.clientX-down[0],e.clientY-down[1])<3)return;
   yaw=down[2]-(e.clientX-down[0])*.008;pitch=Math.max(-1.48,Math.min(1.57,down[3]+(e.clientY-down[1])*.008));dirty=true;
   document.querySelectorAll('[data-view]').forEach(b=>b.classList.remove('active'))
};
cv.onpointerup=e=>{
   if(!down||Math.hypot(e.clientX-down[0],e.clientY-down[1])>3)return;
   const r=cv.getBoundingClientRect();
   const face=pick(Math.floor((e.clientX-r.x)*cv.width/r.width),Math.floor((e.clientY-r.y)*cv.height/r.height));
   picked=face;$('select').value=face?.bone||'';lanes();dirty=true;lastRead='';
   if(face)playingState(false)
};
cv.addEventListener('wheel',e=>{scaleView=Math.min(4,Math.max(.34,scaleView*Math.exp(-e.deltaY*.001)));dirty=true;e.preventDefault()},{passive:false});
for(const k of layers)$(k).onchange=()=>dirty=true;
$('select').onchange=()=>{picked=null;dirty=true;lastRead='';lanes()};
$('socket').onchange=()=>{$('anchors').checked=true;dirty=true};
$('zone').onchange=()=>{$('regions').checked=true;dirty=true};
new ResizeObserver(()=>dirty=true).observe(cv);
function at(time){
   if(cache.has(time))return cache.get(time);
   const world=new Map([[null,base]]);
   for(const part of parts){
      const parent=world.get(part.parent),key=dynamicDelta(d.clips[clip].drivers?.[part.name],sample(d.clips[clip].tracks[part.name],time),time);
      const local=axes(add(part.rotate,key.slice(3,6)));
      world.set(part.name,{p:add(parent.p,mul(parent.m,add(part.pivot,key.slice(0,3)))),
                           m:local.flatMap((u,i)=>scale(mul(parent.m,u),key[i+6]??1))})
   }
   if(cache.size>=128)cache.delete(cache.keys().next().value);
   cache.set(time,world);return world
}
function local(parent,pos){return add(parent.p,mul(parent.m,pos))}
function socket(name,time){
   if(name==='$root')return base;
   if(name==='$aim')return {p:[0,0,attack.reach*16],m:identity};
   const s=d.sockets[name],parent=at(time).get(s.bone);
   const basis=axes(s.rotate).map(v=>mul(parent.m,v));
   const unit=v=>scale(v,1/Math.hypot(...v));
   const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
   const forward=unit(basis[2]),right=unit(cross(basis[1],forward));
   return {p:local(parent,s.offset),m:[...right,...unit(cross(forward,right)),...forward]}
}
function sweep(spec,time){
   const start=Math.max(spec.start||0,time-spec.history);
   const n=Math.ceil((time-start)*spec.samples);
   return Array.from({length:n+1},(_,i)=>socket(spec.socket,n?start+(time-start)*i/n:time).p)
}
// A dedicated single-sample buffer avoids face IDs being averaged by edge antialiasing.
const fb=gl.createFramebuffer(),colorBuffer=gl.createRenderbuffer(),depthBuffer=gl.createRenderbuffer();
let fw=0,fh=0;
function draw(){
   const ratio=fixed?1:Math.min(2,devicePixelRatio),w=fixed?.width??Math.max(1,Math.round(cv.clientWidth*ratio));
   const h=fixed?.height??Math.max(1,Math.round(cv.clientHeight*ratio)),aspect=w/h;
   if(cv.width!==w||cv.height!==h){cv.width=$('hud').width=w;cv.height=$('hud').height=h}
   gl.viewport(0,0,w,h);ctx.clearRect(0,0,w,h);
   const time=poseTime(t),world=at(time);
   const mode=fixed?.framing||$('framing').value;
   const camera=fixed?.camera||(mode==='fixed'?locked:null);
   if(camera){yaw=camera.yaw;pitch=camera.pitch}
   const eye=camera?.basis?.[2]??[Math.sin(yaw)*Math.cos(pitch),Math.sin(pitch),Math.cos(yaw)*Math.cos(pitch)];
   const right=camera?.basis?.[0]??[Math.cos(yaw),0,-Math.sin(yaw)];
   const up=camera?.basis?.[1]??[-Math.sin(yaw)*Math.sin(pitch),Math.cos(pitch),-Math.cos(yaw)*Math.sin(pitch)];
   const strike=!!clock.hit,tune=clock.rage?d.boss.rage:attack;
   const forecast=$('circle').checked&&strike&&t>=clock.warn&&t<=clock.hit+6;
   const mannequin=$('player').checked;
   const selected=$('select').value;
   const ext=[...(fixed?.extent||d.extent)];
   if(mode==='range'){
      const radius=tune.radius*16,reach=attack.reach*16;
      ext[0]=Math.min(ext[0],-radius);ext[3]=Math.max(ext[3],radius);
      ext[2]=Math.min(ext[2],reach-radius);ext[5]=Math.max(ext[5],reach+radius);
   }
   const center=[0,1,2].map(i=>(ext[i]+ext[i+3])*.5);
   const baseSpan=Math.max(1,...[0,1,2].map(i=>ext[i+3]-ext[i]));
   f('span',baseSpan);
   const focus=center.slice();
   const personPos=add([focus[0],0,focus[2]],scale(right,baseSpan*.58+9));
   let stageSpan=baseSpan;
   if(mannequin){
       stageSpan=Math.max(stageSpan,36);focus[1]=Math.max(14,focus[1]);
       const offset=baseSpan*.11+8;focus[0]+=right[0]*offset;focus[2]+=right[2]*offset;
   }
   if(camera)focus.splice(0,3,...camera.focus);
   const zoom=camera?.zoom??scaleView*Math.min(1.67,(mannequin?1.28:1.58)*aspect)/stageSpan;
   const dist=camera?.dist??stageSpan*3.55;
   if(!fixed&&mode==='fixed'&&!locked)locked={yaw,pitch,focus,zoom,dist};
   const projection=v=>{
      const offset=add(v,scale(focus,-1)),m=zoom*h*.5/Math.max(camera?.near?camera.near/dist:.02,1-dot(offset,eye)/dist);
      return [w*.5+dot(offset,right)*m,h*.5-dot(offset,up)*m]
   };
   mat('view',[0,1,2].flatMap(i=>[right[i],up[i],eye[i]]));v3('focus',focus);v3('eye',eye);
   f('nearClip',camera?.near||0);
   f('zoom',zoom);f('dist',dist);f('aspect',aspect);f('night',$('dark').checked?1:0);f('radius',tune.radius*16);
   f('phase',forecast&&!clock.volume?Math.min(1,(t-clock.warn)/Math.max(1,clock.hit-clock.warn)):-1);
   const lod=fixed?.lod;
   let submitted=null;
   function scene(ids){
      const stats=!ids&&fixed?.measureDraw?{level:lod??0,calls:0,boxes:0,baseFaces:0}:null;
      let lastBox=-1;
      function submit(first,count){
         gl.drawArrays(gl.TRIANGLES,first,count);
         if(!stats)return;
         // Count the actual model ranges, excluding the floor, reference player and ID passes.
         const start=Math.floor((first-6)/36),end=Math.floor((first+count-7)/36);
         stats.calls++;
         stats.baseFaces+=count/6;
         stats.boxes+=end-start+(start!==lastBox?1:0);
         lastBox=end;
      }
      gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
      mat('basis',identity);v3('translation',base.p);f('ground',1);f('ids',Number(ids));f('mannequin',0);
      // The floor is a visual aid. It never hides below-ground geometry while inspecting a model.
      if(!ids&&pitch>0){gl.depthMask(false);gl.drawArrays(gl.TRIANGLES,0,6);gl.depthMask(true)}
      f('ground',0);
      for(const part of parts){
         if(!part.count)continue;
         const pose=world.get(part.name);
         mat('basis',pose.m);v3('translation',pose.p);f('highlight',selected===part.name?1:0);
         if(lod==null){submit(part.first,part.count);continue}
         // Keep original vertex indices in all three passes so IDs survive LOD changes.
         let first=part.first;
         for(let v=first;v<part.first+part.count;v+=6){
            const face=v/6-1;
            if(d.visual.pieces[Math.floor(face/6)].faces[lod]&(1<<(face%6)))continue;
            if(v>first)submit(first,v-first);
            first=v+6;
         }
         if(first<part.first+part.count)submit(first,part.first+part.count-first)
      }
      if(stats){
         if(gl.isContextLost()||gl.getError()!==gl.NO_ERROR)throw Error('WebGL draw failed');
         submitted=stats;
      }
      if(mannequin){
         mat('basis',axes([0,yaw*180/Math.PI-20,0]).flat());v3('translation',personPos);f('highlight',0);
         for(let i=0;i<6;i++){
             f('mannequin',[1.06,.86,.91,.91,.65,.65][i]);gl.drawArrays(gl.TRIANGLES,reference+i*36,36)
         }
         f('mannequin',0);
      }
   }
   scene(false);
   renderIds=(x=0,y=0,width=w,height=h,mode=1)=>{
      gl.bindFramebuffer(gl.FRAMEBUFFER,fb);
      try{
         if(fw!==w||fh!==h){
            for(const [buf,fmt,attachment] of [[colorBuffer,gl.RGBA8,gl.COLOR_ATTACHMENT0],[depthBuffer,gl.DEPTH_COMPONENT24,gl.DEPTH_ATTACHMENT]]){
               gl.bindRenderbuffer(gl.RENDERBUFFER,buf);gl.renderbufferStorage(gl.RENDERBUFFER,fmt,w,h);
               gl.framebufferRenderbuffer(gl.FRAMEBUFFER,attachment,gl.RENDERBUFFER,buf);
            }
            if(gl.checkFramebufferStatus(gl.FRAMEBUFFER)!==gl.FRAMEBUFFER_COMPLETE)throw Error('Cannot allocate object buffers');
            fw=w;fh=h
         }
         gl.disable(gl.BLEND);gl.disable(gl.DITHER);scene(mode);
         const pixels=new Uint8Array(width*height*4);
         gl.readPixels(x,y,width,height,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
         return pixels
      }finally{
         gl.bindFramebuffer(gl.FRAMEBUFFER,null);gl.enable(gl.BLEND);gl.enable(gl.DITHER);f('ids',0)
      }
   };
   function poly(points,color,size=1.2,fill=null){
      if(!points.length)return;
      ctx.beginPath();ctx.moveTo(...projection(points[0]));
      for(let i=1;i<points.length;i++)ctx.lineTo(...projection(points[i]));
      if(fill){ctx.fillStyle=fill;ctx.fill()}
      ctx.strokeStyle=color;ctx.lineWidth=size*ratio;ctx.lineJoin='round';ctx.stroke()
   }
   function line(a,b,color,size){poly([a,b],color,size)}
   function point(p,color,r){
      ctx.beginPath();ctx.arc(...projection(p),r*ratio,0,Math.PI*2);ctx.fillStyle=color;ctx.fill()
   }
   function tag(p,text,color,offset=11){
      const [x,y]=projection(p);
      ctx.font='bold '+12*ratio+'px Consolas, monospace';
      const len=ctx.measureText(text).width;
      const px=Math.max(5*ratio,Math.min(x+8*ratio,w-len-10*ratio)),py=Math.max(16*ratio,Math.min(y-offset*ratio,h-8*ratio));
      ctx.fillStyle='#0d202ce6';ctx.fillRect(px-4*ratio,py-12*ratio,len+8*ratio,18*ratio);
      ctx.fillStyle=color;ctx.fillText(text,px,py)
   }
   function ring(anchor,r,color,axis=1,altitude=0,angle=360,fill=null){
      const pts=[],n=40;
      for(let i=0;i<=n;i++){
         const a=angle*Math.PI/180*(i/n-.5);
         let p=[0,0,0];p[axis]=altitude;
         p[(axis+1)%3]=r*Math.cos(a);p[(axis+2)%3]=r*Math.sin(a);pts.push(local(anchor,p));
      }
      if(angle<360){let center=[0,0,0];center[axis]=altitude;pts.push(local(anchor,center),pts[0])}
      poly(pts,color,1.18,fill)
   }
   function box(anchor,size,color){
      const corners=Array.from({length:8},(_,i)=>local(anchor,size.map((s,j)=>s*((i>>j&1)-.5))));
      for(let i=0;i<8;i++)for(let j=1;j<8;j*=2)if(!(i&j))line(corners[i],corners[i+j],color,1.4);
   }
   function ball(p,r,color,m=identity){
      for(let i=0;i<3;i++)ring({p,m},r,color,i)
   }
   function shape(v,q){
      const a=socket(v.socket,q),c=colors[v.role],r=v.useAttackRadius?tune.radius*16:v.radius;
      if(v.kind==='box')box(a,v.size,c);
      if(v.kind==='sphere')ball(a.p,r,c,a.m);
      if(['sector','cylinder'].includes(v.kind)){
         for(const side of [-.5,.5])ring(a,r,c,1,side*v.height,v.angle);
         for(const dir of [-.5,-.25,0,.25,.5]){
            let theta=dir*(v.angle||360)*Math.PI/180,x=r*Math.sin(theta),z=r*Math.cos(theta);
            line(local(a,[x,-v.height*.5,z]),local(a,[x,v.height*.5,z]),c+'aa')
         }
      }
      if(['capsule','ray'].includes(v.kind)){
         const end=local(a,[0,0,v.length]);line(a.p,end,c,2.5);
         if(r){
            ball(a.p,r,c,a.m);ball(end,r,c,a.m);
            for(const [x,y] of [[0,r],[0,-r],[r,0],[-r,0]])line(local(a,[x,y,0]),local(a,[x,y,v.length]),c)
         }else{
            for(const sign of [-1,1])line(end,local(a,[3*sign,0,v.length-7]),c,2.6)
         }
      }
      if(v.kind==='sweep'){
         const pts=sweep(v,q);
         poly(pts,c,2.8);
         for(const axis of [right,up])for(const sign of [-1,1])poly(pts.map(p=>add(p,scale(axis,sign*r))),c+'cc',1.1);
         ball(pts[0],r,c+'91');ball(a.p,r,c);
         for(const p of pts)point(p,c,1.9)
      }
   }
   if(forecast&&clock.volume){
      const spec=d.volumes[clock.volume],tint=t>=clock.hit?'#78ffe4':'#ffbe56';
      if(spec.kind==='sweep'){
         const pts=sweep(spec,clock.poseHit);
         for(const [i,p] of pts.entries())if(i%Math.max(1,Math.ceil((pts.length-1)/6))===0||i===pts.length-1)
            ring({p:[p[0],0,p[2]],m:identity},spec.useAttackRadius?tune.radius*16:spec.radius,tint+'bf',1,0,360,tint+'12')
      }else shape(spec,clock.poseHit);
   }
   if(mannequin)tag(add(personPos,[0,30.5,0]),'1.8 m','#c9dfec',6);
   if($('bounds').checked)box({p:[0,d.body.height*8,0],m:identity},[d.body.width*16,d.body.height*16,d.body.width*16],'#7fc5ff');
   if($('rig').checked){
      for(const part of parts){
         const v=world.get(part.name);
         if(part.parent)line(world.get(part.parent).p,v.p,'#a2ffe7cc',1.5);
         point(v.p,'#0a2329',3.8);point(v.p,'#7ff3d4',2.1)
      }
   }
   const zone=$('zone').value,focusSocket=$('socket').value;
   const volumes=Object.entries(d.volumes).filter(([k,s])=>(!zone||zone===k)&&(!s.clip||s.clip===clip));
   $('legend').hidden=!$('regions').checked;
   if($('regions').checked)for(const [name,v] of volumes){
      if(time>=(v.start??0)&&time<=(v.end??Infinity)){
         shape(v,time);
         if(zone)tag(socket(v.socket,time).p,name,colors[v.role])
      }
   }
   if($('trail').checked){
      const ids=new Set(focusSocket?[focusSocket]:volumes.map(([,s])=>s.socket));
      if(!ids.size)Object.keys(d.sockets).forEach(k=>ids.add(k));
      for(const name of ids){
         const history=Math.min(time,12),pts=[];
         for(let i=0;i<=36;i++)pts.push(socket(name,time-history+history*i/36).p);
         poly(pts,'#ffc877',2);for(let i=0;i<pts.length;i+=6)point(pts[i],'#ffe5bc',2)
      }
   }
   const coords={};
   for(const k of ['$root','$aim',...Object.keys(d.sockets)]){
      const a=socket(k,time);coords[k]={...a,screen:projection(a.p)};
      if(!$('anchors').checked||(focusSocket?focusSocket!==k:k.startsWith('$')))continue;
      point(a.p,'#0b1b23',5);point(a.p,'#6df9d6',3);
      line(a.p,local(a,[0,0,10]),'#6df9d6',2);
      if(focusSocket||Object.keys(d.sockets).length<=12)tag(a.p,k,'#8bfde3');
   }
   const xyz=p=>p.map(n=>n.toFixed(1)).join('  ')+' px';
   $('coords').textContent=focusSocket?xyz(coords[focusSocket].p):'';
   if(selected){
      const a=world.get(selected);
      for(let k=0;k<3;k++)line(a.p,add(a.p,scale(a.m.slice(3*k,3*k+3),span*.105)),['#ff7b5a','#8cf874','#8db2ff'][k],2.4);
      point(a.p,'#ffbf66',4);$('point').textContent='XYZ  '+xyz(a.p);
      if(picked&&picked.bone===selected){
          const cube=parts.find(b=>b.name===selected).boxes[picked.box];
          box({...a,p:local(a,cube.center)},cube.size,'#ffe19a')
      }
   }else $('point').textContent='';
   $('face').textContent=picked?'#'+picked.box+' · '+picked.face:'';
   $('picked').textContent=picked?picked.material+'  ·  '+picked.path:'';
   readout();
   latest={clip,framing:mode,motion:clip==='__motion'?d.motion[Math.floor(t)]:null,tick:t,poseTick:time,stage:clock.rage?2:1,sockets:coords,events:clock.events.filter(e=>e.tick===t),
           camera:{yaw,pitch,focus,zoom,dist},width:w,height:h,revision:d.revision,submitted};
   dirty=false;
}
function pick(x,y){
   if(!renderIds||dirty)draw();
   if(x<0||x>=cv.width||y<0||y>=cv.height)return null;
   const [r,g,b]=renderIds(x,cv.height-1-y,1,1);
   return faces[r+256*g+65536*b]||null;
}
function image(ids=false){
   const off=document.createElement('canvas');off.width=cv.width;off.height=cv.height;
   const g=off.getContext('2d'),w=off.width,h=off.height;
   if(ids){
      const raw=renderIds(0,0,w,h,Number(ids)),frame=g.createImageData(w,h);
      for(let row=0;row<h;row++)frame.data.set(raw.subarray(row*w*4,(row+1)*w*4),(h-row-1)*w*4);
      g.putImageData(frame,0,0)
   }else{
      const bg=g.createRadialGradient(.5*w,.42*h,0,.5*w,.42*h,Math.max(w,h)*.67);
      bg.addColorStop(0,'#1c3941');bg.addColorStop(1,'#0a161f');
      g.fillStyle=bg;g.fillRect(0,0,w,h);g.drawImage(cv,0,0);g.drawImage($('hud'),0,0)
   }
   return off.toDataURL('image/png')
}
function render(opts){
   configureInputs(opts.inputs);
   const key=opts.clip||'idle',stage=opts.stage||1;
   if(key!==clip||stage!==(clock.rage?2:1))select(key,stage);
   if(!(opts.tick>=0&&opts.tick<=clock.length))throw Error('Tick outside animation');
   seek(opts.tick);view(opts.view||'angle');fixed=opts;
   scaleView=opts.zoom||1;picked=null;
   for(const k of layers)$(k).checked=opts.layers?.includes(k)||false;
   for(const [k,value] of [['select',opts.bone],['socket',opts.socket],['zone',opts.volume]]){
      $(k).value=value||'';
      if(value&&$(k).value!==value)throw Error('Unknown '+k+' '+value)
   }
   draw();
   return {pose:latest,png:image(),ids:opts.ids?image(true):null,uv:opts.uv?image(2):null,faces:opts.faces?faces:null}
}
$('save').onclick=()=>{
   draw();const a=document.createElement('a');a.href=image();a.download=d.id.split(':')[1]+'-'+clip+'-'+Math.floor(t)+'.png';a.click()
};
$('exportPlan').onclick=()=>{
   const blob=new Blob([JSON.stringify(d.contract,null,2)+'\n'],{type:'application/json'});
   const a=document.createElement('a');a.href=URL.createObjectURL(blob);
   a.download=d.id.split(':')[1]+'.timeline.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
};
function loop(now){
   if(playing){
      t=(t+Math.min(90,Math.max(0,now-prev))*.02*Number($('speed').value))%clock.length;dirty=true
   }
   prev=now;if(dirty)draw();requestAnimationFrame(loop)
}
select(clip);
if(defaultMove&&!d.motion){seek(clock.hit);$('regions').checked=true;$('zone').value=clock.volume||''}
else playingState(!matchMedia('(prefers-reduced-motion: reduce)').matches);
function inspectIssue(){
   const params=new URLSearchParams(location.hash.slice(1));
   const key=params.get('clip'),bone=params.get('bone'),atTick=Number(params.get('tick'));
   if(!key||!Object.hasOwn(d.clips,key)||!Number.isFinite(atTick))return;
   if(params.has('eye')){
      const x=params.get('eye').split(',').map(Number);
      if(x.length!==7||!x.every(Number.isFinite)||x[5]<=0||x[6]<=0)return;
      locked={focus:x.slice(0,3),yaw:x[3],pitch:x[4],zoom:x[5],dist:x[6],near:.8};
      $('framing').value='fixed';
      document.querySelector('.stage').classList.add('combatEye');
      for(const k of layers)$(k).checked=false;
      select(key,params.get('stage')==='2'?2:1);seek(atTick);picked=null;
      $('select').value='';lanes();dirty=true;return
   }
   if(!parts.some(p=>p.name===bone))return;
   select(key);seek(atTick);$('select').value=bone;
   picked=params.has('box')?faces.find(f=>f?.bone===bone&&f.box===Number(params.get('box'))):null;
   lanes();dirty=true
}
inspectIssue();
window.addEventListener('hashchange',inspectIssue);
draw();
window.EntityStudio={render,pick,inputs:values=>{configureInputs(values);draw();return latest},state:()=>latest,seek:time=>{seek(time);draw();return latest}};
requestAnimationFrame(loop)
