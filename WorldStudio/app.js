(function(){
 'use strict';
 UI.mount();
 const {$,$$,esc,toggle,options,icon,download,note,slider}=UI;
 const {clamp,mix,mul,hex,color}=StudioCore,W=WorldStudio,maps=WorldMaps;
 const player=new WorldView.Scene($('#image')),flat=$('#flat'),panel=$('#panel'),hist=UI.history(22);
 const presets=WorldPresets,source=globalThis.STUDIO_SOURCE;
 const failureNames={overlap:'结构重叠',unsupported:'支撑不足',buried:'地基被埋',unreachable:'步行不通',unsafeSpawn:'出生点不安全',
   spawnOutside:'出生点越界',verticalOverflow:'结构超高',missing:'结构不足'};
 const labels={terrain:'三维地形',map:'图层地图',slice:'洞穴剖面',noise:'噪声分解'};
 let doc,grid=null,view,camera,model,report,selection=null,key,tab='terrain',mapHit,chartTime=0,playing=true;
 let dirty=true,geometry=true,changed=false,last=0,fps=0,numFrames=0,measure=0,loading=0,sourceHash,ref=null,historyBegin=null;
 let timer=null,job=null,jobProgress=0,batch=null,surveyCount=50,skybox=false;
 const scene=()=>({...doc,camera:structuredClone(camera)});
 const resource=()=>grid?{format:W.reviewFmt,scene:scene(),grid,view:structuredClone(view)}:{...scene(),view:structuredClone(view)};
 const pct=x=>(x*100).toFixed(1)+'%';
 const format=n=>n.toLocaleString('en-US');
 const biome=name=>W.biomeNames[W.short(name)]||W.short(name);
 const input=(name,label,v,kind='number')=>`<label class="field">${esc(label)}<input aria-label="${esc(label)}" type="${kind}" value="${esc(v)}" data-prop="${name}"></label>`;
 const check=(name,label,v)=>`<label class="check"><input data-view="${name}" type="checkbox" ${v?'checked':''}>${label}</label>`;
 const field=(name,label,opts,v,model=false)=>`<label class="field">${label}<select data-${model?'prop':'view'}="${name}">${options(opts,v)}</select></label>`;
 const modeLabels=(natural=true)=>Object.fromEntries([...(natural?[['natural','自然材质']]:[]),...W.layers(model).map(k=>[k,W.layerNames[k]||k])]);
 const codeText=s=>String(s).replace(/[/:]/g,'-');
 const validateView=(input,g)=>W.validateView(input,g,!!grid);
 function load(data,id){
   const raw=data.format===W.gridFmt,review=data.format===W.reviewFmt;
   if(review)W.validateReview(data);
   const wrapped=raw?W.makeReview(data,presets.ridge):review?data:null;
   const project=wrapped?wrapped.scene:data,sample=wrapped?.grid??null;
   W.validate(project);
   const snapshot=structuredClone(project);
   delete snapshot.view;
   const initial=W.prepare(snapshot,sample);
   const settings=W.validateView(wrapped?.view??project.view??{},initial.g,!!sample);
   model=initial;grid=sample;view=settings;
   if(skybox){skybox=false;player.renderer.setBox(null);}
   clearTimeout(timer);job=null;batch=null;ref=null;historyBegin=null;hist.clear();selection=null;
   doc=snapshot;key=id;camera=structuredClone(doc.camera);tab='terrain';changed=false;
   const items=Object.fromEntries(Object.entries(presets).map(([name,p])=>[name,p.name]));
   if(source)items.project=source.scene?.name||source.name||source.dimension||'工程快照';
   if(id==='file')items.file=doc.name;
   $('#preset').innerHTML=options(items,key);
   report=W.analyze(model);
   $('#source').textContent=grid?(grid.source==='vanilla-1.21.1-base'?'原版基础列':'外部采样'):'参考生成器';
   refresh();redraw();
 }
 function regenerate(prepared=null){
   model=prepared??W.prepare(doc,grid);report=W.analyze(model);
   view.slice=clamp(view.slice,0,model.g.size-1);
   view.cap=clamp(view.cap,model.g.minY,model.g.maxY-1);
   if(view.primary!=='natural'&&!W.layers(model).includes(view.primary))view.primary='natural';
   if(view.overlay&&!W.layers(model).includes(view.overlay))view.overlay='';
   view.focus=null;selection=null;
 }
 function refresh(){
   dirty=true;geometry=true;
   $('#status').textContent=model.g.dimension+(changed?'  *':'')+'   ·   seed '+model.g.seed;
   controls();properties();focused();updateBar();
 }
 const snapshot=()=>({doc,camera,view});
 function apply(next,regenerateModel=true,edited=false){
   if(regenerateModel&&grid){note('不可在已采集的方块列上重新生成地形',true);properties();return false;}
   let candidate;
   try{W.validate(next);if(regenerateModel)candidate=W.prepare(next);}
   catch(err){note(err.message,true);properties();return false;}
   hist.save(snapshot());
   const settings=next.view;delete next.view;
   doc=next;changed=true;
   if(edited)camera=structuredClone(doc.camera);
   if(regenerateModel){batch=null;job=null;regenerate(candidate);}
   else model.d=doc;
   if(settings)view=W.validateView(settings,model.g,!!grid);
   refresh();redraw();return true;
 }
 function restore(forward){
   const next=hist.go(snapshot(),forward);if(!next)return;
   doc=next.doc;camera=next.camera;view=next.view;batch=null;job=null;changed=true;regenerate();refresh();redraw();
 }
 function updateBar(){
   const {g}=model;
   const info=[['范围',format(g.size*g.step)+'²'],['间隔',g.step+' 格'],['采样列',format(g.size**2)],['群系',String(Object.keys(report.biome).length)],['实体顶面',model.min+' ~ '+model.max]];
   $('#bar').innerHTML=info.map(([k,v],i)=>`<div class="fact ${i===0?'optional':''}"><span>${k}</span><strong class="mono">${v}</strong></div>`).join('')+
     `<span class="spacer"></span><button id="exportReport" class="ghost wide">${icon('download')} 数据报告</button>`;
   $('#exportReport').onclick=()=>download('survey-'+g.seed+'.json',report);
 }
 const flatDraw=(canvas,v,raw=false)=>({map:maps.drawMap,slice:maps.drawSlice,noise:maps.drawNoise})[v.mode](canvas,model,v,raw);
 function repaint(){
   if(view.mode==='terrain'){
     if(geometry){player.update(model,view);geometry=false;}
     player.draw(model,camera,view,chartTime);
   }else mapHit=flatDraw(flat,view);
   dirty=false;
 }
 function frame(now){
   if(document.hidden){last=now;requestAnimationFrame(frame);return;}
   if(dirty||(view.mode==='terrain'&&playing&&now-last>=1000/26)){
     if(playing)chartTime+=Math.min(.1,(now-last)/1000);
     last=now;repaint();
   }
   requestAnimationFrame(frame);
 }
 function redraw(){
   if(view.mode==='terrain')player.renderer.fit(1.45);
   else maps.scale(flat);
   dirty=true;
 }
 function switchMode(mode){
   view.mode=mode;controls();redraw();properties();focused();
 }
 function legend(){
   const {g}=model,name=view.primary==='natural'?'height':view.primary;
   const out=$('#legend');
   let label='';
   if(view.mode==='map'){
     let ramp={height:['#132d49,#27647f,#539687,#9ab069,#e5c57c,#bc7957,#eee2c3,#fffaf1',model.min,model.max],
       ore:['#17242f,#145267,#1c9d91,#dfad4e,#fff8c1',0,model.peakOre],caves:['#111b31,#425694,#8d75b5,#de99a8,#ffeac3',0,model.peakCaves],
       hazard:['#162936,#42656d,#c1a551,#df654e,#aa2549','低','高']}[name];
     if(Object.hasOwn(g.noise,name))ramp=['#182344,#2e6392,#76afba,#e1cf90,#db7649','低','高'];
     label=`<b>${esc(W.layerNames[name]||name)}</b>${ramp?`${ramp[1]}<span class="ramp" style="background:linear-gradient(90deg,${ramp[0]})"></span>${ramp[2]}`:'点选查值'}`;
   }else if(view.mode==='slice')label=`<b>垂直剖面</b> ${sliceText()} · Y ${g.minY} ~ ${g.maxY-1}`;
   else if(view.mode==='noise')label='选择图层可查看大图'+(grid?' · Y '+g.noiseY:'');
   else label=`<i></i>${modeLabels()[view.primary]} · ${g.size} × ${g.size}${g.size>184?' · 视图取样 ×'+Math.ceil(g.size/184):''}${view.vertical!==1?' · 高度 ×'+view.vertical:''}`;
   if(view.overlay&&view.mode!=='noise')label+=' + '+esc(W.layerNames[view.overlay]||view.overlay);
   out.innerHTML=label;out.hidden=!!selection||view.mode==='slice';
 }
 function sliceText(){
   const g=model.g;
   return (view.axis==='x'?'Z ':'X ')+((view.axis==='x'?g.z0:g.x0)+view.slice*g.step);
 }
 function controls(){
   const {g}=model,mode=view.mode,under=$('#under');
   for(const b of $$('[data-mode]'))toggle(b,b.dataset.mode===mode);
   $('#image').hidden=mode!=='terrain';flat.hidden=mode==='terrain';flat.className=mode;
   $('#animateBox').hidden=mode!=='terrain';
   const slide=(k,label,x,from,to,step,v)=>`<label class="slide">${label}<input type="range" data-view="${k}" value="${x}" min="${from}" max="${to}" step="${step}" aria-label="${label}"><output>${v}</output></label>`;
   const main=(natural)=>`<select data-view="primary" aria-label="主图层">${options(modeLabels(natural),view.primary==='natural'&&!natural?'height':view.primary)}</select>`;
   const notes={terrain:'单击查方块 · 拖动旋转 · 右键平移 · 滚轮缩放',map:'单击检查方块列 · 拖动平移 · 滚轮缩放 · R 复位',slice:'拖动滑块移动剖面 · 点击剖面查看材料',noise:'点击任一图层进入地图 · 数值可在方块列中查看'};
   $('#hint').textContent=notes[mode];
   if(mode==='terrain')under.innerHTML=main(true)+slide('cut','纵切',view.cut,.01,1,.01,roundPct(view.cut))+slide('cap','顶高 Y',view.cap,g.minY,g.maxY-1,1,view.cap);
   if(mode==='map')under.innerHTML=main(false)+check('shade','明暗',view.shade)+check('contours','等高线',view.contours)+
       '<span class="spacer"></span><button class="icon" id="out" title="缩小">'+icon('minus')+'</button><button class="icon" id="in" title="放大">'+icon('plus')+'</button>';
   if(mode==='slice')under.innerHTML=`<select data-view="axis" aria-label="剖面方向">${options({x:'东西向 X',z:'南北向 Z'},view.axis)}</select>`+slide('slice','截面',view.slice,0,g.size-1,1,sliceText());
   if(mode==='noise')under.innerHTML=`<span class="hint">独立图层　${Object.keys(g.noise).length} 层　·　${grid?'原始噪声路由数据':'参考生成器中间值'}</span>`;
   if(mode==='map'){
     $('#in').onclick=()=>zoom(1.28);$('#out').onclick=()=>zoom(1/1.28);
   }
   legend();
 }
 const roundPct=v=>Math.round(v*100)+'%';
 function inspectHTML(mark){
   const ref=W.inspect(model,...W.pos(model.g,mark.index),mark.y);
   const list=(title,data)=>`<h3>${esc(title)}</h3><div class="table">${data.map(([a,b])=>
    `<div class="item row"><span class="mono sub">${esc(a)}</span><span class="mono">${esc(b)}</span></div>`).join('')}</div>`;
   return list('坐标与材料',[
     ['X, Z',ref.position.join(', ')],['实体最高点',ref.solidHeight],['群系',ref.biome],['群系采样 Y',ref.biomeY],
     ['表面方块',ref.surface??'空'],['地下空腔',ref.openBelow+' 格'],['矿物',ref.ore+' 格'],
     ...(ref.selected?[[ref.selected.y,ref.selected.block]]:[]),
     ...(ref.structures?[['结构',ref.structures.map(s=>s.id).join(', ')||'无']]:[])
   ])+list('方块列 · 从高到低',ref.column.reverse().map(x=>[x.from+'…'+x.to,x.block]))+
     list('生成图层',Object.entries(ref.layers).map(([k,v])=>[(W.layerNames[k]||k)+(ref.layerY?.[k]!=null?' · Y '+ref.layerY[k]:''),v.toFixed(4)]));
 }
 function focus(hit){
   selection=hit??null;
   view.focus=selection?.index??null;geometry=true;dirty=true;focused();legend();
 }
 function focused(){
   const out=$('#picked');out.hidden=!selection;
   $('#legend').hidden=!!selection||view.mode==='slice';
   if(!selection)return;
   const {g}=model,i=selection.index,[x,z]=W.pos(g,i),y=selection.y??model.surface[i];
   const block=g.blocks[W.blockAt(g,i,y)];
   out.innerHTML=`<span class="mono">${x}, ${y}, ${z}</span>
     <span class="hint">${esc(biome(g.biomes[g.biome[i]]))} · ${block?esc(W.short(block)):'空'}</span>
     <button id="inspectColumn">查看列</button><button id="closePick" class="icon ghost" title="取消选中">${icon('cross')}</button>`;
   $('#closePick').onclick=()=>focus(null);
   $('#inspectColumn').onclick=()=>{$('#details').innerHTML=inspectHTML(selection);$('#inspect').showModal();};
 }
 function summary(){
   const {g}=model;
   return `<div class="section stack"><h2>群系比例</h2>
    <div class="table">${Object.entries(report.biome).map(([name,v])=>{
      const k=hex(W.biomeRGB(name));
      return `<div class="item" title="${esc(name)}"><i class="point" style="background:${k}"></i><span class="ellipsis">${esc(biome(name))}</span>
        <span class="bar"><span style="background:${k};width:${pct(v)}"></span></span>
        <span class="mono">${pct(v)}</span></div>`;
    }).join('')}</div><p class="hint">${grid?'按 Y '+g.noiseY+' 的群系采样统计。':'按最高地形所属群系统计。'} 共 ${format(g.size**2)} 列。</p></div>`;
 }
 function terrainPanel(){
   const g=model.g;
   if(grid)return `<div class="section stack"><h2>${g.source==='vanilla-1.21.1-base'?'原版 1.21.1 · 基础地形':'导入的方块列'}</h2>
     <div class="box stack"><span class="mono accent">${esc(g.dimension)}</span>
     <div class="table">${[['种子',g.seed],['首列',g.x0+' , '+g.z0],['末列',W.pos(g,g.size*g.size-1).join(' , ')],['采样间隔',g.step+' 格'],['群系与噪声 Y',g.noiseY]].map(([k,v])=>`<div class="item"><span class="sub">${k}</span><span class="mono">${v}</span></div>`).join('')}</div></div>
     <p class="hint">${g.source==='vanilla-1.21.1-base'?'读取原版生成器的基础方块列。未执行后续地表、雕刻、装饰和结构生成。矿物仅含该阶段已出现的块。':'只展示文件记录的数据。'}</p>
     <p class="hint">采样数据只读，可切换图层和环境。换种子需重新采样。</p>
     <button id="gridExport">${icon('download')} 保存原始列样本</button></div>`+summary();
   const t=doc.terrain;
   return `<div class="section stack">
      <div class="row spread"><h2>采样范围</h2><span class="micro">参考地形 · 格</span></div>
      <label class="field">世界种子<span class="row"><input type="text" data-prop="seed" aria-label="世界种子" class="mono fill" value="${doc.seed}">
        <button id="dice" class="icon" title="随机种子">${icon('dice')}</button></span></label>
      <div class="formpair">${input('bounds.center.0','中心 X',doc.bounds.center[0])}${input('bounds.center.1','中心 Z',doc.bounds.center[1])}</div>
      <div class="formpair">${input('bounds.size','每边列数',g.size)}${input('bounds.step','采样间隔',g.step)}</div>
    </div>
    <div class="section stack"><div class="row spread"><h2>地形生成</h2><button id="defaults" class="icon ghost tiny" title="恢复本样地初始地形">${icon('rewind')}</button></div>
      ${[['scale','噪声尺度',8,640,1],['base','基准高度',0,148,1],['sea','海平面',-15,168,1],
         ['relief','山脊起伏',0,160,1],['erosion','侵蚀',0,1,.01],['river','河道切割',0,50,1],['caves','洞穴',0,1,.01],['islands','浮岛',0,1,.01],['trees','林木密度',0,1,.01]]
         .map(([k,name,lo,hi,step])=>slider('terrain.'+k,name,t[k],lo,Math.max(hi,t[k]),step)).join('')}
    </div>
    ${volumePanel(doc.volume)}
    <div class="section stack"><h2>结构与出生点</h2>
      ${field('siting','选址方式',{dry:'首个干燥候选点',fit:'优先支撑与可达性'},doc.siting,true)}
      <div class="formpair">${input('spawn.0','出生 X',doc.spawn[0])}${input('spawn.1','出生 Z',doc.spawn[1])}</div>
      <div class="hint">结构为参考模型的占地范围，细节由占位几何示意。调整源文件可更改各类结构的尺寸与生成数。</div>
    </div>`;
 }
 function volumePanel(volume){
   if(!volume)return `<div class="section stack"><h2>自定义密度函数</h2>
     <button id="addVolume">${icon('plus')} 添加云礁示例</button></div>`;
   const labels={altitude:'中心高度',threshold:'密度阈值',slope:'纵向衰减'};
   return `<div class="section stack"><div class="row spread"><h2>自定义密度函数</h2><button id="removeVolume" class="ghost tiny">移除</button></div>
     <div class="formpair">${input('volume.minY','起始 Y',volume.minY)}${input('volume.maxY','终止 Y',volume.maxY)}</div>
     <div class="formpair">${input('volume.sampleY','查看截面 Y',volume.sampleY)}
       ${field('volume.mode','正值处理',{add:'填充空隙',carve:'挖空实体',replace:'替换整层'},volume.mode,true)}</div>
     <div class="formpair">${Object.entries(volume.knobs).map(([k,v])=>input('volume.knobs.'+k,labels[k]??k,v)).join('')}</div>
     <p class="hint">按顺序计算，最后一层决定方块。点击层名查看采样，使用 { } 编辑表达式。</p>
     ${volume.layers.map((l,i)=>`<button class="row" data-formula="${l.id}" title="${esc(JSON.stringify(l.expr))}"><span class="mono">${i+1}　${l.id}</span><span class="spacer"></span>${i+1===volume.layers.length?'输出':'中间值'}</button>`).join('')}</div>`;
 }
 function layerPanel(){
   return `<div class="section stack"><h2>地图合成</h2>
     ${field('primary','主图层',modeLabels(view.mode!=='map'),view.primary==='natural'&&view.mode==='map'?'height':view.primary)}
     ${field('overlay','叠加图层',{'':'无',...modeLabels(false)},view.overlay)}
     ${slider('view.amount','混合比例',view.amount,0,1,.01)}
     ${!grid?check('structures','结构与出生点',view.structures)+check('pins','显示标记',view.pins)+check('trees','三维林木',view.trees):''}
     ${slider('view.vertical','高度倍率',view.vertical,.1,4,.05)}
     ${!grid?check('reach','地图上高亮可步行区域',view.reach):''}
     <p class="hint">高度图取最高非流体方块。空腔图统计最高实体以下的空气，含浮岛下方。矿物图按列计数。${grid?'':'生成潜力为地貌推算，不含实机生物数量。'}</p></div>`
     +summary()+`<div class="section stack"><h2>样本中的矿物</h2>
     <div class="table">${Object.entries(report.oreBlocks).map(([k,v])=>`<div class="item"><span class="mono ellipsis">${esc(W.short(k))}</span><span class="mono">${format(v)}</span></div>`).join('')||'<p class="hint">本次采样没有匹配的材料。</p>'}</div></div>`;
 }
 const ambience={morning:'晴晨',dusk:'暮光',night:'星夜',mist:'雾雨'};
 function envPatch(name,e){
   const base={...e,celestial:true,weather:'clear',brightness:1.16};
   const w=model.g.size*model.g.step;
   return {...base,...({
     morning:{time:8.8,sky:'#4287bf',fog:'#dbe8f9',near:.87*w,far:1.86*w,clouds:.47,brightness:1.3},
     dusk:{time:17.3,sky:'#644989',fog:'#f7af85',near:.68*w,far:1.69*w,brightness:1.46},
     night:{time:22,sky:'#0e1438',fog:'#59558a',stars:1,clouds:.02,near:.62*w,far:1.85*w,particles:'stars',brightness:1.32},
     mist:{time:11,sky:'#617180',fog:'#b0c9ce',near:.45*w,far:1.47*w,weather:'rain',clouds:.96,particles:'off'}
   })[name]};
 }
 function environment(){
   const e=doc.environment,swatches={sky:'天空',fog:'雾色',water:'水体'};
   return `<div class="section stack">
     <div class="row spread"><h2>环境预览</h2><span class="micro">仅作用于当前画布</span></div>
     <div class="segmented fill">${Object.entries(ambience).map(([k,v])=>`<button data-env="${k}">${v}</button>`).join('')}</div>
     <div class="formtriple">${Object.entries(swatches).map(([k,t])=>input('environment.'+k,t,e[k],'color')).join('')}</div>
     ${[['time','时间 / 时',0,24,.1],['brightness','环境亮度',.05,3,.01],['near','雾开始',0,Math.max(650,e.far),1],
       ['far','雾结束',1,Math.max(900,e.far*1.1),1],['clouds','云量',0,1,.01],['cloudHeight','云层高度',1,100,1],['stars','星光',0,1,.01]]
       .map(([k,name,a,b,s])=>slider('environment.'+k,name,e[k],a,Math.max(b,e[k]),s)).join('')}
     <label class="check"><input type="checkbox" data-prop="environment.celestial" ${e.celestial?'checked':''}>太阳与月亮</label>
     <div class="formpair">${field('environment.weather','天气',{clear:'晴',rain:'雨',snow:'雪'},e.weather,true)}
       ${field('environment.particles','环境粒子',{off:'关闭',pollen:'浮尘',stars:'冷星'},e.particles,true)}</div>
     <label class="filelabel">全景天空<input id="skybox" type="file" accept="image/png,image/jpeg,image/webp"></label>
     ${skybox?'<button id="clearSky">移除临时全景</button>':''}
     <span class="hint">天空图仅在当前会话使用。天气和粒子为本地模拟。</span>
    </div><div class="section stack"><h2>同机位对照</h2>
    <div class="formpair"><button id="record">${ref?'重存 A':'记录 A'}</button>
    <button id="ab" ${ref?'':'disabled'}>对照 A / B</button></div>
    <button id="looks">${icon('grid')} 导出四种环境</button>
    </div>`;
 }
 function checks(){
   if(grid)return `<div class="section stack"><h2>只读采样</h2><div class="hint">已检查方块列覆盖范围、索引、图层长度与数值范围。此样本没有结构清单、出生点、完整地表或游戏耗时，相关检查留空。</div>
     <button id="gridExport">导出采样</button></div>`+summary();
   const d=doc.checks,r=report;
   return `<div class="section stack">
     <div class="row spread"><h2>当前种子</h2><span class="mono accent">${esc(r.seed)}</span></div>
     <div class="table">
       <div class="item">出生点<span class="${r.spawn.safe?'accent':'warn'}">${r.spawn.safe?'干燥且有净空':'需复查'}</span></div>
       <div class="item">生成结构<span class="value">${r.structures.length}</span></div>
       <div class="item">两两平均距离<span class="value">${r.meanDistance!=null?r.meanDistance.toFixed(1)+' 格':'—'}</span></div>
     </div>
     <h3>${r.failures.length>0?'需复查 · '+r.failures.length:'已执行检查通过'}</h3>
     <div class="table">${r.failures.slice(0,24).map((f,i)=>`<button class="failure" data-fail="${i}" ${f.at?'':'disabled'}><span class="warn">${failureNames[f.code]}</span>
        <span class="mono">${esc(f.id||f.type||'spawn')}</span><span class="spacer"></span><span class="micro">${f.at?f.at[0]+' , '+f.at.at(-1):f.observed+' / '+f.expected}</span></button>`).join('')}</div>
     <p class="hint">以最高可站点检查四向步行，不考虑建造、飞行或游泳。${model.g.step>1?'采样间隔超过一格，只能筛查风险。':''}${r.skipped.includes('traversal')?'未执行通路检查。':''}完整结果见报告。</p>
     <details><summary>检查条件</summary><div class="stack">
       <div class="formpair">${input('checks.maxStep','步高',d.maxStep)}${input('checks.headroom','头部空间',d.headroom)}</div>
       ${slider('checks.minSupport','最低支撑',d.minSupport,0,1,.01)}${slider('checks.maxBurial','最高掩埋',d.maxBurial,0,1,.01)}
       <label class="check"><input type="checkbox" data-prop="checks.connect" ${d.connect?'checked':''}>检查步行连通</label></div></details>
    </div><div class="section stack"><h2>连续种子验证</h2>
     <div class="row"><input class="mono fill" type="number" id="count" aria-label="种子数量" value="${surveyCount}" min="1" max="500" ${job?'disabled':''}>
       <button id="survey" class="primary">${job?'停止':'开始验证'}</button></div>
     <div id="batch"></div>
     <span class="hint">每个种子单独生成相同范围。用时仅包括参考地形采样与选址，不能代表游戏生成区块的耗时。</span></div>`;
 }
 function properties(){
   const prev=panel.dataset.view,y=prev===tab?panel.scrollTop:0;
   panel.dataset.view=tab;
   for(const b of $$('[data-tab]'))toggle(b,tab===b.dataset.tab);
   panel.innerHTML=({terrain:terrainPanel,layers:layerPanel,env:environment,checks})[tab]();
   if($('#gridExport'))$('#gridExport').onclick=()=>download('seed-'+model.g.seed+'.grid.json',model.g);
   if(tab==='terrain'&&!grid){
     if($('#addVolume'))$('#addVolume').onclick=()=>apply({...doc,volume:structuredClone(presets.arches.volume)});
     if($('#removeVolume'))$('#removeVolume').onclick=()=>{const next=structuredClone(doc);delete next.volume;apply(next);};
     for(const el of $$('[data-prop^="volume.knobs."]'))el.step='any';
     for(const b of $$('[data-formula]'))b.onclick=()=>{view.primary=b.dataset.formula;view.overlay='';switchMode('map');};
     $('#dice').onclick=()=>{const next=structuredClone(doc);next.seed=String(Math.floor(Math.random()*2147483647));apply(next);};
     $('#defaults').onclick=()=>{const next=structuredClone(doc);next.terrain=structuredClone((presets[key]||presets.ridge).terrain);apply(next);};
   }
   if(tab==='env'){
     for(const b of $$('[data-env]'))b.onclick=()=>{
       const next=structuredClone(doc);next.environment=envPatch(b.dataset.env,next.environment);apply(next,false);
     };
     $('#record').onclick=()=>{ref=structuredClone(doc.environment);properties();note('已记录当前环境');};
     $('#ab').onclick=()=>download('environment-AB.png',capture({mode:'terrain',environments:[ref,doc.environment],names:['A','B'],columns:2,width:860,height:560}).png);
     $('#looks').onclick=()=>download('environments.png',capture({mode:'terrain',environments:Object.keys(ambience).map(k=>envPatch(k,doc.environment)),
       names:Object.values(ambience),columns:2,width:768,height:455}).png);
     $('#skybox').onchange=async ev=>{
       const f=ev.target.files[0];if(!f)return;
       let im;
       try{
         if(f.size>16*1024*1024||!['image/webp','image/png','image/jpeg'].includes(f.type))throw Error('需要小于 16 MB 的 PNG、WEBP 或 JPEG 全景图');
         im=await createImageBitmap(f);
         if(im.width>8192||im.height>4096)throw Error('全景图尺寸最大为 8192×4096');
         player.renderer.setBox(im);skybox=true;properties();dirty=true;
       }catch(err){note(err.message,true);}finally{im?.close();}
     };
     if($('#clearSky'))$('#clearSky').onclick=()=>{player.renderer.setBox(null);skybox=false;properties();dirty=true;};
   }
   if(tab==='checks'&&!grid){
     for(const b of $$('[data-fail]'))b.onclick=()=>{
       const f=report.failures[+b.dataset.fail],i=W.cell(model.g,f.at[0],f.at.at(-1));
       if(i<0)return note('目标位于当前采样范围外',true);
       if(view.mode!=='map'){switchMode('map');}
       view.zoom=1;view.pan=[0,0];focus({index:i});
     };
     $('#survey').onclick=survey;
     $('#count').onchange=e=>{const c=e.target.valueAsNumber;surveyCount=Number.isInteger(c)?clamp(c,1,500):50;e.target.value=surveyCount;};
     batchUI();
   }
   panel.scrollTop=y;
 }
 function batchUI(){
   const out=$('#batch');if(!out)return;
   if(job){out.innerHTML=`<div class="stack"><progress class="fill" value="${jobProgress}" max="${surveyCount}"></progress>
     <span class="hint">已检查 ${jobProgress} / ${surveyCount}</span></div>`;return;}
   if(!batch){out.innerHTML='';return;}
   const b=batch.summary;
   out.innerHTML=`<div class="stack"><div class="box stack"><span>通过 ${b.passed} / ${b.count} · 出生点安全 ${b.spawnSafe}</span>
     <span class="mono micro">P50 ${b.sampleMs.median} ms　P95 ${b.sampleMs.p95} ms</span></div>
     <button id="saveBatch">导出完整报告</button>
     <div class="table">${batch.rows.filter(r=>r.failures.length).slice(0,12).map(r=>
       `<button class="failure" data-seed="${r.seed}">${icon('target')}<span class="mono">${r.seed}</span><span class="spacer"></span><span class="warn">${r.failures.length} 处</span></button>`).join('')}</div></div>`;
   $('#saveBatch').onclick=()=>download('seeds-'+batch.rows[0].seed+'.json',batch);
   for(const b of $$('[data-seed]'))b.onclick=()=>{
     const keep=batch,next=structuredClone(doc);next.seed=b.dataset.seed;
     apply(next);batch=keep;batchUI();panel.scrollTop=0;
   };
 }
 async function survey(){
   if(job){job=null;batch=null;properties();return;}
   const token={},target=structuredClone(doc),seeds=W.seedList(target,surveyCount);
   const rows=[];job=token;jobProgress=0;batch=null;properties();
   try{
     for(const seed of seeds){
       await new Promise(resolve=>setTimeout(resolve,0));
       if(job!==token)return;
       rows.push(W.runOne(target,seed));jobProgress=rows.length;batchUI();
     }
     batch={project:target,summary:W.summarize(rows),rows};note('已完成 '+rows.length+' 个种子的验证');
   }catch(e){note(e.message,true);}
   finally{if(job===token){job=null;properties();}}
 }
 function updateView(el){
   const prop=el.dataset.view;
   const value=el.type==='checkbox'?el.checked:el.type==='range'?el.valueAsNumber:el.value;
   view[prop]=value;dirty=true;geometry=true;
   if(prop==='slice'||prop==='axis')focus(null);
   if(el.type==='range')el.nextElementSibling.textContent=prop==='slice'?sliceText():prop==='cut'?roundPct(value):value;
   if(el.type!=='range'){controls();properties();}
   legend();
 }
 function changeDoc(el,temp){
   const prop=el.dataset.prop,v=el.type==='checkbox'?el.checked:el.type==='number'||el.type==='range'?el.valueAsNumber:el.value;
   if(el.type==='range')el.nextElementSibling.value=v;
   if(prop.startsWith('view.')){view[prop.slice(5)]=Number.isFinite(v)?clamp(v,Number(el.min),Number(el.max)):Number(el.min);geometry=true;dirty=true;legend();return;}
   const env=prop.startsWith('environment.'),next=structuredClone(doc);
   const names=prop.split('.'),key=names.pop(),target=names.reduce((o,k)=>o[k],next);
   target[key]=v;
   if(temp){
     historyBegin??=structuredClone(doc);
     clearTimeout(timer);
     const preview=()=>{
       try{W.validate(next);}catch{return;}
       if(env){model.d=next;geometry=geometry||key==='water';dirty=true;}
       else{
         try{model=W.prepare(next);}catch(err){note(err.message,true);return;}
         report=W.analyze(model);geometry=true;dirty=true;legend();updateBar();
       }
     };
     if(env)preview();else timer=setTimeout(preview,85);
   }else{
     clearTimeout(timer);
     if(historyBegin){doc=historyBegin;historyBegin=null;}
     const oldSpan=doc.bounds.size*doc.bounds.step,newSpan=next.bounds.size*next.bounds.step;
     if(!env&&prop.startsWith('bounds.')&&oldSpan!==newSpan){
       const ratio=newSpan/oldSpan;
       next.camera.distance=clamp(next.camera.distance*ratio,30,8e6);
       next.environment.near=clamp(next.environment.near*ratio,0,3e6);
       next.environment.far=clamp(next.environment.far*ratio,Math.max(90,next.environment.near+.01),5e6);
     }
     if(!apply(next,!env)){regenerate();refresh();}
     else if(!env&&oldSpan!==newSpan)camera=structuredClone(doc.camera);
   }
 }
 for(const el of [panel,$('#under')]){
   el.addEventListener('input',e=>{
     if(!['range','color'].includes(e.target.type))return;
     if(e.target.dataset.view)updateView(e.target);else if(e.target.dataset.prop)changeDoc(e.target,true);
   });
   el.addEventListener('change',e=>{
     if(e.target.dataset.view)updateView(e.target);else if(e.target.dataset.prop)changeDoc(e.target,false);
   });
 }
 function capture(request={}){
   const v=validateView({...view,...(request.view||{}),mode:request.mode||view.mode},model.g);
   const cams=request.camera||camera;
   StudioCore.check.camera(cams);
   const w=request.width??1050,h=request.height??(v.mode==='map'?1050:670);
   const entries=request.environments??[doc.environment],cols=Math.min(entries.length,request.columns??2);
   const labelsOn=entries.length>1||request.caption;
   const out=document.createElement('canvas');
   out.width=w*cols;out.height=(h+(labelsOn?35:0))*Math.ceil(entries.length/cols);
   const c=out.getContext('2d');c.fillStyle='#14181f';c.fillRect(0,0,out.width,out.height);
   const details=[];
   const renderer=player.renderer;
   try{
     entries.forEach((env,i)=>{
       const x=i%cols*w,y=Math.floor(i/cols)*(h+(labelsOn?35:0));
       const local={...doc,environment:{...doc.environment,...env}};W.validate(local);
       model.d=local;
       let result={mode:v.mode,view:v,environment:local.environment};
       if(v.mode==='terrain'){
         renderer.resize(w,h);player.update(model,v);
         result={...result,...player.draw(model,cams,v,request.time??0)};
         c.drawImage(renderer.canvas,x,y);
       }else{
         const off=document.createElement('canvas');off.width=w;off.height=h;
         flatDraw(off,v,request.raw===true);c.drawImage(off,x,y);
       }
       if(labelsOn){
         c.fillStyle='#c6def1';c.font='15px Segoe UI, Microsoft YaHei';
         c.fillText((request.names?.[i]||labels[v.mode])+'     ·     '+model.g.seed+'     ·     '+model.g.dimension,x+12,y+h+23,w-24);
       }
       details.push(result);
     });
     return {png:out.toDataURL('image/png'),details,camera:cams};
   }finally{
     model.d=doc;geometry=true;dirty=true;redraw();
   }
 }
 function normPos(e){
   const b=e.currentTarget.getBoundingClientRect();
   return [(e.clientX-b.left)/b.width,(e.clientY-b.top)/b.height];
 }
 function zoom(k){view.zoom=clamp(view.zoom*k,.4,20);dirty=true;}
 let drag;
 flat.onwheel=e=>{if(view.mode==='map'){e.preventDefault();zoom(Math.exp(-clamp(e.deltaY,-250,250)*.0015));}};
 flat.onpointerdown=e=>{
   flat.setPointerCapture(e.pointerId);drag={x:e.clientX,y:e.clientY,pan:[...view.pan]};
 };
 flat.onpointermove=e=>{
   if(!drag||view.mode!=='map')return;
   view.pan=[drag.pan[0]+e.clientX-drag.x,drag.pan[1]+e.clientY-drag.y];dirty=true;
 };
 flat.onpointerup=e=>{
   if(drag&&Math.hypot(e.clientX-drag.x,e.clientY-drag.y)<4){
     const hit=mapHit?.(...normPos(e));
     if(view.mode==='noise'){
       if(hit){view.primary=hit.key;view.overlay='';switchMode('map');}
     }else focus(hit);
   }
   drag=null;
 };
 flat.onlostpointercapture=()=>drag=null;
 StudioView.orbit($('#image'),()=>camera,()=>dirty=true,[2,8e6],e=>focus(player.pick(model,camera,...normPos(e))));
 $('#home').onclick=()=>{
   camera=structuredClone(doc.camera);view.zoom=1;view.pan=[0,0];focus(null);dirty=true;
 };
 $('#animate').onclick=()=>{playing=!playing;$('#animate').innerHTML=icon(playing?'pause':'play');dirty=true;};
 $('#animate').innerHTML=icon(playing?'pause':'play');
 $('#png').onclick=()=>{
   const result=capture({time:chartTime});
   download(codeText(doc.id)+'-'+view.mode+'.png',result.png);
 };
 $('#undo').onclick=()=>restore(false);$('#redo').onclick=()=>restore(true);
 $('#json').onclick=()=>{
   $('#doc').value=JSON.stringify(grid?scene():resource(),null,2);$('#doc').readOnly=!!grid;
   $('#apply').hidden=!!grid;$('#parseError').textContent=grid?'此工程绑定已有样本。可在环境面板修改外观。':'';
   $('#editor').showModal();
 };
 $('#apply').onclick=()=>{
   try{
     const data=JSON.parse($('#doc').value);W.validate(data);
     if(apply(data,true,true))$('#editor').close();
   }catch(err){$('#parseError').textContent=err.message;}
 };
 const replace=()=>!changed||confirm('尚未导出编辑内容。放弃修改并切换数据？');
 $('#open').onclick=()=>$('#file').click();
 $('#file').onchange=async e=>{
   try{const data=await UI.read(e.target.files[0],48);if(replace())load(data,'file');}
   catch(err){note(err.message,true);}
   finally{e.target.value='';}
 };
 $('#export').onclick=()=>{download(codeText(doc.id)+(grid?'.review.json':'.world.json'),resource());changed=false;refresh();note('已导出工程与当前机位');};
 $('#preset').onchange=async e=>{
   const id=e.target.value;
   if(!replace()){e.target.value=key;return;}
   const gen=++loading;
   try{
     const data=id==='project'?source:presets[id];
     if(gen===loading)load(data,id);
   }catch(err){note(err.message,true);$('#preset').value=key;}
 };
 for(const b of $$('[data-mode]'))b.onclick=()=>switchMode(b.dataset.mode);
 for(const b of $$('[data-tab]'))b.onclick=()=>{
   tab=b.dataset.tab;
   if(tab==='env'&&view.mode!=='terrain')switchMode('terrain');
   else if(tab==='layers'&&view.mode==='noise')switchMode('map');
   else properties();
 };
 UI.keys(e=>{
   if(['Digit1','Digit2','Digit3','Digit4'].includes(e.code))switchMode(Object.keys(labels)[+e.key-1]);
   if(e.code==='KeyR')$('#home').click();
   if(e.code==='Escape')focus(null);
 });
 load(source||presets.ridge,source?'project':'ridge');
 new ResizeObserver(redraw).observe($('#area'));
 redraw();repaint();requestAnimationFrame(frame);
 function probe(o){
   const v=validateView({...view,...o.view,mode:o.mode||view.mode},model.g);
   const u=(o.pixel[0]+.5)/o.width,z=(o.pixel[1]+.5)/o.height;
   let hit;
   if(v.mode==='terrain'){
     const r=player.renderer;
     r.resize(o.width,o.height);player.update(model,v);hit=player.pick(model,o.camera||camera,u,z);
     geometry=true;dirty=true;redraw();
   }else{
     const off=document.createElement('canvas');off.width=o.width;off.height=o.height;
     hit=flatDraw(off,v,o.raw===true)(u,z);
   }
   if(v.mode==='noise')return {layer:hit?.key??null};
   return {method:v.mode==='terrain'?'terrain-only-ray':'grid',sample:hit?W.inspect(model,...W.pos(model.g,hit.index),hit.y):null};
 }
 window.StudioCapture={capture,resource,probe,report:()=>report,source:()=>model.g};
 // APP
})();
