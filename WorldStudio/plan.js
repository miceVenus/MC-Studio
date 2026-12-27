(function(){
 'use strict';
 const {$,$$,options,toggle,note,download,esc,slider}=UI;
 const {vec,palette,goal}=SiteAtlas;
 UI.mount();
 const canvas=$('#map'),effect=$('#effect');
 const mask={bounds:true,terrain:true,planned:true,placed:true,predictions:true,footing:true,markers:true,paths:true,issues:true,grid:true};
 const style={speed:.095,count:6,trail:.86,glow:1.2,base:'#32dfc2',tip:'#ffe896'};
 const s={camera:null,instance:0,selected:null,pin:null,mask,style,tab:'checks',mode:'world',uid:null};
 const history=UI.history(40),keyName='world-site';
 const flow=()=>s.mode==='flow',active=()=>s.result.projections[s.instance];
 let entry,dirty=true,display,clock=18,running=true,stamp=0,info,view,drag,mod=false,token=0;
 const origin=()=>s.data.project.instances[s.instance].origin;
 const detail=(fields)=>`<div class="tip">${Object.entries(fields).map(([name,v])=>`<span>${esc(name)}</span><span>${esc(v)}</span>`).join('')}</div>`;
 const labels={synthetic:'合成地形',snapshot:'实机快照',unknown:'地形未知','vanilla-base':'原版基础列'};
 function error(e){$('#failure').hidden=false;$('#failure').textContent=e.message;}
 $('#failure').onclick=()=>$('#failure').hidden=true;
 function stage(key){
   const item=SiteInput.cases.find(c=>c.key===key);
   if(!item)throw Error('未知选址方案 '+key);
   const data={...structuredClone(item.data),structure:SiteInput.structures[item.structure]};
   const result=WorldSite.survey(data);
   entry=item;mod=false;s.data=data;s.result=result;s.selected=null;s.pin=null;s.instance=0;
   s.ceiling=data.grid?StudioCore.clamp(goal(result.projections[0])[1]+6,data.grid.minY,data.grid.maxY-1):undefined;
   history.clear();$('#case').value=key;$('#failure').hidden=true;
   s.tab='checks';s.uid=active().paths[0]?.uid??null;
   mode(data.grid||data.source?'site':'world');
 }
 // Import and recompute in isolation. The current view is swapped only after validation.
 function commit(next,save=true,fit=true){
   const result=WorldSite.survey(next);
   if(save)history.save(s.data);
   if(next.grid!==s.data.grid)s.ceiling=next.grid?next.grid.maxY-1:undefined;
   s.result=result;s.data=next;mod=true;
   s.instance=Math.min(s.instance,result.projections.length-1);
   s.selected=null;s.pin=null;$('#failure').hidden=true;
   mode(s.mode,fit);
 }
 function undo(forward){
   const old=history.go(s.data,forward);if(old)commit(old,false);
 }
 function move(pos){
   if(s.data.receipts.length)throw Error('回执记录不可移动。请先复制为规划。');
   const project=structuredClone(s.data.project);
   project.instances[s.instance].origin=pos;
   commit({...s.data,project});
 }
 function mode(m,fit=true){
   if(m==='flow'&&!active().paths.length)m='site';
   if(m!=='flow')display?.streams.clear();
   canvas.hidden=m==='flow';effect.hidden=m!=='flow';$('#flowBar').hidden=m!=='flow';
   $('#zooms').hidden=m==='flow';
   if(m==='flow'){
     try{
       if(!display)display=new EnvironmentFlow.Display(effect,()=>dirty=true);
       if(!active().paths.some(p=>p.uid===s.uid))s.uid=active().paths[0].uid;
       display.view.fit(1.6);
       display.mount(s.data.structure,active(),s.uid,s.style,fit);
       stamp=performance.now();
     }catch(e){error(e);return mode('site');}
     s.tab='instances';
   }
   s.mode=m;
   for(const el of $$('[data-mode]')){
     toggle(el,el.dataset.mode===m);
     if(el.dataset.mode==='flow')el.disabled=!active().paths.length;
   }
   if(fit)s.camera=null;
   refresh();
 }
 function focus(at,modeName='site',restore=true){
   const scale=s.camera?.scale??13;
   if(flow()||s.mode!==modeName)mode(modeName);
   const cam=SiteAtlas.viewport(modeName,s.data.project,active(),canvas.clientWidth,canvas.clientHeight);
   if(modeName==='site'){
     cam.scale=restore?cam.scale:scale;
     cam.cx=at[0]+.5;cam.cz=at[2]+.5;
   }
   s.camera=cam;dirty=true;
 }
 function selectIssue(item){
   const idx=s.result.projections.findIndex(p=>p.instanceId===item.instanceId);
   if(idx>=0)s.instance=idx;
   s.pin=null;s.selected=item;
   mask.issues=true;
   const broad=['bounds','overlap','spawn_bounds','spawn_inside'].includes(item.rule);
   focus(item.world,broad?'world':'site');
   if(s.tab!=='checks')s.tab='checks';
   refresh();
 }
 function marker(id){
   const item=Object.values(active().markers).find(m=>m.uid===id);
   if(!item)return;
   s.pin={at:item.at,name:id};s.selected=null;
   focus(item.at);panel();
 }
 function mapping(value){
   return value.map(v=>Number(v.toFixed(3))).join('  ');
 }
 function refresh(){
   const {report:r}=s.result,d=s.data.project,p=active(),a=r.summary;
   const tone=a.evidence==='snapshot'?'#92caff':a.evidence==='synthetic'?'#e8c17b':'#acbcc8';
   const source=$('#source');
   source.style.setProperty('--badge',tone);source.textContent=labels[a.evidence];
   $('#identity').textContent=d.dimension+'   ·   seed '+d.seed+(mod?'   ·   已修改':'');
   $('#revision').textContent=p.structureId+'   ·   '+p.structureRevision.slice(0,12);
   $('#inspect').textContent=flow()?'沿路径累计弧长采样':'滚轮缩放 · 拖动平移 · 单击查格';
   const limited=d.bounds.x[1]-d.bounds.x[0]+1;
   const width=d.bounds.z[1]-d.bounds.z[0]+1;
   const status=p.status==='placed'?'历史回执':'规划';
   const html=`<div class="row spread"><h1>${esc(flow()?s.uid:p.structureId)}</h1><span class="pill" style="--badge:${palette[p.status]}">${status}</span></div>
    <div class="id">${esc(d.dimension)}　 ·　 ${esc(d.seed)}</div>
    <div class="row spread hint"><span>${flow()?'实例 '+esc(p.instanceId.slice(0,17)):'边界 '+limited+' × '+width+' 格'}</span><span>${labels[a.evidence]}${a.resolution?' · 步长 '+a.resolution:''}</span></div>`;
   const counts=flow()?[['弧长 / 格',active().paths.find(l=>l.uid===s.uid).arcLength.at(-1).toFixed(3)],['局部采样点',active().paths.find(l=>l.uid===s.uid).points.length],['流动光点',style.count,'var(--accent)']]:
      [['建筑实例',r.stats.instances],['冲突与警告',r.issues.length,r.issues.length?'var(--hot)':'var(--accent)'],['待核实',r.unknown.length,r.unknown.length?'var(--warm)':'var(--accent)']];
   $('#summary').innerHTML=html+`<div class="counts">${counts.map(([l,v,k])=>`<span style="--badge:${k??'var(--ink)'}">${l}<b>${v}</b></span>`).join('')}</div>`;
   $('#placement').disabled=mod;$('#style').disabled=!p.paths.length;
   $('#dependencyNote').textContent=mod?'当前原点或输入已修改。请先保存选址工程，通过 WorldStudio.placement plan 生成与新工程匹配的放置记录。':
      '原始记录依赖 '+entry.placement.dependencies.length+' 个文件。转交时保留配套目录与修订。';
   panel();dirty=true;
 }
 function asideChecks(){
   const r=s.result.report,{summary:a,issues:list,unknown}=r;
   const reasons={synthetic:'人工测试列只用于验证规则。未覆盖的区域保留未知。',snapshot:
     s.data.receipts.length?'这是放置时刻的实机列和回执。样件随后已复原。':'实机地形快照。规划轮廓不代表已经放置。',unknown:
     s.data.source?'缺列 '+s.data.source.missingColumns+'，未采 '+s.data.source.remaining+'。未生成替代网格。':'仅检查规划坐标与边界。地基、入口与视线等待实机采样。','vanilla-base':'原版基础地形未包含最终地表装饰与结构。'};
   const line=(v,i,missing=false)=>{
     const accent=missing?'#dabd83':v.severity==='warning'?'#eeae66':'#ff8c80';
     const selected=v===s.selected;
     return `<button class="issue" style="--badge:${accent}" data-issue="${(missing?'u':'i')+i}" aria-pressed="${selected}">
       <div class="row spread"><strong>${esc(v.title)}${v.worlds?.length>1?'　× '+v.worlds.length:''}</strong><span class="location">${vec(v.world)}</span></div>
       <div class="description">${esc(v.detail)}</div>
       <div class="row spread micro"><span class="mono">${esc(v.markerUid??v.instanceId??'world')}</span><span>${esc(v.owner)}</span></div>
       ${selected?`<div class="description">${esc(v.suggestion)}</div>`:''}
       </button>`;
   };
   return `<div class="section stack">
     <div class="report-teaser">${esc(reasons[a.evidence])}</div>
     ${list.length?list.map((v,i)=>line(v,i)).join(''):`<div class="row spread"><span class="accent">已知范围内无冲突</span><span class="micro">${r.stats.markers} 个标记</span></div>`}
     </div><div class="section stack">
       <div class="row spread"><h3>待核实 · ${unknown.length}</h3><span class="hint">缺失项独立保留</span></div>
       ${unknown.map((v,i)=>line(v,i,true)).join('')||'<span class="hint">无待补采位置</span>'}
     </div><div class="section stack">
       <h3>证据范围</h3>
       ${detail({'地形来源':a.source,'采样列数':a.samples,'群系采样 Y':a.biomeY??'—','承重采样':r.stats.supported+' / '+r.stats.bearing,'设计留空':r.stats.bridge+r.stats.overhang,'会话':a.session??'—'})}
       <div class="subtle">${esc(r.scope)}</div>
     </div>`;
 }
 function coordinates(){
   const p=active(),locked=!!s.data.receipts.length;
   const selector=Object.fromEntries(s.result.projections.map((q,i)=>[i,q.instanceId]));
   return `<div class="section stack">
    <label class="field">结构实例<select id="instance">${options(selector,s.instance)}</select></label>
    <div class="row spread"><h3>最小角 · XYZ</h3><span class="hint">世界格</span></div>
    <div class="formtriple origin">${origin().map((v,i)=>`<input type="number" step="1" data-axis="${i}" aria-label="${'XYZ'[i]}" value="${v}" ${locked?'disabled':''}>`).join('')}</div>
    ${locked?'<button id="fork">复制回执位置为新规划</button>':`<div class="row"><button id="north" class="fill">向北 30 格</button><button id="reset" class="fill">原样件位置</button></div>`}
    ${detail({'最大占用格':vec(p.maxInclusive),'建筑尺寸':p.size.join(' × '),'花心脚底':p.markers.boss_center?vec(p.markers.boss_center.at):'—'})}
   </div>`;
 }
 function flowSettings(){
   const p=active(),line=p.paths.find(l=>l.uid===s.uid);
   const list=Object.fromEntries(p.paths.map(line=>[line.uid,line.uid]));
   return `<section class="section stack">
     <label class="field">路径 UID<select id="path">${options(list,s.uid)}</select></label>
     ${slider('speed','格 / tick',style.speed,.005,.5,.005)}
     ${slider('count','光点数',style.count,1,32,1)}
     ${slider('trail','拖尾长度',style.trail,.1,4,.05)}
     ${slider('glow','发光强度',style.glow,0,4,.05)}
     <div class="row spread"><label class="check">前缘<input type="color" data-fx="tip" value="${style.tip}"></label><label class="check">拖尾<input type="color" data-fx="base" value="${style.base}"></label></div>
     ${detail({'起点':vec(line.points[0]),'终点':vec(line.points.at(-1)),'路径':line.closed?'闭合环绕':'开放折线'})}
     <code id="reading" class="accent"></code>
     <p class="subtle">位置来自本实例及局部路径。绿叶与石台是预览布景。开放折线到终点后收尾，再从起点发出。</p>
    </section>`;
 }
 function asideInstances(){
   const p=active();
   return coordinates()+(flow()?flowSettings():`<div class="stack section"><div class="row spread"><h3>实例标记 · ${Object.keys(p.markers).length}</h3><span class="hint">定位到世界格</span></div>
    ${Object.values(p.markers).map(m=>`<button class="marker spread" data-uid="${esc(m.uid)}" aria-pressed="${s.pin?.name===m.uid}"><span>${esc(m.uid)}</span><span class="sub">${vec(m.at)}</span></button>`).join('')}</div>`);
 }
 function asideLayers(){
   const d=s.data.project,stats=s.result.report.stats;
   return `<div class="section stack"><h3>空间图层</h3>
    ${s.data.grid?slider('ceiling','显示至 Y',s.ceiling,s.data.grid.minY,s.data.grid.maxY-1,1):''}
    ${Object.entries({bounds:['世界边界','#92b1c4'],terrain:['采样地形','#3f7a71'],planned:['规划建筑',palette.planned],placed:['实机放置 · 回执',palette.placed],predictions:['预测结构',palette.prediction],
      footing:['承重、桥洞与悬挑',palette.bearing],markers:['局部标记',palette.spawn],paths:['环境路径',palette.path],issues:['冲突与警告',palette.issue],grid:['坐标网格','#6f8b9c']}).map(([k,[label,shade]])=>{
       const n={planned:s.result.projections.filter(p=>p.status==='planned').length,placed:s.data.receipts.length,predictions:d.predictions?.length??0,markers:stats.markers,paths:stats.paths,issues:s.result.report.issues.length}[k];
       return `<label class="check" style="--chip:${shade}"><input type="checkbox" data-layer="${k}" ${mask[k]?'checked':''}><span class="swatch"></span>${label}<span class="spacer"></span><span class="micro">${n??''}</span></label>`;
      }).join('')}
      <p class="hint">预测只显示工程提供的数据。规划与实机快照使用不同图层。</p></div>
     <div class="section stack"><h3>坐标约定</h3>${detail({'东 +X':d.bounds.x.join(' … '),'南 +Z':d.bounds.z.join(' … '),'世界出生格':d.spawn?vec(d.spawn):'—','旋转 / 镜像':'0 / none'})}
     <div class="hint">坐标范围包含首末格。浅色斜纹为桥洞、悬挑或采样间隙。拖动地图平移，滚轮缩放。</div></div>`;
 }

 function panel(){
   for(const el of $$('[data-tab]'))toggle(el,s.tab===el.dataset.tab);
   const node=$('#panel');
   const oldScroll=node.scrollTop;
   node.innerHTML=s.tab==='checks'?asideChecks():s.tab==='instances'?asideInstances():asideLayers();
   node.scrollTop=oldScroll;
   for(const el of $$('[data-issue]'))el.onclick=()=>{
     const value=el.dataset.issue;
     selectIssue(s.result.report[value[0]==='u'?'unknown':'issues'][+value.slice(1)]);
   };
   for(const el of $$('[data-layer]'))el.onchange=()=>{
     mask[el.dataset.layer]=el.checked;
     dirty=true;
   };
   for(const el of $$('[data-uid]'))el.onclick=()=>marker(el.dataset.uid);
   if($('#instance'))$('#instance').onchange=e=>{s.instance=+e.target.value;s.pin=s.selected=null;mode(s.mode);};
   if($('#fork'))$('#fork').onclick=()=>{
     const data=structuredClone(s.data);data.receipts=[];
     for(const [i,r] of data.project.instances.entries())r.instanceId='plan-'+(i+1);
     commit(data);note('已复制为规划，地形仍是原放置时刻的快照');
   };
   if($('#north'))$('#north').onclick=()=>move(StudioCore.add(origin(),[0,0,-30]));
   if($('#reset'))$('#reset').onclick=()=>move(s.data.structure.bundle.origin.slice());
   for(const el of $$('[data-axis]'))el.onchange=()=>{
     const at=origin().slice();at[+el.dataset.axis]=el.valueAsNumber;
     try{move(at);}catch(e){error(e);panel();}
   };
   if($('#path'))$('#path').onchange=e=>{s.uid=e.target.value;mode('flow');};
   const styleChange=(key,value)=>{
     if(key==='ceiling'){s.ceiling=Math.round(value);dirty=true;return;}
     style[key]=value;
     display.streams.attach(s.data.structure.geometry,active(),s.uid,style);
     if(key==='count')$('#summary .counts span:last-child b').textContent=style.count;
     dirty=true;
   };
   for(const el of $$('[data-fx]'))el.oninput=()=>styleChange(el.dataset.fx,el.value);
   for(const el of $$('[data-prop]')){
     const key=el.dataset.prop;
     const change=()=>{
       let value=el.valueAsNumber;
       if(!Number.isFinite(value))value=style[key];
       value=StudioCore.clamp(value,+el.min,+el.max);
       if(key==='count')value=Math.round(value);
       for(const node of $$('[data-prop="'+key+'"]'))node.value=value;
       styleChange(key,value);
     };
     if(el.type==='range')el.oninput=change;else el.onchange=change;
   }
 }
 function render(){
   if(flow()){
     info=display.draw(clock);
     $('#time').value=clock%200;$('#flowTick').textContent=clock.toFixed(1)+' t';
     const head=info?.heads.find(v=>v.tip);
     if(head){
       const pos=head.path[0].position;
       $('#inspect').textContent='XYZ   '+mapping(pos);
       if($('#reading'))$('#reading').textContent='光点 '+(head.id+1)+'　弧长 '+head.distance.toFixed(3)+' 格';
     }
   }else view=SiteAtlas.draw(canvas,s);
   dirty=false;
 }
 function frame(now){
   if(flow()&&running){clock+=Math.min(250,now-stamp)/50;dirty=true;}
   stamp=now;
   if(dirty)render();
   requestAnimationFrame(frame);
 }
 function zoom(factor,px=canvas.clientWidth/2,py=canvas.clientHeight/2+5){
   if(!view||!s.camera||flow())return;
   const cam=s.camera,old=view.back(px,py);
   const scale=StudioCore.clamp(cam.scale*factor,.000001,200);
   cam.cx=old[0]-(px-canvas.clientWidth/2)/scale;
   cam.cz=old[1]-(py-canvas.clientHeight/2-5)/scale;
   cam.scale=scale;render();
 }
 const speed=()=>{running=!running;$('#run').innerHTML=UI.icon(running?'pause':'play');stamp=performance.now();};
 $('#run').onclick=speed;
 $('#time').oninput=e=>{if(running)speed();clock=e.target.valueAsNumber;dirty=true;};
 $('#home').onclick=()=>{s.pin=null;s.selected=null;mode(s.mode);};
 $('#plus').onclick=()=>zoom(1.5);
 $('#minus').onclick=()=>zoom(1/1.5);
 $('#undo').onclick=()=>undo(false);$('#redo').onclick=()=>undo(true);
 for(const el of $$('[data-mode]'))el.onclick=()=>{s.pin=null;mode(el.dataset.mode);};
 for(const el of $$('[data-tab]'))el.onclick=()=>{
   if(flow()&&el.dataset.tab!=='instances')mode('site');
   s.tab=el.dataset.tab;panel();$('#panel').scrollTop=0;
 };
 canvas.onwheel=e=>{e.preventDefault();zoom(Math.exp(-e.deltaY*.0018),e.offsetX,e.offsetY);};
 canvas.onpointerdown=e=>{
   if(drag||!s.camera)return;
   drag={cx:s.camera.cx,cz:s.camera.cz,x:e.clientX,y:e.clientY,id:e.pointerId};
   canvas.setPointerCapture(e.pointerId);
 };
 function cell(u,v){
   const [x,z]=view.back(u,v).map(Math.floor),g=s.data.grid;
   const index=WorldSite.index(g,x,z),top=index<0?null:WorldSite.top(g,index,s.ceiling);
   return {x,z,index,top};
 }
 canvas.onpointermove=e=>{
   if(!view||!s.camera)return;
   if(drag&&e.pointerId===drag.id){
     s.camera.cx=drag.cx-(e.clientX-drag.x)/s.camera.scale;
     s.camera.cz=drag.cz-(e.clientY-drag.y)/s.camera.scale;dirty=true;return;
   }
   const {x,z,top,index}=cell(e.offsetX,e.offsetY);
   $('#inspect').textContent='X '+x+'   Z '+z+'   '+(top?'Y '+top.y+'  '+top.id:index<0?'未采样':'全空气');
 };
 canvas.onlostpointercapture=()=>drag=null;
 canvas.onpointerup=e=>{
   if(!view||!drag||e.pointerId!==drag.id||Math.hypot(e.clientX-drag.x,e.clientY-drag.y)>5)return;
   drag=null;
   const {x,z,top,index}=cell(e.offsetX,e.offsetY);
   const near=pos=>{const [a,b]=view.xy(pos);return Math.hypot(a-e.offsetX,b-e.offsetY)<Math.max(9,s.camera.scale*.5);};
   const hit=s.result.report.issues.find(i=>near(i.world));
   if(hit&&mask.issues){selectIssue(hit);return;}
   const mark=Object.values(active().markers).find(m=>near(m.at)&&m.kind!=='region');
   if(mark&&mask.markers){marker(mark.uid);return;}
   if(top){
     s.pin={at:[x,top.y,z],name:top.id};s.selected=null;dirty=true;
   }else note(index<0?'该格未采样，不使用插值填充':'本列均为空气');
 };
 $('#case').onchange=e=>{
   try{token++;stage(e.target.value);$('#panel').scrollTop=0;}catch(err){e.target.value=entry.key;error(err);}
 };
 $('#shot').onclick=()=>{
   render();download(entry.key+'-'+s.mode+'.png',(flow()?effect:canvas).toDataURL(),'image/png');
 };
 $('#project').onclick=()=>download(entry.key+'.site.json',s.data.project);
 $('#report').onclick=()=>download(entry.key+'.report.json',{...s.result.report,instances:s.result.projections});
 $('#placement').onclick=()=>download('placement.json',entry.placement);
 function flowResource(){
   const p=active(),line=p.paths.find(v=>v.uid===s.uid)??p.paths[0];
   if(!line)throw Error('当前样件没有可用路径');
   return {format:'vfx-flow/1',id:'web:probe_flow',instanceId:p.instanceId,structureId:p.structureId,
     structureRevision:p.structureRevision,pathUid:line.uid,style:structuredClone(style)};
 }
 $('#style').onclick=()=>download('environment.flow.json',flowResource());
 const checksum=async bytes=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),n=>n.toString(16).padStart(2,'0')).join('');
 async function receive(files){
   const index=++token;
   if(!files.length||files.length>2)throw Error('单独打开选址工程、参考网格，或同时选择实机 grid.json 与 source.json');
   const records=await Promise.all(files.map(async f=>{
     if(f.size>48*1048576)throw Error(f.name+' 超出 48 MiB');
     const bytes=await f.arrayBuffer(),doc=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));
     return {file:f.name,doc,sha:await checksum(bytes)};
   }));
   if(index!==token)return;
   const find=fmt=>records.find(r=>r.doc.format===fmt);
   const project=find('world-site/1'),raw=find('studio-grid/1'),meta=find('web-grid-source/1');
   if(project&&records.length===1){
     commit({...s.data,project:project.doc,receipts:[]});
   }else if(raw||meta){
     const grid=raw?.doc,source=meta?.doc;
     if(project||records.length!==Number(!!raw)+Number(!!meta))throw Error('请分别打开工程与地形，避免重复或未知文件');
     if(grid?.source==='external'||source){
       const fail=(k,expected,got)=>StudioGeometry.eq(got,expected,'source.json',k,'重新获取 GameBridge 同次返回的两个文件');
       if(!source)throw Error('缺少 source.json，请同时选中两个文件');
       fail('source','external',source.source);fail('order','x-fast',source.order);
       fail('complete',!!grid,source.complete);
       fail('columns + missingColumns + remaining',source.size**2,source.columns+source.missingColumns+source.remaining);
       if(source.id?.startsWith('gamebridge:sample/')){
         const unsigned={...source};delete unsigned.revision;
         const hash=await checksum(new TextEncoder().encode(JSON.stringify(unsigned)));
         fail('revision',hash,source.revision);
       }
       if(grid){
         fail('state','complete',source.state);fail('missingColumns',0,source.missingColumns);fail('remaining',0,source.remaining);
         fail('gridSha256',raw.sha,source.gridSha256);
         fail('dependencies.length',1,source.dependencies?.length);
         fail('dependencies[0].path','grid.json',source.dependencies[0].path);
         fail('dependencies[0].sha256',raw.sha,source.dependencies[0].sha256);
       }else fail('dependencies.length',0,source.dependencies?.length);
     }
     if(index!==token)return;
     commit({...s.data,grid:grid??null,source:source??null,gridSha256:raw?.sha??null,receipts:[]});
   }else throw Error('无法识别选址工程或地形来源文件');
   note('已校验并载入新数据');
 }
 $('#load').onclick=()=>$('#in').click();
 $('#in').onchange=async e=>{
   const files=Array.from(e.target.files);
   e.target.value='';if(!files.length)return;
   try{await receive(files);}catch(err){error(err);}
 };
 UI.keys(e=>{
   if(e.code==='Space'&&flow()){e.preventDefault();speed();}
   else if(e.code==='KeyR')$('#home').click();
   else if(e.code==='Equal')zoom(1.5);else if(e.code==='Minus')zoom(1/1.5);
 });
 $('#case').innerHTML=options(Object.fromEntries(SiteInput.cases.map(v=>[v.key,v.label])));
 stage(SiteInput.cases[0].key);
 new ResizeObserver(()=>{
   if(flow())display.view.fit(1.6);else s.camera=null;
   dirty=true;
 }).observe($('#space'));
 window.WorldPlanner={
   stage,mode,receive,move,flowResource,
   get result(){return structuredClone(s.result);},
   get project(){return structuredClone(s.data.project);},
   get streams(){return display?.streams.active.size??0;},
   inspect(pos){return WorldSite.block(s.data.grid,pos);},
   capture(name,tick=18){
     mode(name);clock=tick;running=false;$('#run').innerHTML=UI.icon('play');render();
     return {png:(flow()?effect:canvas).toDataURL(),heads:flow()?info.heads:undefined,stats:flow()?info.metrics:s.result.report.stats};
   }
 };
 requestAnimationFrame(frame);
})();
