(function(){
 'use strict';
 UI.mount();
 const {$,$$,esc,toggle,options,icon,download,note,slider}=UI;
 const {clamp,color,hex,lerp,mix}=StudioCore,V=VFXStudio;
 const player=new VFXPlayer($('#image'));
 const names={particles:'粒子发射器',ribbon:'轨迹与拖尾',orb:'发光核心',petals:'花瓣曲面',ring:'扩散光环',column:'光柱',rune:'符文阵',event:'事件标记'};
 const icons={particles:'fx',ribbon:'path',orb:'box',petals:'layers',ring:'target',column:'grid',rune:'target',event:'plus'};
 const titles={size:'大小',color:'颜色',alpha:'透明度',speed:'速度'};
 const peaks={garden:48,sword:22,portal:56};
 const source=globalThis.STUDIO_SOURCE;
 const presets={...VFXPresets};
 if(source)presets.project=source;
 const $tick=$('#tick'),panel=$('#panel'),history=UI.history(),timeline=$('#timeline');
 let scene,key,selected,solo='',muted=new Set(),tab='track',channel='color',tick=0,playing=false,loop=true,speed=1;
 let dirty=true,changed=false,mode='altar',metrics,lastTime,playStart,screenFPS;
 let benchStart=0,frameCount=0,cache=null,camera,changing=null;
 const track=()=>scene.tracks.find(t=>t.id===selected);
 const tone=t=>t.kind==='event'?'#84b7ff':t.edge??hex(V.series(t.color??'#ba9afd',.57,color));
 const frameOpts=()=>({camera,stage:mode,mute:Array.from(muted),solo});
 const limit=v=>clamp(v,0,scene.duration);
 const pct=x=>(x/scene.duration*100)+'%';
 function show(data,setting){
   V.validate(data);
   scene=structuredClone(data);camera=structuredClone(scene.camera);
   selected=scene.tracks.find(t=>t.kind==='particles')?.id||scene.tracks[0].id;
   muted.clear();solo='';key=setting;
   tick=limit(peaks[key]??Math.round(scene.duration*.6));
   selected=scene.tracks.find(t=>t.start<=tick&&t.end>tick&&t.kind==='particles')?.id||
     scene.tracks.find(t=>t.start<=tick&&t.end>tick)?.id||selected;
   tab='track';channel='color';changed=false;cache=null;
   $('#preset').innerHTML=options(Object.fromEntries(Object.entries(presets).map(([s,v])=>[s,v.name])),key);
   history.clear();pause();refresh();
 }
 function refresh(){
   $('#hits').hidden=true;
   if(!track())selected=scene.tracks[0].id;
   if(!scene.tracks.some(t=>t.id===solo))solo='';
   tick=limit(tick);
   $tick.max=scene.duration;
   $('#end').textContent='/ '+scene.duration+' t';
   $('#status').textContent=scene.id+(changed?'  *':'')+'   ·   20 TPS';
   renderTimeline();properties();seek(tick);dirty=true;
 }
 function commit(doc,rebuild=true){
   try{V.validate(doc);}catch(e){note(e.message,true);if(rebuild)properties();return false;}
   history.save(scene);scene=doc;changed=true;cache=null;dirty=true;
   if(rebuild)refresh();
   return true;
 }
 function edit(fn){
   const doc=structuredClone(scene);
   fn(doc.tracks.find(t=>t.id===selected),doc);
   return commit(doc);
 }
 function restore(direction){
   const next=history.go(scene,direction);
   if(!next)return;
   pause();scene=next;cache=null;changed=true;refresh();
 }
 function repaint(){
   dirty=false;
   const {state,metrics:m}=player.draw(scene,tick,frameOpts());
   metrics={...m,particles:state.particles,tracks:state.tracks.length};
   const live=playing&&screenFPS?'  ·  '+screenFPS+' fps':'';
   $('#stats').textContent=state.particles+' 粒子  ·  '+m.drawCalls+' 绘制'+live;
   const cue=$('#cue');
   cue.textContent=state.events.map(e=>e.event).join(' / ');cue.hidden=!state.events.length;
   if(tab==='metrics')updateMetrics();
 }
 function seek(t){
   $('#hits').hidden=true;
   tick=limit(t);
   if(document.activeElement!==$tick)$tick.value=+tick.toFixed(1);
   $('#head').style.left=pct(tick);
   if(playing){playStart=tick;lastTime=performance.now();}
   dirty=true;
 }
 function pause(){
   playing=false;screenFPS=null;dirty=true;$('#play').innerHTML=icon('play');$('#play').setAttribute('aria-label','播放');
 }
 function play(){
   $('#hits').hidden=true;
   if(playing)return pause();
   if(tick>=scene.duration)seek(0);
   playing=true;playStart=tick;lastTime=benchStart=performance.now();frameCount=0;
   $('#play').innerHTML=icon('pause');$('#play').setAttribute('aria-label','暂停');
 }
 function frame(now){
   if(playing){
     let v=playStart+(now-lastTime)*.02*speed;
     if(v>=scene.duration){
       if(loop)v%=scene.duration;
       else{v=scene.duration;pause();}
     }
     tick=limit(v);dirty=true;
     if(document.activeElement!==$tick)$tick.value=+tick.toFixed(1);
     $('#head').style.left=pct(tick);
     frameCount++;
     if(now-benchStart>=550){screenFPS=Math.round(frameCount*1000/(now-benchStart));frameCount=0;benchStart=now;}
   }
   if(dirty)repaint();
   requestAnimationFrame(frame);
 }
 function choose(id){
   selected=id;tab='track';
   if(solo)solo=id;
   renderTimeline();properties();dirty=true;
 }
 function renderTimeline(){
   const w=timeline.clientWidth-170;
   let step=1;
   for(const v of [1,2,5,10,20,25,50,100,200,500,1000,2000,5000,10000,20000,50000]){
     step=v;if(scene.duration/v<Math.max(2,Math.min(15,w/38)))break;
   }
   let marks='';
   for(let i=0;i<scene.duration;i+=step)if(i===0||scene.duration-i>step*.6)marks+=`<span style="left:${pct(i)}">${i}</span>`;
   const gap=pct(step),scroll=timeline.scrollTop;
   const rows=scene.tracks.map(t=>{
     const on=!muted.has(t.id)&&t.enabled!==false&&(!solo||solo===t.id);
     const length=t.end-t.start,thick=t.tail?Math.min(scene.duration-t.end,t.tail):0;
     const bar=length>0?
      `<div class="tail" style="left:${pct(t.end)};width:${pct(thick)}"></div>
       <div class="segment" data-move="slide" style="left:${pct(t.start)};width:${pct(length)}" title="${t.start} – ${t.end} tick">
         <b data-move="start"></b>${length/scene.duration*w>56?t.start+' – '+t.end:''}<b data-move="end"></b></div>`:
      `<div class="diamond" data-move="slide" style="left:${pct(t.start)}"></div>`;
     return `<div data-id="${t.id}" class="t-line ${selected===t.id?'selected':''} ${on?'':'inactive'}" style="--tone:${tone(t)}">
       <div class="t-name">
         <button class="name" data-action="choose" title="${esc(t.name)}"><i class="chip"></i><span class="ellipsis">${esc(t.name)}</span></button>
         ${t.kind==='event'?'':`<button class="tiny" data-action="solo" aria-label="单独查看 ${esc(t.name)}" aria-pressed="${solo===t.id}" title="单独查看 S">S</button>
         <button class="tiny" data-action="mute" aria-label="切换预览 ${esc(t.name)}" title="临时显示或隐藏">${icon(muted.has(t.id)||t.enabled===false?'off':'eye')}</button>`}
       </div><div class="track-area">${bar}</div></div>`;
   }).join('');
   timeline.innerHTML=`<div class="timeline-body" style="--pitch:${gap}">
      <div class="t-line legend"><div class="t-name legend-name"><span>轨道　${scene.tracks.length}</span><span>tick</span></div>
      <div class="ruler">${marks}<span style="left:100%">${scene.duration}</span></div></div>
      ${rows}<div class="needle"><i id="head" style="left:${pct(tick)}"></i></div></div>`;
   timeline.scrollTop=scroll;
 }
 function setSolo(id){
   solo=id===solo?'':id;
   if(solo){
     selected=solo;muted.delete(id);
     const t=track();
     if(tick<t.start||tick>=t.end){pause();seek(Math.floor((t.start+t.end)*.5));}
   }
   renderTimeline();properties();dirty=true;
 }
 timeline.addEventListener('click',e=>{
   const id=e.target.closest('[data-id]')?.dataset.id;
   if(!id)return;
   switch(e.target.closest('button')?.dataset.action){
     case 'choose':choose(id);break;
     case 'mute':
       if(muted.has(id))muted.delete(id);else muted.add(id);
       renderTimeline();dirty=true;break;
     case 'solo':setSolo(id);break;
   }
 });
 timeline.addEventListener('pointerdown',e=>{
   const el=e.target.closest('.ruler,.track-area');
   if(!el||e.button!==0)return;
   e.preventDefault();pause();
   const rect=el.getBoundingClientRect(),id=el.parentNode.dataset.id;
   const type=e.target.closest('[data-move]')?.dataset.move;
   const fromPos=x=>Math.round(scene.duration*(x-rect.left)/rect.width);
   const x0=fromPos(e.clientX),start=structuredClone(scene);
   const base=start.tracks.find(t=>t.id===id);
   if(type)choose(id);else seek(x0);
   let moved=false;
   function move(evt){
     const x=fromPos(evt.clientX);
     if(!type){seek(x);return;}
     const t=track(),delta=x-x0;
     if(type==='start')t.start=clamp(base.start+delta,0,t.end-1);
     if(type==='end')t.end=clamp(base.end+delta,t.start+1,scene.duration);
     if(type==='slide'){
       const d=clamp(delta,-base.start,scene.duration-base.end);
       t.start=base.start+d;t.end=base.end+d;
     }
     moved=t.start!==base.start||t.end!==base.end;
     renderTimeline();cache=null;dirty=true;
   }
   function done(){
     window.removeEventListener('pointermove',move);window.removeEventListener('pointerup',done);window.removeEventListener('pointercancel',done);
     if(moved){history.save(start);changed=true;refresh();}
   }
   window.addEventListener('pointermove',move);window.addEventListener('pointerup',done);window.addEventListener('pointercancel',done);
 });
 function field(name,label,v,type='number',step=1){
   return `<label class="field">${esc(label)}<input type="${type}" ${type==='number'?'step="'+step+'"':''} data-prop="${name}" value="${esc(v)}"></label>`;
 }
 function select(name,label,entries,v){
   return `<label class="field">${label}<select data-prop="${name}">${options(entries,v)}</select></label>`;
 }
 const shapes={point:'点',line:'线段',ring:'圆环',disk:'圆面',sphere:'球面',ball:'球体',cone:'锥体',surface:'三角曲面',custom:'自定义点集',bezier:'贝塞尔'};
 const routes={helix:'螺旋',bezier:'三次贝塞尔',line:'直线',orbit:'圆弧',socket:'锚点历史轨迹'};
 function trackEditor(t){
   const isEvent=t.kind==='event';
   const header=`<div class="section stack" style="--tone:${tone(t)}">
     <div class="row"><div class="track-symbol">${icon(icons[t.kind])}</div><div class="track-title"><h2 class="ellipsis">${esc(t.name)}</h2><span class="micro mono ellipsis">${t.id}</span></div>
       <span class="spacer"></span>
       <button class="icon ghost" id="copy" title="复制轨道">${icon('copy')}</button>
       <button class="icon ghost" id="delete" ${scene.tracks.length===1?'disabled':''} title="删除轨道">${icon('trash')}</button></div>
     <div class="row spread"><span class="hint">${names[t.kind]}</span>
       <label class="check"><input type="checkbox" data-prop="enabled" ${t.enabled===false?'':'checked'}>导出时启用</label></div>
     <div class="${isEvent?'formpair':'formtriple'}">
     ${field('start',isEvent?'触发 tick':'开始',t.start)}
     ${isEvent?field('event','事件名',t.event,'text'):field('end','结束',t.end)+field('tail','余辉',t.tail??0)}</div>
     </div>`;
   if(isEvent)return header+'<p class="section hint">事件独立于视觉轨道。运行时以越过标记为触发条件，跳帧也能准确取得事件。</p>';
   const particle=t.kind==='particles',ribbon=t.kind==='ribbon';
   let mode='';
   if(particle){
     mode=`<div class="formpair">${select('shape','发射形状',shapes,t.shape??'point')}
       ${select('sprite','粒子形态',{square:'方片',dot:'圆点',cross:'星芒',diamond:'菱形'},t.sprite??'square')}</div>`;
   }else if(ribbon)mode=select('path','路径形状',routes,t.path??'helix');
   const params=[];
   const specs={count:['数量',1,Math.max(32,V.numParticles(t)*2),1,V.numParticles(t)],radius:['半径',0,12,.01,1],
     height:['高度',0,16,.01,2],spin:['旋转圈数',-5,5,.01,0],glow:['辉光',0,4,.01,.64],
     thickness:['环线宽度',.001,1,.001,.05],warp:['空间扭曲',0,.08,.001,0],
     noise:['扰动',0,4,.01,0],gravity:['重力加速度',-.1,.1,.001,0],spread:['扩散',0,1,.005,0],drag:['阻力',0,1,.01,0],
     attract:['吸引力',0,1,.01,0],turns:['路径圈数',-4,4,.01,1],length:['拖尾占比',.01,1,.01,1]};
   for(const [key,[label,min,max,step,def]] of Object.entries(specs)){
     if(!['count','glow','spin'].includes(key)&&!V.kinds[t.kind].split(' ').includes(key))continue;
     if(['ring','rune','column'].includes(t.kind)&&key==='spin'&&t.kind==='column')continue;
     if(key==='count'&&t.kind==='column')continue;
     const val=key==='count'?V.numParticles(t):t[key]??def;
     params.push(slider(key,label,val,Math.min(min,val),Math.max(max,val),step));
   }
   const vectors=(name,title,list)=>`<span class="hint">${title}</span><div class="formtriple">${(list??[0,0,0]).map((n,i)=>field(name+'.'+i,'XYZ'[i],n,'number',.01)).join('')}</div>`;
   const sockets={root:'原点',...Object.fromEntries(scene.anchors.map(a=>[a.id,a.id]))};
   return header+`<div class="section stack">
     <h3>${particle?'发射与运动':'几何与外观'}</h3>${mode}
     ${particle?'<div class="formpair">'+field('stagger','分散发射 / tick',t.stagger??0)+field('life','寿命 / tick',t.life??t.end-t.start)+'</div>':''}
     ${params.slice(0,4).join('')}</div>
     <div class="section stack" id="curve-editor"></div>
     <div class="section stack">${params.slice(4).join('')}
       ${t.kind==='petals'?field('edge','边缘颜色',t.edge??'#e683fb','color'):''}
       ${ribbon?'<label class="check"><input type="checkbox" data-prop="leaves" '+(t.leaves?'checked':'')+'>叶片分枝</label>':''}
       ${V.kinds[t.kind].includes('plane')?select('plane','发射平面',{xz:'XZ 水平',xy:'XY 垂直',yz:'YZ 垂直'},t.plane??'xz'):''}
     </div>
     <div class="section stack"><h3>坐标与绑定</h3><div class="formpair">
       ${select('bind','锚点',sockets,t.bind??'root')}
       ${select('space','空间',{local:'跟随',world:'发射时固定'},t.space??'local')}</div>
       ${vectors('origin','相对坐标',t.origin)}
       ${particle?vectors('velocity','初速度 / 格每 tick',t.velocity)+vectors('target','吸引中心',t.target):''}
     </div>
     <div class="section stack"><details><summary>当前轨道 JSON</summary><textarea id="rawTrack" spellcheck="false" aria-label="轨道 JSON">${esc(JSON.stringify(t,null,2))}</textarea>
       <button class="fill" id="replace">校验并应用轨道</button></details></div>`;
 }
 function properties(){
   const prev=panel.dataset.view,view=tab+':'+(tab==='track'?selected:'');
   const scroll=prev===view?panel.scrollTop:0;
   panel.dataset.view=view;
   for(const b of $$('[data-tab]'))toggle(b,b.dataset.tab===tab);
   if(tab==='project'){
     panel.innerHTML=`<div class="section stack"><h2>演出资源</h2>
       ${field(':name','工程名称',scene.name,'text')}${field(':id','资源 ID',scene.id,'text')}
       <div class="formpair">${field(':duration','总时长 / tick',scene.duration)}${field(':seed','随机种子',scene.seed,'text')}</div>
       <div class="hint">${(scene.duration/20).toFixed(2)} 秒 · ${scene.tracks.length} 条轨道 · ${scene.anchors.length} 个锚点</div></div>
       <div class="section stack"><h2>相机</h2>
       <div class="hint">导出工程会保留当前观察机位。</div>
       ${slider('camera.fov','视野角度',camera.fov,8,125,1)}
       <button id="remember">设为默认机位</button></div>
       <div class="section stack"><h2>编辑提示</h2><p class="hint">拖动时间标尺跳转。拖动片段平移，拖动两端改变起止。斜纹表示余辉。独看和临时隐藏不会写入资源。</p>
       <button id="tips">查看操作说明</button></div>`;
     $('#tips').onclick=()=>$('#manual').showModal();
     $('#remember').onclick=()=>{edit((t,d)=>d.camera=structuredClone(camera));note('默认相机已更新');};
   }else if(tab==='metrics'){
     if(!cache)cache=V.analyze(scene);
     panel.innerHTML=`<div class="section stack"><h2>当前画面</h2>
       <div class="formpair">${[['particles','存活粒子'],['tracks','活动轨道'],['triangles','三角形'],['drawCalls','绘制调用']].map(([k,l])=>
         `<div class="box stack"><span class="hint">${l}</span><span data-live="${k}" class="stat">—</span></div>`).join('')}</div>
       <span class="hint">浏览器预览统计，含场景与后处理。粒子数仅统计发射器。帧率在播放时测量。</span></div>
       <div class="section stack"><h2>全片粒子数量</h2><canvas id="chart" width="540" height="208"></canvas>
       <div class="row spread"><span class="mono">${cache.peak.toLocaleString()} 峰值</span>
       <button id="peak" class="small">跳到 ${cache.peakTick} t</button></div>
       <span class="hint">包含所有启用轨道，每 ${cache.stride} tick 采样。</span></div>
       <div class="section stack"><h3>事件</h3>${cache.markers.map(e=>`<span class="mono">${e.tick} t · ${e.event}</span>`).join('')||'无'}
       <h3>检查</h3>${cache.warnings.map(w=>`<p class="hint">${w.id} · ${w.message}</p>`).join('')||'<p class="accent">工程校验通过</p>'}</div>`;
     $('#peak').onclick=()=>{pause();seek(cache.peakTick);};updateMetrics();
   }else{
     const t=track();panel.innerHTML=trackEditor(t);
     $('#copy').onclick=()=>insert({...structuredClone(t),name:t.name.slice(0,55)+' 副本'});
     $('#delete').onclick=()=>edit((tr,d)=>{d.tracks=d.tracks.filter(x=>x.id!==tr.id);});
     if(t.kind!=='event'){
       $('#replace').onclick=()=>{
         try{
           const doc=structuredClone(scene),newT=JSON.parse($('#rawTrack').value);
           doc.tracks[doc.tracks.findIndex(o=>o.id===selected)]=newT;
           V.validate(doc);selected=newT.id;commit(doc);
         }catch(e){note(e.message,true);}
       };
       curveEditor();
     }
   }
   panel.scrollTop=scroll;
 }
 function updateMetrics(){
   if(!metrics||!cache||!$('#chart'))return;
   for(const b of $$('[data-live]'))b.textContent=metrics[b.dataset.live].toLocaleString();
   const c=$('#chart'),g=c.getContext('2d');
   g.fillStyle='#101215';g.fillRect(0,0,c.width,c.height);
   g.beginPath();g.moveTo(0,208);
   for(const [t,n] of cache.series)g.lineTo(t/scene.duration*540,202-n/Math.max(1,cache.peak)*190);
   g.lineTo(540,208);g.fillStyle='#8ce7c439';g.fill();
   g.strokeStyle='#8ce7c4';g.lineWidth=2;g.stroke();
   g.fillStyle='#fff';g.fillRect(tick/scene.duration*540,0,2,208);
 }
 function curveEditor(){
   const t=track();
   if(channel==='speed'&&t.kind!=='particles')channel='color';
   const channels=Object.keys(titles).filter(k=>k!=='speed'||t.kind==='particles');
   const original=t[channel]??({size:t.kind==='particles'?.062:t.kind==='ribbon'?.1:1,color:'#c8a8ff',alpha:1,speed:1})[channel];
   const keys=Array.isArray(original)?structuredClone(original):[[0,original],[1,original]],isColor=channel==='color';
   const height=channel==='alpha'?1:isColor?1:Math.max(channel==='size'?.1:1,...keys.map(k=>k[1]*1.18));
   const g=$('#curve-editor');
   g.innerHTML=`<div class="row spread"><h3>${t.kind==='particles'?'生命周期':'演出进度'}</h3><span class="micro">归一时间 0–1</span></div>
    <div class="segmented fill">${channels.map(k=>`<button data-key="${k}" aria-pressed="${channel===k}">${titles[k]}</button>`).join('')}</div>
    ${isColor?`<div class="swatch" style="background:linear-gradient(to right,${keys.length===1?keys[0][1]+',':''}${keys.map(([x,v])=>v+' '+(x*100)+'%').join(',')})"></div>`:
       '<canvas class="curve" width="540" height="176" aria-label="拖动曲线控制点"></canvas>'}
    <div class="keys">${keys.map(([s,v],i)=>`<div class="key">
      <input type="number" aria-label="关键帧时间 ${i+1}" min="0" max="1" step=".01" value="${s}" data-x="${i}">
      <input type="${isColor?'color':'number'}" step=".001" aria-label="关键帧值 ${i+1}" value="${v}" data-y="${i}">
      <button class="tiny icon ghost" data-del="${i}" aria-label="移除关键帧" ${keys.length===1?'disabled':''}>${icon('minus')}</button></div>`).join('')}</div>
    <button id="newkey" class="small">${icon('plus')} 插入关键帧</button>`;
   function save(){edit(tr=>tr[channel]=keys.sort((a,b)=>a[0]-b[0]));}
   for(const el of $$('[data-key]'))el.onclick=()=>{channel=el.dataset.key;curveEditor();};
   for(const el of $$('[data-x]'))el.onchange=()=>{keys[+el.dataset.x][0]=el.valueAsNumber;save();};
   for(const el of $$('[data-y]'))el.onchange=()=>{keys[+el.dataset.y][1]=isColor?el.value:el.valueAsNumber;save();};
   for(const el of $$('[data-del]'))el.onclick=()=>{keys.splice(+el.dataset.del,1);save();};
   $('#newkey').onclick=()=>{
     let gap=0,x=.5,prev=0;
     for(const [n] of [...keys,[1]]){if(n-prev>gap){x=(n+prev)*.5;gap=n-prev;}prev=n;}
     const v=isColor?hex(V.series(keys,x,color)):+V.series(keys,x).toFixed(5);
     keys.push([+x.toFixed(5),v]);save();
   };
   const canvas=$('.curve');
   if(!canvas)return;
   const plot=canvas.getContext('2d'),pt=([x,y])=>[12+x*516,164-152*y/height];
   function paint(){
     plot.clearRect(0,0,540,176);
     plot.fillStyle='#263039';
     for(let i=0;i<=4;i++){plot.fillRect(12+i*129,12,1,152);plot.fillRect(12,12+i*38,516,1);}
     plot.beginPath();plot.strokeStyle=tone(t);plot.lineWidth=3;
     for(const k of keys)plot.lineTo(...pt(k));
     plot.stroke();plot.fillStyle=tone(t);
     for(const k of keys){plot.beginPath();plot.arc(...pt(k),7,0,Math.PI*2);plot.fill();}
   }
   paint();
   const xy=e=>{const r=canvas.getBoundingClientRect();return [(e.clientX-r.x)*540/r.width,(e.clientY-r.y)*176/r.height];};
   let index=-1,base;
   canvas.onpointerdown=e=>{
     const [x,y]=xy(e);
     index=keys.findIndex(k=>{const a=pt(k);return Math.hypot(x-a[0],y-a[1])<28;});
     if(index<0)return;
     base=structuredClone(scene);canvas.setPointerCapture(e.pointerId);
   };
   canvas.onpointermove=e=>{
     if(index<0)return;
     const [x,y]=xy(e);
     const lo=index>0?keys[index-1][0]+.00001:0,hi=index<keys.length-1?keys[index+1][0]-.00001:1;
     keys[index]=[+clamp((x-12)/516,lo,hi).toFixed(5),+clamp((164-y)/152*height,0,channel==='alpha'?1:channel==='speed'?50:200).toFixed(4)];
     t[channel]=structuredClone(keys);paint();dirty=true;
     $('[data-x="'+index+'"]').value=keys[index][0];$('[data-y="'+index+'"]').value=keys[index][1];
   };
   canvas.onlostpointercapture=()=>{if(index>=0){index=-1;scene=base;save();}};
 }
 function updateDoc(doc,name,val){
   const t=doc.tracks.find(o=>o.id===selected);
   if(name.startsWith(':')){doc[name.slice(1)]=val;return;}
   if(name.includes('.')){
     const [key,i]=name.split('.');
     if(key==='camera'){camera.fov=val;return;}
     t[key]??=[0,0,0];t[key][+i]=val;return;
   }
   if(name==='start'&&t.kind==='event')t.end=val;
   if(name==='path'||name==='shape'){
     delete t.points;
     if(val==='line')t.points=[[-2,0,0],[2,3,0]];
     if(val==='bezier')t.points=[[-2,0,0],[0,4,1],[.5,.5,-1],[2,4,0]];
     if(val==='surface'||val==='custom')t.points=[[-2,0,0],[0,3,0],[2,0,0]];
   }
   t[name]=val;
 }
 panel.addEventListener('input',e=>{
   const el=e.target;
   if(el.type!=='range'||!el.dataset.prop)return;
   changing??=structuredClone(scene);
   const v=el.valueAsNumber;
   const doc=structuredClone(changing);updateDoc(doc,el.dataset.prop,v);
   try{V.validate(doc);scene=doc;el.nextElementSibling.value=v;dirty=true;}
   catch(err){note(err.message,true);}
 });
 panel.addEventListener('change',e=>{
   const el=e.target,name=el.dataset.prop;
   if(!name)return;
   const val=el.type==='number'||el.type==='range'?el.valueAsNumber:el.type==='checkbox'?el.checked:el.value;
   if(changing){scene=changing;changing=null;}
   if(name==='camera.fov'){camera.fov=Number.isFinite(val)?clamp(val,8,125):34;dirty=true;properties();return;}
   const doc=structuredClone(scene);updateDoc(doc,name,val);commit(doc);
 });
 function insert(t){
   const base=t.id||t.kind;
   let i=1;while(scene.tracks.some(v=>v.id===t.id))t.id=base.slice(0,55)+'_'+i++;
   if(!t.id)t.id=base+'_'+i;
   const doc=structuredClone(scene);doc.tracks.push(t);
   try{V.validate(doc);}catch(e){note(e.message,true);return;}
   selected=t.id;tab='track';solo='';commit(doc);timeline.scrollTop=timeline.scrollHeight;seek(t.start+(t.end-t.start)*.55);
 }
 $('#types').innerHTML=Object.entries(names).map(([k,name])=>`<button data-kind="${k}">${icon(icons[k])}${name}</button>`).join('');
 for(const el of $$('[data-kind]'))el.onclick=()=>{
   const kind=el.dataset.kind,start=Math.min(scene.duration-1,Math.floor(tick)),end=Math.min(scene.duration,start+25);
   const t={id:kind,name:names[kind],kind,start,end};
   if(kind==='event'){t.end=start;t.event='cue';}
   else{
     Object.assign(t,{origin:[0,kind==='orb'?2:.12,0],color:'#8ce7c4',glow:.8});
     if(kind==='particles')Object.assign(t,{shape:'sphere',radius:1.5,velocity:[0,.06,0],spread:.06,size:.069});
     if(kind==='ring')Object.assign(t,{radius:4,size:[[0,.01],[1,1]],alpha:[[0,1],[1,0]]});
   }
   $('#add').close();insert(t);
 };
 function resource(){return {...scene,camera:structuredClone(camera)};}
 function capture(request={}){
   const c=request.camera||camera,src=request.source||scene;
   V.validate(src);
   StudioCore.check.camera(c);
   const v=player.view,w=v.width,h=v.height;
   const width=request.width??1120,height=request.height??630;
   const ticks=request.ticks??[tick],cols=Math.min(ticks.length,request.columns??4),caption=ticks.length>1||request.caption;
   const out=document.createElement('canvas');out.width=width*cols;out.height=(height+(caption?34:0))*Math.ceil(ticks.length/cols);
   const g=out.getContext('2d');g.fillStyle='#13161a';g.fillRect(0,0,out.width,out.height);
   const details=[];
   try{
     v.resize(width,height);
     for(const [i,t] of ticks.entries()){
       const {metrics,state}=player.draw(src,t,{...frameOpts(),...request,camera:c});
       const x=i%cols*width,y=Math.floor(i/cols)*(height+(caption?34:0));
       g.drawImage(v.canvas,x,y);
       if(caption){
         g.fillStyle='#abecd6';g.font='bold 15px Consolas, monospace';g.fillText('T '+String(+t.toFixed(2)).padStart(3,'0'),x+11,y+height+22);
         g.fillStyle='#c3cad1';g.font='13px Segoe UI, Microsoft YaHei';
         g.fillText(state.events.length?state.events.map(e=>e.event).join(' / '):
           state.tracks.map(b=>src.tracks.find(a=>a.id===b.id).name).join('  '),x+94,y+height+22,width-104);
       }
       details.push({...metrics,tick:t,particles:state.particles,active:state.tracks.map(t=>t.id),events:state.events});
     }
     return {png:out.toDataURL('image/png'),details,camera:c};
   }finally{
     v.resize(w,h);dirty=true;
   }
 }
 $('#sheet').onclick=()=>{
   pause();const ticks=Array.from({length:12},(_,i)=>Math.round(i*scene.duration/11));
   const doc=capture({width:430,height:242,ticks});
   download(scene.id.split(':')[1]+'-storyboard.png',doc.png);
 };
 $('#png').onclick=()=>{pause();download('tick-'+tick.toFixed(2)+'.png',capture().png);};
 $('#angle').onchange=e=>{
   if(e.target.value==='free'){camera=structuredClone(scene.camera);}
   else{camera.yaw=e.target.value==='side'?90:0;camera.pitch=e.target.value==='top'?89:0;}
   dirty=true;
 };
 $('#home').onclick=()=>{camera=structuredClone(scene.camera);$('#angle').value='free';dirty=true;};
 $('#set').onchange=e=>{mode=e.target.value;dirty=true;};
 $('#json').onclick=()=>{$('#doc').value=JSON.stringify(resource(),null,2);$('#parseError').textContent='';$('#source').showModal();};
 $('#apply').onclick=()=>{
   try{
     const doc=JSON.parse($('#doc').value);V.validate(doc);camera=structuredClone(doc.camera);commit(doc);$('#source').close();
   }catch(e){$('#parseError').textContent=e.message;}
 };
 $('#preset').onchange=e=>{
   if(changed&&!confirm('尚未导出编辑内容。放弃这些修改并切换示例？')){e.target.value=key;return;}
   show(presets[e.target.value],e.target.value);
 };
 $('#open').onclick=()=>$('#file').click();
 $('#file').onchange=async e=>{
   try{
     const data=await UI.read(e.target.files[0]);
     V.validate(data);
     if(changed&&!confirm('放弃这些修改并打开导入的工程？'))return;
     presets.imported=data;show(data,'imported');
   }catch(err){note(err.message,true);}finally{e.target.value='';}
 };
 $('#export').onclick=()=>{
   const doc=resource();V.validate(doc);
   download(doc.id.replace(/[/:]/g,'-')+'.vfx.json',doc);changed=false;refresh();
   note('已导出特效 JSON 与当前机位');
 };
 $('#undo').onclick=()=>restore(false);$('#redo').onclick=()=>restore(true);
 $tick.onchange=()=>{pause();seek(Number.isFinite($tick.valueAsNumber)?$tick.valueAsNumber:tick);$tick.value=+tick.toFixed(1);};
 $tick.onkeydown=e=>{if(e.key==='Enter')$tick.blur();};
 $('#loop').onclick=()=>{loop=!loop;toggle($('#loop'),loop);};
 $('#rate').onchange=e=>{speed=+e.target.value;seek(tick);};
 $('#prev').onclick=()=>{pause();seek(Math.ceil(tick)-1);};
 $('#next').onclick=()=>{pause();seek(Math.floor(tick)+1);};
 $('#play').onclick=play;
 for(const b of $$('[data-tab]'))b.onclick=()=>{tab=b.dataset.tab;properties();};
 // Attribution measures visible changes in a small window with one track removed.
 function probe(request){
   const {pixel:[x,y],width,height,radius=5}=request;
   const tick=request.ticks[0],v=player.view,w=v.width,h=v.height;
   const x0=Math.max(0,x-radius),y0=Math.max(0,y-radius);
   const rw=Math.min(width-1,x+radius)-x0+1,rh=Math.min(height-1,y+radius)-y0+1;
   const opts={...frameOpts(),...request};
   const pixels=()=>{
     const gl=v.gl,values=new Uint8Array(rw*rh*4);
     gl.readPixels(x0,height-y0-rh,rw,rh,gl.RGBA,gl.UNSIGNED_BYTE,values);
     return values;
   };
   const contributions=[];
   try{
     v.resize(width,height);
     const {state}=player.draw(scene,tick,opts);
     const base=pixels();
     for(const track of state.tracks){
       player.draw(scene,tick,{...opts,mute:[...(opts.mute||[]),track.id]});
       const cmp=pixels();
       let total=0,changedPixels=0,maxDelta=0;
       for(let i=0;i<base.length;i+=4){
         const diff=Math.max(Math.abs(base[i]-cmp[i]),Math.abs(base[i+1]-cmp[i+1]),Math.abs(base[i+2]-cmp[i+2]));
         total+=diff;
         if(diff>2)changedPixels++;
         maxDelta=Math.max(maxDelta,diff);
       }
       if(changedPixels>0)contributions.push({id:track.id,kind:track.kind,changedPixels,maxDelta,
         meanDelta:+(total/(rw*rh)).toFixed(3),path:'/tracks/'+track.id});
     }
     const idx=((rh-1-(y-y0))*rw+x-x0)*4;
     return {tick,rect:[x0,y0,rw,rh],rgb:Array.from(base.slice(idx,idx+3)),method:'leave-one-out',
       contributions:contributions.sort((a,b)=>b.meanDelta-a.meanDelta)};
   }finally{v.resize(w,h);dirty=true;}
 }
 function tap(e){
   pause();
   const v=player.view,r=v.canvas.getBoundingClientRect(),box=$('#hits');
   const pixel=[Math.floor((e.clientX-r.x)*v.width/r.width),Math.floor((e.clientY-r.y)*v.height/r.height)];
   const info=probe({pixel,width:v.width,height:v.height,ticks:[tick],radius:7});
   box.innerHTML=`<div class="row spread"><span class="hint">局部影响 · ${tick.toFixed(1)} t</span>
       <button class="icon tiny" title="关闭">${icon('cross')}</button></div>`+
     (info.contributions.map(c=>`<button data-hit="${c.id}">${esc(scene.tracks.find(t=>t.id===c.id).name)}<span class="mono">Δ ${c.meanDelta.toFixed(1)}</span></button>`).join('')||'<span class="hint">未检测到轨道影响</span>');
   box.hidden=false;
   box.querySelector('button').onclick=()=>box.hidden=true;
   for(const el of box.querySelectorAll('[data-hit]'))el.onclick=()=>{choose(el.dataset.hit);box.hidden=true;};
 }
 StudioView.orbit($('#image'),()=>camera,()=>{$('#hits').hidden=true;$('#angle').value='free';dirty=true;},[.3,180],tap);
 UI.keys(e=>{
   if(e.code==='Space'&&e.target.closest('button')&&!e.target.matches('#play'))return;
   const id=({Space:'play',ArrowLeft:'prev',ArrowRight:'next',KeyR:'home'})[e.code];
   if(id){e.preventDefault();$('#'+id).click();}
   if(e.code==='KeyS'&&track().kind!=='event')setSolo(selected);
 });
 document.addEventListener('visibilitychange',()=>{if(document.hidden&&playing)pause();});
 show(source||presets.garden,source?'project':'garden');
 new ResizeObserver(()=>{player.view.fit();renderTimeline();dirty=true;}).observe($('#stage'));
 player.view.fit();repaint();requestAnimationFrame(frame);
 window.StudioCapture={capture,resource,seek,probe,stats:()=>metrics};
})();
