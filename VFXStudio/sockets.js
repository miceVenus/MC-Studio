(function(){
 'use strict';
 UI.mount();
 const {$,$$,esc,icon,options,note,download,toggle}=UI;
 const C=StudioCore,I=StudioInterface;
 const canvas=$('#image'),player=new SocketPlayer(canvas),history=UI.history(40);
 const camera=()=>({target:[0,1.88,1.54],yaw:-39,pitch:19,distance:12.45,fov:34});
 const view={camera:camera(),character:true,pins:false,danger:true,volume:false,axes:false,solo:false,cue:'fx_warn'};
 const names={gather:'晶核回流',charge:'挂点蓄能',warn:'锁点预警',impact:'碎晶冲击',debris:'碎晶飞溅',clear:'退潮清理'};
 const tones={gather:'#78dacc',charge:'#77c3f3',warn:'#ffc474',impact:'#e296fd',debris:'#a298f5',clear:'#9fb4c9'};
 const actions={pulse:'脉冲'};
 let pkg,doc,program,clip,stage,changed=false,tick=19,playing=false,speed=1,tab='bind',dirty=false;
 let last=0,length=45,info,drag=false,loadToken=0;
 const pct=value=>100*value/length+'%';
 const keyword=e=>e.binding.signal.split('/').at(-1);
 const name=e=>names[keyword(e)]??e.binding.signal;
 const tone=e=>tones[keyword(e)]??'#8cd5ce';
 const current=()=>program.events.find(e=>e.cue.id===view.cue);
 const fileKey=()=>pkg.entity.split(':')[1].replaceAll('/','-');
 function error(e){
   $('#error').textContent=e.message;$('#error').hidden=false;
 }
 $('#error').onclick=()=>$('#error').hidden=true;
 function check(next,bundle){
   if(next.format!=='web-vfx-session/1'||next.entity!==bundle.entity||next.revision!==bundle.revision||
      next.interfaceSha256!==bundle.digest)throw Error('编排与当前接口包不匹配，请先载入同版本 interface.zip');
   I.validateBindings(bundle,next.bindings,next.effects);
 }
 function open(input,session=null){
   const next=session??{format:'web-vfx-session/1',revision:input.revision,entity:input.entity,interfaceSha256:input.digest,
     bindings:I.bindings(input.timeline),effects:structuredClone(Reef.catalog)};
   if(!next.bindings?.length)throw Error("当前包没有可编排的 fx 信号");
   check(next,input);
   const first=next.bindings[0].clip;
   const variant=Object.values(input.sequences).find(s=>s.clip===first);
   const fresh=I.resolve(input,next.bindings,next.effects,first,variant.stage);
   if(!fresh.events.length)throw Error('该动作没有可用的表现绑定');
   pause();pkg=input;doc=structuredClone(next);clip=first;stage=variant.stage;view.cue='fx_warn';
   view.character=pkg.revision===ReefInput.model?.revision;
   toggle($('#character'),view.character);$('#character').disabled=!view.character;
   view.camera=camera();changed=false;history.clear();$('#error').hidden=true;
   const choices=Array.from(new Set(next.bindings.map(b=>b.clip)));
   $('#action').innerHTML=options(Object.fromEntries(choices.map(c=>[c,(actions[c]||c)+' · '+c])),clip);
   const cue=fresh.events.find(e=>e.cue.id==='fx_warn')??fresh.events[0];
   tick=cue.tick+Math.min(3,Math.max(0,cue.end-cue.tick-1));
   rebuild();
   if(!view.character)note('只有骨架与挂点，缺少同修订外观模型');
   if(pkg.warnings.length)error(Error(pkg.warnings.join('。')));
 }
 function edit(fn){
   const next=structuredClone(doc),selected=current(),index=doc.bindings.indexOf(selected.binding);
   const key=Object.keys(doc.effects).find(k=>doc.effects[k].id===selected.effect.id);
   try{
     fn(next.bindings[index],next.effects[key],next);
     check(next,pkg);
   }catch(e){error(e);panel();return false;}
   history.save(doc);doc=next;changed=true;$('#error').hidden=true;rebuild();return true;
 }
 function undo(forward){
   const old=history.go(doc,forward);if(old){doc=old;changed=true;rebuild();}
 }
 function rebuild(){
   program=I.resolve(pkg,doc.bindings,doc.effects,clip,stage);
   if(!current())view.cue=program.events[0].cue.id;
   length=Math.max(program.seq.length,...program.events.map(e=>e.end));
   $('#tick').max=length;
   $('#end').textContent=' / '+length+' t';
   $('#identity').textContent=pkg.entity+'   ·   '+(changed?'未导出':'摘要已校验')+'   ·   '+program.seq.poses.length+' 帧姿态';
   $('#revision').textContent='revision  '+pkg.revision.slice(0,12);
   const stages=Object.values(pkg.sequences).filter(s=>s.clip===clip&&s.events.some(e=>e.track==='fx'));
   $('#variants').innerHTML=stages.map(s=>`<button data-stage="${s.stage}" aria-pressed="${s.stage===stage}">${s.stage===1?'一':s.stage===2?'二':s.stage}阶段</button>`).join('');
   $('#variants').hidden=stages.length<2;
   for(const b of $$('[data-stage]'))b.onclick=()=>{
     pause();stage=+b.dataset.stage;rebuild();seek(current().start);
   };
   $('#hit').disabled=program.seq.hit==null;
   timeline();panel();seek(tick);
 }
 function pause(){playing=false;$('#play').innerHTML=icon('play');}
 function play(){
   if(playing)return pause();
   if(tick>=length)seek(0);
   $('#play').innerHTML=icon('pause');playing=true;last=performance.now();
 }
 function select(id,jump=false){
   view.cue=id;pause();timeline();panel();
   seek(jump?current().start:tick);
 }
 function seek(value){
   tick=C.clamp(value,0,length);
   if(document.activeElement!==$('#tick'))$('#tick').value=+tick.toFixed(1);
   const bar=$('.ruler'),cursor=$('#cursor');
   cursor.style.left=bar.offsetLeft+bar.offsetWidth*tick/length+'px';
   dirty=true;
 }
 function timeline(){
   const head=$('#lanes'),width=head.clientWidth;
   const step=Math.max(1,Math.ceil(length/(width>600?10:6)/5)*5);
   const ticks=Array.from({length:Math.floor(length/step)+1},(_,i)=>i*step);
   head.style.setProperty('--step',pct(step));
   head.innerHTML=`<div class="lane"><span class="hint" style="padding-left:15px">信号　${program.events.length}　·　tick</span>
    <div class="ruler">${ticks.map(t=>`<span style="left:${pct(t)}">${t}</span>`).join('')}</div></div>`+
   program.events.map(e=>`<div class="lane ${e.cue.id===view.cue?'active':''}" style="--tone:${tone(e)}">
    <button data-cue="${esc(e.cue.id)}" class="channel"><span style="color:var(--tone)">◆</span>${esc(name(e))}<span class="mono">${e.tick} t</span></button>
    <div class="track"><span class="flag" style="left:${pct(e.tick)}"></span>
      <button title="${esc(e.binding.signal)} · ${e.start}–${e.end}" class="bar" data-cue="${esc(e.cue.id)}" style="left:${pct(Math.max(0,e.start))};width:${pct(Math.max(0,e.end-Math.max(0,e.start)))}">${e.end-e.start<length*.13?e.start:e.start+' – '+e.end}</button>
    </div></div>`).join('')+'<span id="cursor"></span>';
   for(const b of $$('[data-cue]'))b.onclick=()=>select(b.dataset.cue,true);
 }
 const lanes=$('#lanes');
 function scrub(e){
   const a=$('.ruler').getBoundingClientRect();
   seek(Math.round((e.clientX-a.left)/a.width*length*(e.shiftKey?10:1))/(e.shiftKey?10:1));
 }
 lanes.onpointerdown=e=>{
   if(e.target.closest('button')||!e.target.closest('.ruler,.track'))return;
   pause();drag=true;lanes.setPointerCapture(e.pointerId);scrub(e);
 };
 lanes.onpointermove=e=>{if(drag)scrub(e);};
 lanes.onlostpointercapture=()=>drag=false;
 function render(t){
   info=player.drawLink(pkg,program,ReefInput.model,t,view);
   const {live,particleCount,anchor,poseTick,contact,projected}=info;
   $('#stats').textContent=particleCount+' 粒子　·　'+live.length+' 轨道组'+(contact?.region?'　·　dive   '+contact.region.path.length+' 点   r '+contact.region.radius:'');
   $('#sourceTick').textContent='原动画  '+Number(poseTick.toFixed(2))+' t';
   const pin=$('#pin');
   pin.hidden=!view.pins||!projected||projected[2]<=0;
   if(!pin.hidden){pin.style.left=projected[0]*100+'%';pin.style.top=projected[1]*100+'%';pin.textContent=current().binding.socket;}
   for(const el of $$('[data-component]'))el.textContent=anchor.position[+el.dataset.component].toFixed(4);
   for(const el of $$('[data-time]'))el.classList.toggle('active',+el.dataset.time===Math.floor(tick));
   if($('#life'))$('#life').textContent=live.includes(view.cue)?'播放中':tick<current().start?'待触发':'已结束';
   dirty=false;
 }
 function frame(now){
   if(program){
     if(playing){
       const time=tick+(now-last)*.02*speed;last=now;
       seek(time>=length?time%length:time);
     }
     if(dirty)render(tick);
   }
   requestAnimationFrame(frame);
 }

 function panel(){
   const node=$('#panel'),sel=current();
   const {binding:b,effect,start,end,cue,tick:actual,sourceTick}=sel;
   const region=program.seq.contact?.region;
   const show=(id,label)=>`<label class="check"><input type="checkbox" data-show="${id}" ${view[id]?'checked':''}>${label}</label>`;
   const field=(id,label,values)=>`<label class="field">${label}<select data-field="${id}">${options(values,b[id])}</select></label>`;
   const head=`<div class="section stack">
    <div class="row spread"><h2>${esc(name(sel))}</h2><span class="unit" id="life"></span></div>
    <div class="row spread"><span class="cueName" style="--tone:${tone(sel)}">${esc(b.signal)}</span><span class="mono sub">${esc(cue.id)}</span></div>
    <div class="readout">${['触发','原动画','有效区间'].map((l,i)=>`<span>${l}<b>${[actual,sourceTick,start+' – '+end][i]} t</b></span>`).join('')}</div>
    </div>`;
   if(tab==='bind'){
     const variants=Object.values(pkg.sequences).filter(s=>s.clip===clip);
     const sockets=Object.fromEntries(Object.entries(pkg.aliases).map(([k,a])=>[k,k===a?a:k+'　→　'+a]));
     const list=Object.fromEntries(Object.values(doc.effects).map(d=>[d.id,d.name]));
     node.innerHTML=head+`<div class="stack section">
       ${field('socket','实体挂点',sockets)}
       <div class="formpair">
        ${field('mode','位姿',{snapshot:'触发时固定',follow:'逐帧跟随'})}
        ${field('stop','停止策略',{impact:'命中时',lifetime:'寿命结束',clear:'施法结束'})}
       </div>
       <label class="row spread">相对信号偏移 / tick<input style="width:85px" type="number" min="-200" max="200" id="offset" value="${b.offsetTicks}"></label>
       ${b.offsetTicks<0?'<span class="error">负偏移仅供离线预演。实机需改用更早的信号。</span>':''}
       ${variants.length<2?'':`<label class="check"><input id="singleStage" type="checkbox" ${b.stage?'checked':''}>仅此阶段覆盖绑定</label>`}
       ${field('effect','效果资源',list)}
       <div class="row spread"><code class="mono sub">${esc(b.effect)}</code><button id="goAsset" class="ghost">编辑 ${icon('fx')}</button></div>
     </div>
     <div class="stack section"><div class="row spread"><h3>挂点位置</h3><span class="hint">实体局部 · 格</span></div>
       <div class="readout">${['X','Y','Z'].map((l,i)=>`<span>${l}<b data-component="${i}">–</b></span>`).join('')}</div>
       <div class="row spread">${show('axes','显示方向轴')}${show('solo','独显选中效果')}</div>
     </div>
     <div class="stack section"><h3>判定与表现</h3>
       <p class="wide-note">${region?`判定体使用 ${region.path.length} 点扫掠，半径 ${region.radius} 格。橙色地面表示扫掠投影。`:
          program.seq.contact?`锁点半径 ${program.seq.contact.radius} 格。`:'缺少判定采样，只能预览特效。'}
       离线锁点为样例。实机以服务端锁点与判定为准。</p>
     </div>`;
     for(const el of $$('[data-field]'))el.onchange=()=>edit(binding=>binding[el.dataset.field]=el.value);
     $('#offset').onchange=e=>edit(binding=>binding.offsetTicks=e.target.valueAsNumber);
     if($('#singleStage'))$('#singleStage').onchange=e=>edit((binding,source,copy)=>{
       if(e.target.checked)copy.bindings.push({...binding,stage});
       else copy.bindings.splice(copy.bindings.indexOf(binding),1);
     });
     $('#goAsset').onclick=()=>changeTab('asset');
   }else if(tab==='asset'){
     const number=(track,i,key,label)=>`<label class="field">${label}<input type="number" data-value="${i}" data-key="${key}" step="${key==='count'?1:.01}" value="${track[key]}"></label>`;
     node.innerHTML=head+`<div class="stack section">
       <h3>${esc(effect.name)}　<span class="unit">${effect.duration} t</span></h3>
       <code class="mono sub">${esc(effect.id)}</code>
       <div class="row"><button id="edit" class="fill">编辑 JSON</button><button id="export" class="fill">导出 vfx/1 ${icon('download')}</button></div>
       <div class="hint">共 ${doc.bindings.filter(x=>x.effect===effect.id).length} 条绑定引用该资源。修改将同步生效。</div>
       ${effect.tracks.map((t,i)=>`<div class="asset stack"><div class="row spread">
         <label class="check"><input type="checkbox" data-enable="${i}" ${t.enabled===false?'':'checked'}>${esc(t.name)}</label>
         <span class="micro">${esc(t.kind)}　${t.start}–${t.end}</span></div>
         <div class="formtriple">${Object.entries({count:'数量',glow:'发光',radius:'半径'}).filter(([k])=>typeof t[k]==='number').map(([k,label])=>number(t,i,k,label)).join('')}
           ${typeof t.color==='string'?`<label class="field">颜色<input type="color" data-value="${i}" data-key="color" value="${esc(t.color)}"></label>`:''}</div>
       </div>`).join('')}
       ${show('solo','独显选中效果')}
     </div>`;
     for(const el of $$('[data-enable]'))el.onchange=()=>edit((_,src)=>src.tracks[+el.dataset.enable].enabled=el.checked);
     for(const el of $$('[data-value]'))el.onchange=()=>edit((_,src)=>src.tracks[+el.dataset.value][el.dataset.key]=el.type==='color'?el.value:el.valueAsNumber);
     $('#edit').onclick=()=>{pause();$('#text').value=JSON.stringify(effect,null,2);$('#message').textContent='';$('#json').showModal();};
     $('#export').onclick=()=>download(keyword(sel)+'.vfx.json',effect);
   }else{
     const seq=program.seq;
     node.innerHTML=`<section class="section stack"><div class="row spread"><h2>${esc(seq.clip)} · ${seq.stage}</h2><span class="unit">${seq.events.length} 个事件</span></div>
      <div class="hint">按实际施法刻排序，同刻保持源数组顺序。仅 fx 轨道触发特效。</div>
      <div class="row spread micro"><span>施法刻　　 信号 / 事件</span><span>原动画刻</span></div>
      ${seq.events.map((c,i)=>`<button data-row="${i}" data-time="${c.tick}" class="event-row">
       <span class="mono ${c.track==='fx'?'accent':''}">${c.tick}</span>
       <span class="mono">${esc(c.action)}<br><small class="micro">${esc(c.track)} · ${esc(c.id)}</small></span>
       <span class="micro">${c.sourceTick??c.tick} t</span></button>`).join('')}
      <small class="mono sub">${pkg.digest}</small></section>`;
     for(const el of $$('[data-row]'))el.onclick=()=>{
       const c=seq.events[+el.dataset.row];pause();
       if(c.track==='fx'){view.cue=c.id;timeline();}
       seek(c.tick);
     };
   }
   for(const el of $$('[data-show]'))el.onchange=()=>{view[el.dataset.show]=el.checked;dirty=true;};
   dirty=true;
 }
 function changeTab(which){
   tab=which;for(const el of $$('[data-tab]'))toggle(el,el.dataset.tab===tab);
   panel();$('#panel').scrollTop=0;
 }
 function replaceEffect(data){
   VFXStudio.validate(data);
   const key=Object.keys(doc.effects).find(k=>doc.effects[k].id===data.id);
   if(key===undefined)throw Error('效果资源 ID 未被当前编排引用，请保留原始 ID');
   if(!edit((b,d,next)=>next.effects[key]=data))throw Error($('#error').textContent);
 }
 $('#apply').onclick=()=>{
   try{
     const data=JSON.parse($('#text').value);
     if(data.id!==current().effect.id)throw Error('请保留 ID '+current().effect.id);
     replaceEffect(data);$('#json').close();
   }catch(e){$('#message').textContent=e.message;}
 };
 async function loadBytes(bytes,token=++loadToken){
   const input=await I.read(bytes);
   if(token!==loadToken)return;
   // Re-time against the new sequence. A selector mismatch is a hard error.
   const updated=doc&&doc.entity===input.entity;
   const moved=updated&&doc.interfaceSha256!==input.digest;
   open(input,updated?{...doc,revision:input.revision,interfaceSha256:input.digest}:null);
   if(moved){changed=true;rebuild();}
 }
 $('#load').onclick=()=>$('#in').click();
 $('#in').onchange=async e=>{
   const file=e.target.files[0];e.target.value='';
   if(!file)return;
   const token=++loadToken;
   try{
     if(file.size>33554432)throw Error('超过 32 MiB 导入上限');
     if(file.name.toLowerCase().endsWith('.zip'))await loadBytes(new Uint8Array(await file.arrayBuffer()),token);
     else{
       const next=await UI.read(file);
       if(token!==loadToken)return;
       if(next.format==='vfx/1')replaceEffect(next);else open(pkg,next);
     }
     if(token===loadToken)note('已载入 '+file.name);
   }catch(err){if(token===loadToken)error(err);}
 };
 $('#save').onclick=()=>{
   download(fileKey()+'.editor.json',doc);changed=false;rebuild();
 };
 $('#shot').onclick=()=>{
   render(tick);download(fileKey()+'-'+clip+'-'+stage+'-t'+tick.toFixed(1)+'.png',canvas.toDataURL('image/png'),'image/png');
 };
 for(const button of $$('[data-tab]'))button.onclick=()=>changeTab(button.dataset.tab);
 for(const key of ['character','pins','danger','volume'])$('#'+key).onclick=e=>{
   view[key]=!view[key];toggle(e.currentTarget,view[key]);dirty=true;
 };
 $('#action').onchange=e=>{
   pause();clip=e.target.value;stage=Object.values(pkg.sequences).find(s=>s.clip===clip).stage;
   rebuild();seek(current().start);
 };
 $('#tick').onchange=e=>{pause();seek(e.target.valueAsNumber||0);e.target.value=tick;};
 $('#rate').onchange=e=>speed=+e.target.value;
 $('#play').onclick=play;
 $('#hit').onclick=()=>{
   const cue=program.events.find(e=>e.binding.signal==='reef/impact');
   if(cue)select(cue.cue.id);
   pause();seek(program.seq.hit);
 };
 $('#undo').onclick=()=>undo(false);$('#redo').onclick=()=>undo(true);
 $('#next').onclick=()=>{pause();seek(Math.floor(tick)+1);};
 $('#back').onclick=()=>{pause();seek(Math.ceil(tick)-1);};
 $('#home').onclick=()=>{view.camera=camera();dirty=true;};
 UI.keys(e=>{
   const target={Space:'play',ArrowLeft:'back',ArrowRight:'next',KeyR:'home'}[e.code];
   if(target){e.preventDefault();$('#'+target).click();}
 });
 StudioView.orbit(canvas,()=>view.camera,()=>dirty=true,[2,90]);
 new ResizeObserver(()=>{player.view.fit(1.5);if(program){timeline();seek(tick);}}).observe(canvas);
 const inspect=()=>structuredClone({
   clip,stage,tick,sourceTick:info.poseTick,revision:pkg.revision,interfaceSha256:pkg.digest,
   active:info.live,particles:info.particleCount,anchor:info.anchor,cue:view.cue,contact:info.contact,
   events:program.events.map(e=>({cueId:e.cue.id,signal:e.binding.signal,start:e.start,end:e.end,tick:e.tick,sourceTick:e.sourceTick})),
   metrics:info.metrics
 });
 window.SocketStudio={
   get ready(){return !!(pkg&&info);},get resource(){return structuredClone(doc);},loadBytes,
   inspect(){if(dirty)render(tick);return inspect();},
   seek(t){pause();seek(t);render(tick);return inspect();},
   capture(t,options={}){
     pause();
     if(options.clip){clip=options.clip;stage=options.stage??1;$('#action').value=clip;rebuild();}
     if(options.cue)select(options.cue);
     seek(t);render(tick);return {...inspect(),png:canvas.toDataURL()};
   }
 };
 (async()=>{
   const bundle=await I.read(Uint8Array.from(atob(ReefInput.zip),c=>c.charCodeAt(0)));
   if(!loadToken)open(bundle,ReefInput.session);
 })().catch(error);
 requestAnimationFrame(frame);
})();
