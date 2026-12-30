/* PropStudio workbench. Keep all edits on the document, never on baked or rotated geometry. */
(() => {
  const S=PropScene, B=PropBehavior, {boot,clone}=S, {clamp}=StudioCore;
  const $=selector=>document.querySelector(selector), $$=selector=>[...document.querySelectorAll(selector)];
  const escape=value=>String(value??"").replace(/[&<>"']/g,k=>({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"})[k]);
  const icons={
    plus:"M12 5v14M5 12h14",cross:"M6 6l12 12M18 6 6 18",check:"M20 12a8 8 0 1 1-5-7.4M9 11l3 3L21 5",
    undo:"M8 5 3 10l5 5M3 10h11a6 6 0 0 1 6 6v2",redo:"m16 5 5 5-5 5M21 10H10a6 6 0 0 0-6 6v2",
    menu:"M5 6h14M5 12h14M5 18h14",folder:"M3 6a2 2 0 0 1 2-2h5l3 3h6a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM3 10h18",
    save:"M5 3h12l4 4v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2M8 3v6h8V3M7 21v-8h10v8",
    search:"M16 16l5 5M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0",
    model:"m12 2 9 5v10l-9 5-9-5V7zM3 7l9 5 9-5M12 12v10",
    collision:"M3 7V3h4m10 0h4v4m0 10v4h-4M7 21H3v-4m4-9 5-3 5 3v7l-5 3-5-3zM7 8l5 3 5-3m-5 3v7",
    outline:"M3 8V3h5m8 0h5v5m0 8v5h-5m-8 0H3v-5M8 8h8v8H8z",
    regions:"M9 12V5a2 2 0 0 1 4 0v6l1-1a2 2 0 0 1 3 1l.5.5c2-1 3.5 0 3.5 2v3L18 22H9l-6-8c-1-2 1-3 2.5-2L9 15v-3",
    sockets:"M12 2v5m0 10v5M2 12h5m10 0h5M19 12a7 7 0 1 1-14 0 7 7 0 0 1 14 0M11 12h2",
    animation:"M4 5v14h16V5zm5 3 6 4-6 4zM1 2h22M1 22h22",
    focus:"M8 3H4v5m12-5h4v5m0 8v5h-4M8 21H4v-5M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0",
    grid:"M4 4h16v16H4zM9.33 4v16m5.33-16v16M4 9.33h16M4 14.66h16",
    layers:"m12 2 10 5-10 5L2 7zM2 12l10 5 10-5M2 17l10 5 10-5",
    camera:"M3 8h4l2-3h6l2 3h4v12H3zM15.5 13a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0",
    help:"M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M9 9a3 3 0 1 1 5 2c-2 1-2 2-2 3m0 3h.01",
    down:"m6 9 6 6 6-6",right:"m9 6 6 6-6 6",play:"M6 4v16l13-8z",pause:"M7 4v16m10-16v16",
    copy:"M9 8h11v13H9zM16 5V3H4v13h2",trash:"M4 6h16M9 6V3h6v3m3 0-1 15H7L6 6m4 4v7m4-7v7",
    mirror:"M12 3v18M9 5 3 17h6zm6 0 6 12h-6z",download:"M12 3v13m-5-5 5 5 5-5M4 16v5h16v-5",
    dot:"M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0",first:"M5 4v16M18 5l-9 7 9 7z",
    last:"M19 4v16M6 5l9 7-9 7z",bone:"M5 4h4v4H5zm10 12h4v4h-4zM8 8l8 8",
  };
  const icon=id=>`<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="${icons[id]||icons.dot}"/></svg>`;
  for(const el of $$("[data-icon]")) {
    el.innerHTML=icon(el.dataset.icon);
    if(el.title) el.setAttribute("aria-label",el.title);
  }
  const groups={model:"模型",collision:"碰撞",outline:"选框",regions:"交互区",sockets:"挂点",animation:"动画"};
  const labels={facing:"朝向",axis:"轴向",open:"开合",powered:"供电",lit:"点亮",bites:"已食用",waterlogged:"水浸",half:"半部",hinge:"门轴",shape:"形状",type:"类型",face:"安放面",in_wall:"入墙",north:"北",east:"东",south:"南",west:"西",up:"上",down:"下",true:"是",false:"否",bottom:"下",top:"上",low:"矮",tall:"高",none:"无",wall:"墙面",ceiling:"天花板",floor:"地面",lower:"下半",upper:"上半",left:"左",right:"右",double:"双层",straight:"直",solid:"不透明",cutout:"镂空",cutout_mipped:"镂空 · MIP",translucent:"半透明",linear:"线性",smoothstep:"缓入缓出"};
  const presets={block:"整块",custom:"自定义",plant:"植物",...boot.names};
  let doc=boot.source, checked=boot.compiled, checkSource=JSON.stringify(doc), saved=checkSource;
  let expected=checked.report.sourceRevision, live=boot.live;
  let rows,row,key=boot.selected||Object.keys(doc.blocks||{})[0],state={},scene;
  let mode="model",index=0,tab="detail",scope="base",side="south",cam="orbit",snap=.5;
  let layers={model:true,collision:false,outline:false,regions:false,sockets:false}, grid=true, capture=false;
  let clipName="",tick=0,playing=false,direction=1,stamp=0,track="";
  let prior=null, undo=[],redo=[],collapsed=new Set(),toastTimer,viewport,thumbFrame,editingSource=false;
  let modalAction, pngTarget,dragState, sourceBuffer=null;
  const num=value=>+Number(value).toFixed(4);
  const selected=()=>scene.objects.find(o=>o.group===mode&&o.index===index);
  const list=()=>scene.objects.filter(o=>o.group===mode);
  const dirty=()=>saved!==JSON.stringify(doc);
  const note=(msg,kind="")=>`<div class="note ${kind}">${escape(msg)}</div>`;
  const option=(items,current)=>Object.entries(Array.isArray(items)?Object.fromEntries(items.map(x=>[x,labels[x]||x])):items)
    .map(([v,t])=>`<option value="${escape(v)}" ${String(v)===String(current)?"selected":""}>${escape(t)}</option>`).join("");
  function notify(text,error=false) {
    const el=$("#notice");el.hidden=false;el.textContent=text;el.className=error?"error":"";
    clearTimeout(toastTimer);toastTimer=setTimeout(()=>el.hidden=true,error?6800:2500);
  }
  const act=(id,label="",art="",klass="",tip="")=>`<button type="button" class="${klass}" data-act="${escape(id)}" title="${escape(tip||label)}">${art?icon(art):""}${escape(label)}</button>`;
  const panel=(title,content,extra="")=>`<section class="panel">${title?`<div class="row"><h2>${escape(title)}</h2>${extra}</div>`:""}${content}</section>`;
  function validateName(name) {
    if(!/^[a-z][a-z0-9_]{0,95}$/.test(name)||/^(con|prn|nul|aux|com\d|lpt\d)$/.test(name)) throw Error("ID 请使用小写字母开头，后接小写字母、数字或下划线");
    return name;
  }
  function snapshot() {return {doc:JSON.stringify(doc),key,state:{...state},mode,index,scope,clipName,tick,track}}
  function remember(before) {
    if(before.doc===JSON.stringify(doc)) return;
    undo.push(before);redo=[];
    while(undo.length>80||undo.length>1&&undo.reduce((n,r)=>n+r.doc.length,0)>24*1024*1024)undo.shift();
  }
  function restore(s) {
    doc=JSON.parse(s.doc);key=s.key;state={...s.state};mode=s.mode;index=s.index;scope=s.scope;
    clipName=s.clipName;tick=s.tick;track=s.track;if(mode!=="animation")layers[mode]=true;
    stop();refresh();
  }
  function history(back) {
    const from=back?undo:redo;
    if(!from.length) return;
    (back?redo:undo).push(snapshot());restore(from.pop());
  }
  function edit(fn,reset=false) {
    const before=snapshot();
    try {
      fn();sync();remember(before);refresh(reset);
    } catch(e) {restore(before);throw e}
  }

  function sync() {
    if(!doc||doc.format!=="propstudio/1") throw Error("请选择 propstudio/1 工程");
    rows=S.entries(doc);
    row=rows.find(r=>r.key===key)||rows[0];key=row.key;
    state=S.normalize(row,state);
    const clips=row.d.clips||{};
    if(!Object.hasOwn(clips,clipName)) {clipName=Object.keys(clips)[0]||"";tick=0}
    const clip=clips[clipName];
    tick=clamp(tick,0,clip?.length||0);
    if(!clip?.tracks?.[track]) track=Object.keys(clip?.tracks||{})[0]||"";
    scene=S.scene(row,state,clipName,tick);
    state=scene.state;
    if(!selected()) index=list()[0]?.index??0;
  }
  function selectBlock(next) {
    stop();state={};scope="base";key=next;index=0;clipName="";tick=0;track="";
    if(mode==="animation"||!["model","collision","outline"].includes(mode)) mode="model";
    if(tab==="source") tab="detail";
    refresh(true);
  }
  function setMode(next) {
    if(mode!==next) {index=0;scope="base"}
    mode=next;tab="detail";
    layers={model:true,collision:false,outline:false,regions:false,sockets:false};
    if(mode!=="animation")layers[mode]=true;
    if(mode!=="animation") stop();
    refresh();
  }
  function sourceForEdit() {
    if(!row.family) return row.src;
    const family=doc.families[row.family];
    if(Array.isArray(family.forms)) family.forms=Object.fromEntries(family.forms.map(x=>[x,{}]));
    return family.forms[row.part];
  }
  function target(property) {
    const src=sourceForEdit();
    if(!row.custom || !["collision","outline","model","light","textures"].includes(property)) return src;
    if(scope==="owner" && Object.hasOwn(scene.owners,property)) return src.variants[scene.owners[property]];
    if(scope!=="state"||!row.count||row.count===1) return src;
    src.variants??=[];
    let item=src.variants.find(v=>S.selector(v.when)===S.selector(state));
    if(!item) {item={when:{...state}};src.variants.push(item)}
    return item;
  }
  const rawGroup=group=>{
    if(["model","collision","outline"].includes(group)) return scene.objects.filter(o=>o.group===group).map(o=>clone(o.source));
    return clone(scene.d[group]||{});
  };
  function fieldGroup(group=mode) {
    if(!row.custom) throw Error("原版模板由游戏决定形状，可复制为独立自定义模型");
    if(scope==="base" && Object.hasOwn(scene.owners,group)) throw Error("当前状态有独立覆盖，请选择“本状态”或“覆盖组”");
    const src=target(group);
    if(!Object.hasOwn(src,group)) src[group]=rawGroup(group);
    return src[group];
  }
  function mutateBox(bounds) {
    if(bounds.length!==6||!bounds.every(Number.isFinite)||bounds.slice(0,3).some((v,k)=>v>=bounds[k+3]))throw Error("起点必须小于终点");
    if(mode!=="sockets"&&bounds.some(v=>v< -16||v>32))throw Error("坐标范围为 -16 到 32");
    const arr=fieldGroup();
    if(mode==="sockets") arr[index].pos=PropView.mid(bounds).map(num);
    else if(mode==="model"||mode==="regions") arr[index].box=bounds;
    else arr[index]=bounds;
  }
  function updateStatus() {
    const text=JSON.stringify(doc), fresh=text===checkSource, warnings=checked.report.warnings;
    $("#dirty").textContent=text===saved?"":"● 未保存";
    $("#dirty").classList.toggle("warn",text!==saved);
    $("#status").innerHTML=icon(fresh?"check":"dot")+(!fresh?"已修改 · 待校验":warnings.length?warnings.length+" 条提醒":"校验通过");
    $("#status").className=fresh&&!warnings.length?"good":"warn";
    const items=scene.objects.filter(o=>o.group==="model");
    const faces=items.reduce((n,o)=>n+6-Object.values(o.def.faces||{}).filter(x=>x===false).length,0);
    $("#stats").innerHTML=`<span>方块 <b>${rows.length}</b></span><span>状态 <b>${row.count}</b></span><span>立方体 <b>${items.length}</b></span><span>面 <b>${faces}</b></span><span>光照 <b>${scene.d.light||0}</b></span>`;
    $('[data-act=undo]').disabled=!undo.length;$('[data-act=redo]').disabled=!redo.length;
  }

  function scheduleThumbs(){
    if(thumbFrame)return;
    thumbFrame=requestAnimationFrame(()=>{
      thumbFrame=null;
      const parent=$("#assets"), box=parent.getBoundingClientRect();
      for(const canvas of $$("#assets canvas")){
        const bounds=canvas.getBoundingClientRect();
        if(bounds.bottom<box.top-60||bounds.top>box.bottom+60) continue;
        const r=rows[+canvas.dataset.i];
        if(!r)continue;
        try{PropView.thumbnail(canvas,S.scene(r,{},null,0),viewport.materials)}catch{ /* invalid draft */ }
      }
    });
  }
  function assets() {
    const q=$("#search").value.trim().toLowerCase(), groups=new Map();
    for(let i=0;i<rows.length;i++){
      const r=rows[i];
      if(!(r.key+" "+r.label+" "+r.form).toLowerCase().includes(q))continue;
      const id=r.family||"";
      if(!groups.has(id))groups.set(id,[]);
      groups.get(id).push([r,i]);
    }
    $("#count").textContent=String(rows.length).padStart(2,"0");
    const library=$("#assets"), scroll=library.scrollTop;
    library.innerHTML=[...groups].map(([group,items])=>{
      const open=!collapsed.has(group)||q;
      const label=group?S.title(doc.families[group],group):"独立方块";
      const head=`<button class="group-title" data-group="${escape(group)}">${icon(open?"down":"right")}<span class="clip">${escape(label)}</span><small>${items.length}</small></button>`;
      return head+(open?items.map(([r,i])=>`<button data-key="${escape(r.key)}" class="asset ${r.key===key?"on":""}" title="${escape(r.key)}"><canvas data-i="${i}" class="thumb" width="68" height="68"></canvas><div><b>${escape(r.label)}</b><code>${escape(r.key)}</code></div><small>${r.level}</small></button>`).join(""):"");
    }).join("")||'<p>没有匹配的方块</p>';
    library.scrollTop=scroll;scheduleThumbs();
  }
  function tree() {
    const items=list(), parent=$("#structure"), scroll=parent.scrollTop;
    const title=mode==="animation"?"骨骼轨道":groups[mode]+"部件";
    $("#structureTitle").innerHTML=escape(title)+" <small>"+(mode==="animation"?Object.keys(scene.clip?.tracks||{}).length:items.length)+"</small>";
    $('[data-act=add]').disabled=!row.custom;
    if(mode==="animation") {
      parent.innerHTML=Object.entries(scene.clip?.tracks||{}).map(([name,seq])=>`<button class="tree ${name===track?"on":""}" data-track="${escape(name)}">${icon("bone")}<b>${escape(name)}</b><small>${seq.length} 帧</small></button>`).join("")||'<p>添加骨骼并创建动作，或从动态家具开始。</p>';
    } else {
      parent.innerHTML=items.map((o,i)=>{
        const label=o.def.id||o.name;
        const name=!o.def.id&&mode==="model"?"立方体 "+(i+1):label;
        return `<button class="tree ${index===o.index?"on":""}" data-item="${i}" title="${escape(name)}">${icon(mode)}<b>${escape(name)}</b><small>${escape(o.def.bone||String(i+1).padStart(2,"0"))}</small></button>`;
      }).join("")||'<p>本层为空。用右上角的 + 新增。</p>';
    }
    parent.scrollTop=scroll;
  }
  function headings() {
    $("#file").textContent=boot.label&&live?boot.label:doc.name||doc.namespace;
    $("#version").textContent="v"+boot.version;
    $("#title").textContent=row.label;$("#level").textContent=row.level;
    $("#identifier").textContent=doc.namespace+":"+row.key;
    $("#saveLabel").textContent=live?"保存工程":"下载 JSON";
    $("#tools").innerHTML=Object.entries(groups).map(([k,v])=>`<button class="${mode===k?"on":""}" data-mode="${k}" title="${v}" aria-label="${v}"><span>${icon(k)}</span><span>${v}</span></button>`).join("");
    $("#viewTabs").innerHTML=Object.entries({orbit:"轴测",front:"正面",side:"侧面",top:"顶视"}).map(([k,v])=>`<button class="${cam===k?"on":""}" data-view="${k}">${v}</button>`).join("");
    $("#snap").innerHTML=`<span>吸附</span><select aria-label="吸附步长" id="snapSize">${option([.0625,.125,.25,.5,1,2,4],snap)}</select>`;
    $('[data-act=grid]').classList.toggle("on",grid);
    for(const el of $$("[data-tab]")) el.classList.toggle("on",el.dataset.tab===tab);
    document.title=row.label+" · PropStudio";
  }

  let bindings=[];
  const bind=(callback)=>{bindings.push(callback);return 'data-input="'+(bindings.length-1)+'"'};
  const select=(items,value,change,attrs="")=>`<select ${attrs} ${bind(change)}>${option(items,value)}</select>`;
  const input=(value,change,attrs="")=>`<input ${attrs} value="${escape(value)}" ${bind(change)}>`;
  const number=(v,fn,attrs="")=>input(v,fn,'type="number" step="any" '+attrs);
  const check=(v,fn)=>`<input type="checkbox" ${v?"checked":""} ${bind(fn)}>`;
  const control=(name,contents)=>`<div class="row"><label title="${escape(name)}">${escape(name)}</label>${contents}</div>`;
  function axes(values,fn,extra="") {
    return `<div class="triple">${values.map((v,i)=>`<label class="axis"><i>${"XYZ"[i]}</i>${number(num(v),n=>{const a=[...values];a[i]=n;fn(a,i)},'aria-label="'+extra+" "+"XYZ"[i]+'"')}</label>`).join("")}</div>`;
  }
  function states() {
    const body=Object.entries(row.props).map(([k,values])=>control(labels[k]||k,select(values,state[k],v=>{
      const motion=row.d.components?.motion;
      const binding=Object.values(motion?.parts||{main:motion}).find(p=>p?.collision && (p.collision.property||"open")===k);
      if(binding) {
        stop();clipName=binding.clip;tick=v==="true"?row.d.clips[clipName].length:0;
      }
      state[k]=v;scope="base";refresh();
    },`data-state="${escape(k)}" aria-label="${escape(k)}"`))).join("");
    return body?panel("预览状态",body,`<small>${row.count} 组合</small>`):"";
  }
  function scopeControls() {
    if(!row.custom||row.count===1||!["collision","outline","model"].includes(mode))return "";
    const id=scene.owners[mode];
    if(id!==undefined && scope==="base") scope="owner";
    if(id===undefined && scope==="owner")scope="base";
    const targets=id!==undefined?{owner:"覆盖组",state:"本状态"}:{base:"默认值",state:"本状态"};
    return panel("编辑范围",control("写入",select(targets,scope,v=>{scope=v;inspector()},'id="editScope"'))+
      (id!==undefined?`<code>${escape(S.selector(row.d.variants[id].when))}</code>`+act("revert","移除本组覆盖","undo","sub"):""));
  }
  function textureField(label,current,write) {
    const slots=new Set([...Object.keys(doc.textures||{}),...Object.keys(boot.library)]);
    const preview=viewport.materials.get(current);
    const title=current?.color||current||"";
    const choices={"":"当前贴图",...Object.fromEntries([...slots].map(k=>[k,k]))};
    const pick=select(choices,slots.has(current)?current:"",v=>{if(!v)return;edit(()=>{
      doc.textures??={};
      if(!Object.hasOwn(doc.textures,v))doc.textures[v]=clone(boot.library[v]);
      write(v);
    })},`aria-label="${escape(label)}"`);
    const img=`<img class="swatch" alt="" src="${preview.toDataURL()}" title="${escape(title)}">`;
    const upload=`<button class="icon small-btn" title="导入 PNG" data-png="${bindings.length}">${icon("folder")}</button>`;
    bindings.push(data=>edit(()=>write(data)));
    return control(label,img+pick+upload);
  }
  function materialSection() {
    const data=row.d, native={"door":["lower","upper","item"],"pillar":["side","end"],"slab":["side","top","bottom"],"stairs":["side","top","bottom"],"block":S.faces,"bricks":S.faces};
    const slots=row.custom?Object.keys(data.textures||{}):(native[row.form]||[]);
    const slotField=k=>textureField(labels[k]||({side:"侧面",end:"端面",item:"物品图标"})[k]||k,data.textures?.[k]||data.texture,v=>{
      const dst=sourceForEdit();
      if(!row.custom&&Object.hasOwn(dst,k)) dst[k]=v;
      else {dst.textures??={};dst.textures[k]=v}
    });
    let body=textureField("基础贴图",data.texture,v=>sourceForEdit().texture=v)+slots.map(slotField).join("");
    body+=control("渲染层",select(["solid","cutout","cutout_mipped","translucent"],data.layer||(["door","trapdoor","plant"].includes(row.form)?"cutout":"solid"),v=>edit(()=>sourceForEdit().layer=v)));
    return panel("材质",body,act("material","新建","plus","small-btn sub"));
  }
  function blockProps() {
    const d=row.d;
    const set=k=>v=>edit(()=>{sourceForEdit()[k]=v});
    let info=control("名称",input(row.label,v=>edit(()=>{
      if(!v.trim())throw Error("名称不能为空");
      const dst=sourceForEdit();
      dst.names??={};dst.names.zh_cn=v;
    })))+control("ID",`<code class="clip" title="${escape(key)}">${escape(key)}</code>`)
      +control("模板",`<code>${escape(presets[row.form]||row.form)}</code>`);
    if(row.family) info+=act("family","编辑材质族","layers","sub");
    if(!row.custom) info+=act("convert","复制当前形态为自定义模型","copy","sub");
    let material=materialSection();
    const light=control("发光等级",number(d.light||0,set("light"),'min="0" max="15" step="1"'));
    const physics=[["hardness","硬度",1.5],["resistance","抗爆性",Math.max(d.hardness??1.5,0)],["friction","摩擦力",.6],
      ["speed","速度倍率",1],["jump","跳跃倍率",1],...(row.custom?[["bounce","回弹",0]]:[])].map(([k,title,val])=>control(title,number(d[k]??val,set(k)))).join("");
    const placement=row.custom?panel("放置",control("支撑",select(["none","floor","wall","ceiling"],d.mount||"none",v=>edit(()=>{
      row.src.mount=v;if(v==="wall")row.src.facing=true;
    })))+control("水平朝向",check(!!row.props.facing,set("facing")))+control("允许水浸",check(!!d.waterlogged,set("waterlogged")))):"";
    const actions=row.custom?panel("行为组件",act("behaviors","管理组件 · "+Object.keys(d.components||{}).length,"regions","sub")):"";
    return panel("基本属性",info)+states()+material+placement+panel("物理与光照",physics+light+
      control("音效",select(boot.sounds,(d.sound||"stone").replace("minecraft:",""),set("sound")))+
      control("工具",select(["any","axe","pickaxe","hoe","shovel"],d.tool||"any",set("tool")))+
      control("可燃",check(!!d.flammable,set("flammable"))))+actions+panel("管理",act("duplicateBlock","复制方块","copy","sub")+act("deleteBlock","移除方块","trash","sub danger"));
  }
  function boxPanel(obj) {
    if(!obj&&row.custom) return scopeControls()+panel(groups[mode],note("本层还没有对象。")+act("add","新增","plus","sub")+
       (mode==="collision"?act("fromModel","从固定模型重建","","sub"):""))+states();
    if(!row.custom) {
      return panel("模板形状",note("原版模板使用游戏内置行为。可在下方切换状态，或将当前外形复制为自定义方块。")+
        (obj?`<code>${obj.box.slice(0,3).map(num).join(" , ")} → ${obj.box.slice(3).map(num).join(" , ")}</code>`:"")+
        act("convert","复制当前形态","copy","sub"))+states()+materialSection()+(row.family?panel("批量编辑",act("family","材质族设置","layers","sub")):"");
    }
    const b=obj.box, loc=obj.def;
    let body="";
    if(mode==="model") body=control("名称",input(loc.id||"",v=>edit(()=>{fieldGroup()[index].id=validateName(v)}),'placeholder="部件 ID"'));
    if(mode==="sockets") {
      body+=`<h4>位置</h4>`+axes(loc.pos,v=>edit(()=>fieldGroup()[index].pos=v),"挂点");
      body+=`<h4>旋转 · 度</h4>`+axes(loc.rotate||[0,0,0],v=>edit(()=>fieldGroup()[index].rotate=v),"挂点旋转");
    } else {
      body+=`<h4>起点</h4>`+axes(b.slice(0,3),v=>edit(()=>mutateBox([...v,...b.slice(3)])),"起点")
        +`<h4>终点</h4>`+axes(b.slice(3),v=>edit(()=>mutateBox([...b.slice(0,3),...v])),"终点")
        +`<div class="row dimensions"><span>尺寸</span><code>${[0,1,2].map(k=>num(b[k+3]-b[k])).join(" × ")}</code></div>`;
    }
    if(b.slice(0,3).some(v=>v<0)||b.slice(3).some(v=>v>16))body+=note("超出单格范围，检查邻格占用。","warn");
    const bar=`<div class="row tight">${act("duplicate","复制","copy","sub")}${act("mirror","镜像","mirror","sub")}${act("remove","","trash","icon danger","删除")}</div>`;
    const head=panel(mode==="model"?"立方体":obj.name,body+bar,`<span class="attr">1 / 16</span>`);
    let related="";
    const bones=Object.keys(row.d.bones||{});
    if(bones.length && ["model","regions","sockets"].includes(mode)) related+=panel("绑定",control("骨骼",select({"":"固定",...Object.fromEntries(bones.map(k=>[k,k]))},loc.bone||"",v=>edit(()=>{
      const ref=fieldGroup()[index]; if(v)ref.bone=v;else delete ref.bone;
    }))));
    if(mode==="regions"){
      const options=B.choices(row.d), parts=Object.keys(B.parts(row.d));
      options[loc.action]??=B.names[loc.action]||loc.action;
      let info=control("动作",select(options,loc.action,v=>edit(()=>{
        const r=fieldGroup()[index];r.action=v;
        if(["motion","take","insert"].includes(v))r.part??=parts[0]||"main";
        else delete r.part;
      }),'aria-label="区域动作"'));
      if(["motion","take","insert"].includes(loc.action))info+=control("活动件",select(parts,loc.part||"main",v=>edit(()=>fieldGroup()[index].part=v)));
      for(const [k,values] of Object.entries(row.props)){
        info+=control(labels[k]||k,select({"":"全部状态",...Object.fromEntries(values.map(v=>[v,labels[v]||v]))},loc.when?.[k]??"",v=>edit(()=>{
          const r=fieldGroup()[index];
          r.when??={};
          if(v){r.when[k]=v;state[k]=v}else delete r.when[k];
        })));
      }
      related+=panel("响应",info+act("behaviors","配置行为","regions","sub"));
    }
    if(mode==="collision"||mode==="outline") related+=panel("形状工具",act("fromModel","从固定模型重建","","sub")+act("useOther",mode==="collision"?"复制选框":"复制碰撞","","sub"));
    return scopeControls()+head+states()+related+(mode==="model"?modelProps(loc):"");
  }

  function modelProps(loc) {
    const slots=["all",...Object.keys(scene.d.textures||{})];
    const change=fn=>v=>edit(()=>fn(fieldGroup()[index],v));
    const rot=loc.rotation||{axis:"y",angle:0,origin:[8,8,8]};
    const editRot=(k,v)=>edit(()=>{
      const part=fieldGroup()[index];
      part.rotation={...rot,[k]:v};
    });
    const rotation=control("旋转轴",select(["x","y","z"],rot.axis,v=>editRot("axis",v)))+
      control("角度",select([-45,-22.5,0,22.5,45],rot.angle,v=>editRot("angle",+v)))+
      "<h4>旋转中心</h4>"+axes(rot.origin||[8,8,8],v=>editRot("origin",v),"旋转中心")+
      control("缩放修正",check(!!rot.rescale,v=>editRot("rescale",v)));
    const face=loc.faces?.[side];
    const def=typeof face==="string"?{texture:face}:face||{};
    const uv=def.uv||loc.uv||S.defaultUV(loc.box,side);
    const set=(k,v)=>edit(()=>{
      const part=fieldGroup()[index];part.faces??={};
      const opts={...def,[k]:v};if(v==null)delete opts[k];
      part.faces[side]=opts;
    });
    const faceContents=control("表面",select(S.faces,side,v=>{side=v;inspector()}))+
      control("显示",check(face!==false,change((o,v)=>{o.faces??={};o.faces[side]=v?{}:false})))+
      (face===false?"":control("贴图槽",select(["",...slots],def.texture||"",v=>set("texture",v||null)))+
       control("UV 旋转",select([0,90,180,270],def.rotation||0,v=>set("rotation",Number(v))))+
       "<h4>UV · U1 / V1 / U2 / V2</h4>"+`<div class="row tight">${uv.map((n,i)=>number(n,v=>{
          const updated=[...uv];updated[i]=v;
          if(v<0||v>16||updated[0]===updated[2]||updated[1]===updated[3])throw Error("UV 坐标须在 0 到 16 内，并有非零面积");
          set("uv",updated);
       },'aria-label="UV '+(i+1)+'"')).join("")}</div>`+act("resetUv","恢复自动 UV","undo","sub"));
    return panel("材质与照明",
      control("贴图槽",select(slots,loc.texture||"all",change((o,v)=>o.texture=v)))+
      control("自发光",number(loc.glow||0,change((o,v)=>o.glow=v),'min="0" max="15"'))+
      control("表面染色",input(loc.tint||scene.d.tint||"#ffffff",change((o,v)=>o.tint=v),'type="color"'))+
      control("明暗处理",check(loc.shade!==false,change((o,v)=>o.shade=v))))+
      panel("局部旋转",rotation)+panel("逐面 UV",faceContents);
  }
  function animationProps() {
    const clip=scene.clip, bone=scene.d.bones?.[track];
    let contents=act("animation","添加活动骨骼","plus","sub");
    if(!clip) return panel("事件动作",note("选定需要移动的立方体，创建骨骼并设置起止关键帧。")+contents);
    const keys=clip.tracks?.[track]||[];
    const at=keys.findIndex(frame=>Math.abs(frame[0]-tick)<.0001);
    const sample=S.sample(clip,track,tick);
    const set=(offset,xyz)=>edit(()=>{
      const frames=row.src.clips[clipName].tracks[track];
      const frame=at>=0?frames[at]:[tick,...sample];
      frame.splice(offset,3,...xyz);
      if(at<0) {frames.push(frame);frames.sort((a,b)=>a[0]-b[0])}
    });
    contents+=control("插值",select(["linear","smoothstep"],clip.curve||"smoothstep",v=>edit(()=>row.src.clips[clipName].curve=v)))+
      control("时长",number(clip.length,v=>edit(()=>{
        if(!Number.isInteger(v)||v<1||v>1200)throw Error("时长范围为 1 到 1200 整刻");
        const ratio=v/clip.length;
        for(const values of Object.values(clip.tracks))for(const f of values) f[0]=num(f[0]*ratio);
        clip.length=v;tick=num(tick*ratio);
      })))+`<small>${num(clip.length/20)} s  · 20 TPS</small>`;
    let keyPanel="";
    if(bone) {
      contents+=`<h4>${escape(track)} · 骨骼原点</h4>`+axes(bone.pivot||[8,0,8],v=>edit(()=>bone.pivot=v),"骨骼原点");
      keyPanel=panel("关键帧",`<div class="row wrap">${keys.map((frame,i)=>`<button class="sub ${at===i?"on":""}" data-tick="${frame[0]}">${num(frame[0])} t</button>`).join("")}</div>`+
        "<h4>平移</h4>"+axes(sample.slice(0,3),v=>set(1,v),"平移")+"<h4>旋转 · 度</h4>"+axes(sample.slice(3),v=>set(4,v),"旋转")+
        (at<0?act("insertKey","插入关键帧","plus","sub"):at>0&&at<keys.length-1?act("removeKey","删除关键帧","trash","sub danger"):""),
        `<code>${num(tick)} t</code>`);
    }
    return panel("事件动作",contents)+keyPanel;
  }
  function inspector(reset=false) {
    const parent=$("#props"), scroll=parent.scrollTop;
    bindings=[];
    if(tab==="source") {
      parent.innerHTML=panel("工程 JSON",note("编辑整份源文件。应用后可撤销，保存前请先校验。")+
        '<textarea id="code" spellcheck="false" aria-label="工程源码"></textarea><div class="row">'+act("discardCode","重置","","sub")+act("applyCode","应用修改","check","primary")+'</div>');
      $("#code").value=sourceBuffer??JSON.stringify(doc,null,2);
      $("#code").oninput=e=>{sourceBuffer=e.target.value;editingSource=true};
    } else if(tab==="block") parent.innerHTML=blockProps();
    else if(tab==="behavior")parent.innerHTML=B.inspector(row,{panel,note,act,control,select,input,check,number,edit,escape});
    else parent.innerHTML=mode==="animation"?animationProps():boxPanel(selected());
    parent.scrollTop=reset?0:scroll;
  }
  function timeline() {
    const el=$("#timeline"),clip=scene.clip;
    el.hidden=!clip;
    if(!clip) {el.innerHTML="";return}
    const ticks=Math.min(10,clip.length);
    const marks=Array.from({length:ticks+1},(_,i)=>`<small style="left:${100*i/ticks}%">${num(clip.length*i/ticks)}</small>`).join("");
    const keys=clip.tracks?.[track]||[];
    el.innerHTML=`<div class="row">${act("first","","first","icon","首帧")}${act("play","",playing?"pause":"play","icon on","播放 / 暂停  Space")}${act("last","","last","icon","尾帧")}
        <select id="clip" aria-label="动作">${option(Object.keys(scene.d.clips),clipName)}</select>
        <div class="grow"></div><code id="clock"></code><small>20 TPS</small></div>
      <div id="strip" role="slider" tabindex="0" aria-valuemin="0" aria-valuemax="${clip.length}" aria-label="动作进度">
        ${marks}${keys.map(f=>`<i style="left:${100*f[0]/clip.length}%"></i>`).join("")}<b></b>
      </div>`;
    const strip=$("#strip");
    const seek=e=>{
      const b=strip.getBoundingClientRect();
      const point=scene.clip.length*clamp((e.clientX-b.left)/b.width);
      const nearest=keys.find(f=>Math.abs(f[0]-point)*b.width/clip.length<6);
      jump(nearest?nearest[0]:Math.round(point*4)/4);
    };
    strip.onpointerdown=e=>{stop();strip.setPointerCapture(e.pointerId);seek(e)};
    strip.onpointermove=e=>{if(strip.hasPointerCapture(e.pointerId))seek(e)};
    strip.onkeydown=e=>{if(["ArrowLeft","ArrowRight"].includes(e.key)){e.preventDefault();stop();jump(tick+(e.key==="ArrowRight"?1:-1))}};
    updateTime();
  }
  function updateTime() {
    if(!scene.clip||!$("#strip"))return;
    const pct=100*tick/scene.clip.length+"%";
    $("#strip").style.setProperty("--phase",pct);$("#strip").setAttribute("aria-valuenow",num(tick));
    $("#strip b").style.left=pct;$("#clock").textContent=num(tick)+" / "+scene.clip.length+" t";
  }
  function jump(value) {
    if(!scene.clip)return;
    tick=clamp(value,0,scene.clip.length);
    scene=S.scene(row,state,clipName,tick,playing&&direction<0);
    if(Object.keys(scene.state).some(k=>scene.state[k]!==state[k])) {
      state=scene.state;
      for(const field of document.querySelectorAll("select[data-state]"))field.value=state[field.dataset.state];
    }
    viewport.request();updateTime();
    if(!playing&&mode==="animation") inspector();
  }
  function stop(){
    playing=false;stamp=0;
    const button=$('[data-act="play"]');
    if(button)button.innerHTML=icon("play");
  }
  function play() {
    if(!scene.clip) return;
    if(playing) {stop();jump(tick);return}
    if(tick===scene.clip.length)direction=-1;
    if(tick===0)direction=1;
    playing=true;stamp=performance.now();timeline();
    const step=t=>{
      if(!playing||!scene.clip)return;
      const next=tick+direction*Math.max(0,t-stamp)/50;stamp=t;
      if(next>=scene.clip.length||next<=0)direction*=-1;
      jump(next);requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }
  function refresh(reset=false) {
    sync();headings();assets();tree();inspector(reset);timeline();updateStatus();
    if(reset){cam="orbit";viewport.camera(cam);$(".asset.on")?.scrollIntoView({block:"nearest"})}
    viewport.request();
  }

  function modal(title,body,handler,label="确认",wide=false) {
    const el=$("#dialog");
    el.className=wide?"wide-modal":"";
    el.innerHTML=`<form id="form"><section class="panel"><div class="row"><h3>${escape(title)}</h3>${act("cancel","","cross","icon","关闭")}</div></section><section class="panel">${body}<div id="modalError" class="error"></div></section>${handler?`<div class="foot">${act("cancel","取消","","sub")}<button class="primary">${escape(label)}</button></div>`:""}</form>`;
    modalAction=handler;
    if(!el.open)el.showModal();
    const f=$("#form");
    f.onsubmit=e=>{
      e.preventDefault();
      try {
        if(modalAction)modalAction(Object.fromEntries(new FormData(f)));
        el.close();
      }catch(error){$("#modalError").textContent=error.message}
    };
  }
  const nameField=(label,value,k="name")=>control(label,`<input required name="${k}" value="${escape(value)}" autocomplete="off" maxlength="96">`);
  const fieldSelect=(name,k,items,value)=>control(name,`<select name="${k}">${option(items,value)}</select>`);
  const freeName=(base,used)=>{
    if(!used.includes(base))return base;
    let i=2;while(used.includes(base+"_"+i))i++;
    return base+"_"+i;
  };
  const usedNames=()=>[...rows.map(r=>r.key),...Object.keys(doc.families||{})];
  function addLibrary() {
    doc.textures??={};
    for(const [k,v] of Object.entries(boot.library))if(!Object.hasOwn(doc.textures,k))doc.textures[k]=clone(v);
  }
  function newBlock(kind="block",from=null) {
    const templates={block:"基础整块",custom:"自定义模型",family:"巧克力材质族",plant:"交叉植物"};
    for(const [id,template] of Object.entries(boot.prefabs))templates[id]=S.title(template,id);
    const id=freeName(from?key+"_copy":kind==="family"?"cocoa":"new_block",usedNames());
    modal(from?"复制方块":"新增内容",nameField("注册名",id)+nameField("中文名",from?row.label+" · 副本":"新方块","label")+
      (from?note("副本是独立方块。原版模板只复制当前形态，邻接和交互需另行配置。"):fieldSelect("起点","kind",templates,kind))+
      note("注册名会写入世界存档。发布后请保持稳定。"), values=>{
        const id=validateName(values.name);
        if(usedNames().includes(id))throw Error("此 ID 已存在");
        edit(()=>{
          const k=values.kind;
          if(k==="family") {
            addLibrary();doc.families??={};
            const family=clone(boot.chocolate);family.names={zh_cn:values.label};
            family.forms.stairs.base="bricks";doc.families[id]=family;
            key=id+"_block";
          } else {
            doc.blocks??={};
            let data;
            if(from) data=clone(from);
            else if(Object.hasOwn(boot.prefabs,k)){addLibrary();data=clone(boot.prefabs[k])}
            else data=k==="custom"?{template:"custom",texture:"#8d5a40",model:[{id:"base",box:[2,0,2,14,12,14]}],facing:true}:
              k==="plant"?{template:"plant",texture:{color:"#70a35d",pattern:"leaf"}}:{texture:{color:"#905436",pattern:"tile"}};
            data.names={zh_cn:values.label};doc.blocks[id]=data;key=id;
          }
          tab="detail";mode="model";index=0;state={};scope="base";layers.model=true;$("#search").value="";
        },true);
      },"创建");
  }
  function staticCopy() {
    const d=scene.d, models=rawGroup("model");
    const data={template:"custom",texture:d.texture,textures:d.textures||{},model:models,collision:rawGroup("collision"),outline:rawGroup("outline")};
    for(const k of ["friction","sound","layer","hardness","resistance","light"])if(d[k]!==undefined)data[k]=d[k];
    for(const [i,m] of data.model.entries()){
      if(m.turns){
        const a=S.turn(m.box.slice(0,3),m.turns),b=S.turn(m.box.slice(3),m.turns);
        m.box=[...a.map((x,j)=>Math.min(x,b[j])),...a.map((x,j)=>Math.max(x,b[j]))];delete m.turns;
      }
      if(!Object.hasOwn(data.textures,m.texture))m.texture="all";
      m.id??="part_"+(i+1);
    }
    if(!data.model.length||!data.outline.length)throw Error("请选择有可见几何的状态");
    return data;
  }
  function familyDialog() {
    const family=doc.families[row.family], selected=Array.isArray(family.forms)?family.forms:Object.keys(family.forms);
    modal("编辑材质族",nameField("中文名",S.title(family,row.family),"title")+
      fieldSelect("基础纹理","texture",{"":"保留当前贴图",...Object.fromEntries(Object.keys(doc.textures||{}).map(k=>[k,k]))},family.texture)+
      `<div class="choices">${boot.forms.map(name=>`<label class="row"><input type="checkbox" name="form_${name}" ${selected.includes(name)?"checked":""}> ${boot.names[name]} <small>${name}</small></label>`).join("")}</div>`+
      control("合成配方",`<input type="checkbox" name="recipes" ${family.recipes?"checked":""}>`)+
      note("保留选中模板的单独覆盖。移除已发布 ID 前请确认存档迁移。","warn"),values=>{
        const selectedForms=boot.forms.filter(name=>values["form_"+name]);
        if(!selectedForms.length)throw Error("至少保留一种形态");
        if(!selectedForms.includes("block")&&(selectedForms.includes("stairs")||values.recipes))throw Error("楼梯或自动配方需要基础整块");
        const forms=Object.fromEntries(selectedForms.map(k=>[k,family.forms[k]||{}]));
        for(const spec of Object.values(forms)) if(spec.base&&!forms[spec.base])throw Error("仍有其他形态依赖 "+spec.base);
        edit(()=>{
          family.forms=forms;family.names??={};family.names.zh_cn=values.title;
          if(values.texture)family.texture=values.texture;
          family.recipes=!!values.recipes;
          if(!forms[row.part])key=forms[selectedForms[0]].id||row.family+"_"+selectedForms[0];
        },true);
      },"重新生成");
  }
  function materialDialog() {
    const id=freeName("material",Object.keys(doc.textures||{}));
    modal("新建材质",nameField("贴图槽",id)+control("底色",'<input name="color" type="color" value="#aa603d">')+
      fieldSelect("纹样","pattern",boot.patterns,"grain")+note("本地编辑器校验时会生成精确的像素纹理。离线修改先显示底色。"),values=>{
        const key=validateName(values.name);
        if(Object.hasOwn(doc.textures||{},key))throw Error("材质 ID 已存在");
        edit(()=>{
          doc.textures??={};doc.textures[key]={color:values.color,pattern:values.pattern};
          const dst=sourceForEdit();
          if(row.custom){
            dst.textures??={};dst.textures[key]=key;
            if(mode==="model"&&selected())fieldGroup()[index].texture=key;
          } else dst.texture=key;
        });
      },"添加并应用");
  }
  function animationDialog() {
    if(!row.custom)throw Error("需要自定义模型");
    const candidates=scene.objects.filter(o=>o.group==="model"&&!o.def.bone);
    if(!candidates.length)throw Error("没有可绑定的固定部件");
    const key=freeName("slide",Object.keys(row.d.bones||{}));
    modal("创建活动骨骼",nameField("骨骼名",key)+fieldSelect("运动","kind",{slide:"拉出 8 像素",swing:"绕左轴转动 90°",press:"下压 1 像素"},"slide")+
      `<div class="choices">${candidates.map(o=>`<label class="row"><input type="checkbox" name="part_${o.index}" ${(mode==="model"?index===o.index:o===candidates[0])?"checked":""}><span class="clip">${escape(o.name)}</span></label>`).join("")}</div>`+note("将保留原始固定碰撞与选框，可在时间轴继续修改关键帧。"),values=>{
        const name=validateName(values.name);
        if(Object.hasOwn(row.d.bones||{},name))throw Error("骨骼已存在");
        const parts=candidates.filter(o=>values["part_"+o.index]);
        if(!parts.length)throw Error("请选择至少一个立方体");
        edit(()=>{
          const d=row.src;
          d.model??=rawGroup("model");d.collision??=rawGroup("collision");d.outline??=rawGroup("outline");
          d.bones??={};d.clips??={};d.components??={};
          const b=parts[0].box,pivot=PropView.mid(b);
          if(values.kind==="swing")pivot[0]=b[0];
          d.bones[name]={pivot};
          for(const p of parts)d.model[p.index].bone=name;
          const clip=Object.keys(d.clips)[0]||"action";
          d.clips[clip]??={length:8,curve:"smoothstep",tracks:{}};
          const to=({slide:[0,0,8,0,0,0],swing:[0,0,0,0,-90,0],press:[0,-1,0,0,0,0]})[values.kind];
          d.clips[clip].tracks[name]=[[0,0,0,0,0,0,0],[d.clips[clip].length,...to]];
          d.components.motion??={clip};
          track=name;clipName=clip;mode="animation";tick=0;tab="detail";
        });
      },"绑定");
  }

  function componentsDialog(){
    const d=row.src;
    const options=Object.fromEntries(["seat","switch","consume","cycle","inventory","projectile","host"]
      .filter(k=>!d.components?.[k]).map(k=>[k,B.names[k]]));
    if(!Object.keys(options).length)throw Error("已添加全部基础组件");
    modal("添加交互",fieldSelect("组件","id",options,Object.keys(options)[0])+
      note("多个交互共用一个方块时，需要在交互区中指定各自的动作。"),values=>edit(()=>{
        B.add(d,values.id);
        tab="behavior";
      }),"添加");
  }
  function addPart(copy=false) {
    if(mode==="animation") return animationDialog();
    const obj=selected();
    if(copy&&!obj)throw Error("请先选择部件");
    if(mode==="regions"||mode==="sockets") {
      const next=freeName(copy?obj.name:mode==="regions"?"handle":"socket",Object.keys(row.d[mode]||{}));
      const defs=B.choices(row.d);
      const selectAction=Object.keys(defs)[0];
      if(!selectAction&&mode==="regions"&&!copy){
        return modal("设置交互",note("请先配置可用的行为组件。")+act("behaviors","管理行为","regions","sub"));
      }
      return modal(groups[mode],nameField("名称",next)+(mode==="regions"&&!copy?fieldSelect("响应","action",defs,selectAction):""),v=>{
        const id=validateName(v.name);
        if(Object.hasOwn(row.d[mode]||{},id))throw Error("名称已存在");
        edit(()=>{
          const entry=copy?clone(obj.source):mode==="sockets"?{pos:[8,8,8]}:{box:[5,5,13,11,11,16],action:v.action};
          if(!copy&&["motion","take","insert"].includes(v.action)){
            const parts=B.parts(row.d);
            entry.part=Object.keys(parts).find(k=>v.action==="motion"?(!parts[k].trigger||parts[k].trigger==="use"):parts[k].slot!==undefined)||"main";
            const bone=Object.keys(row.d.clips?.[parts[entry.part]?.clip]?.tracks||{})[0];
            if(bone)entry.bone=bone;
          }
          fieldGroup()[id]=entry;
          index=id;
        });
      },"添加");
    }
    edit(()=>{
      const group=fieldGroup();
      let value=copy?clone(obj.source):[4,0,4,12,8,12];
      if(mode==="model") {
        const name=freeName("cube",group.map(o=>o.id));
        value=copy?{...value,id:name}:{id:name,box:value};
      }
      index=group.length;group.push(value);
    });
  }
  function mirror() {
    if(!selected())return;
    modal("沿中心镜像",fieldSelect("轴向","axis",["X","Y","Z"],"X")+note("镜像选中盒的位置。原有 UV 保留。"),v=>edit(()=>{
      const k="XYZ".indexOf(v.axis),b=[...selected().box],a=b[k],z=b[k+3];
      b[k]=16-z;b[k+3]=16-a;mutateBox(b);
      if(mode==="model"){
        const r=fieldGroup()[index].rotation;
        if(r){
          r.origin??=[8,8,8];r.origin[k]=16-r.origin[k];
          if(r.axis!==v.axis.toLowerCase())r.angle*=-1;
        }
      }
    }),"镜像");
  }
  function remove() {
    if(!selected()||!row.custom)return;
    edit(()=>{
      const group=fieldGroup();
      if(Array.isArray(group)){
        if(group.length===1 && (mode==="model"||mode==="outline"))throw Error("模型与选框至少需要一个盒子");
        group.splice(index,1);index=Math.max(0,index-1);
      } else delete group[index];
    });
  }
  function revert() {
    edit(()=>{
      const i=scene.owners[mode],v=row.src.variants[i];delete v[mode];
      if(Object.keys(v).length===1)row.src.variants.splice(i,1);
      scope="base";
    });
  }
  function fromModel(other=false) {
    const source=other?rawGroup(mode==="collision"?"outline":"collision"):
      scene.objects.filter(o=>o.group==="model"&&!o.def.bone&&!o.def.rotation?.angle).map(o=>o.box);
    if(!source.length&&mode==="outline")throw Error("选框不能为空");
    if(source.length>64)throw Error("最多 64 个盒子，请手动简化");
    edit(()=>{const g=fieldGroup();g.splice(0,g.length,...clone(source));index=0});
  }
  function more() {
    modal("工程工具",act("download","下载源文件 JSON","download","sub")+act("capture","保存视口 PNG","camera","sub")+
       act("open","打开本地 JSON 副本","folder","sub")+act("new","新建方块或材质族","plus","sub")+
       act("help","快捷键与导出命令","help","sub"));
  }
  function bundleDialog(){
    if(!live) return modal("离线导出",note("保存 JSON 后，在源文件目录运行命令即可生成 ZIP。进入本地编辑模式后可以在这里直接下载。")+
       `<pre>mcstudio prop bundle "${escape(doc.namespace)}.json" -o "${escape(doc.namespace)}.zip"</pre>`+
       act("download","下载 JSON","download","sub"));
    modal("导出源工程",fieldSelect("目标","mode",{
        standalone:"独立模组 · NeoForge 1.21.1",embedded:"嵌入现有模组",resources:"仅资源和数据"
      },"standalone")+
      control("Java 包名",`<input name="package" placeholder="dev.propstudio.mod_${escape(doc.namespace)}">`)+
      control("严格校验",'<input name="strict" type="checkbox">')+
      note("ZIP 含当前编辑内容、贴图、方块目录与检查结果。不会改写磁盘工程。独立模组解压后可用 JDK 21 运行 gradlew build。"),
      values=>attempt(()=>downloadBundle(values)),"校验并下载 ZIP");
  }
  async function downloadBundle(values){
    if(busy)throw Error("请等待当前请求结束");
    const name=doc.namespace;
    try {
      busy=true;
      notify("正在编译工程…");
      const result=await fetch(location.href,{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({action:"bundle",source:doc,mode:values.mode,strict:!!values.strict,
          package:values.package.trim()||undefined})});
      if(!result.ok)throw Error((await result.json()).error);
      const file=await result.blob();
      const url=URL.createObjectURL(file);
      download(url,name+"-"+values.mode+".zip");
      setTimeout(()=>URL.revokeObjectURL(url),60000);
      notify("已生成 ZIP · "+Math.ceil(file.size/1024)+" KiB");
    }finally{busy=false}
  }
  function help() {
    modal("操作与导出",`<p><kbd>拖动</kbd> 旋转视图　<kbd>右键</kbd> 平移　<kbd>滚轮</kbd> 缩放</p>
      <p><kbd>F</kbd> 画面居中　<kbd>G</kbd> 网格　<kbd>Space</kbd> 播放或暂停</p>
      <p><kbd>Ctrl S</kbd> 保存　<kbd>Ctrl Z</kbd> 撤销　<kbd>Ctrl Y</kbd> 重做</p>
      <p>点击部件，拖动六个彩色圆点改变尺寸。拖动中心菱形移动整个盒子。按住 Alt 微调到 1/16 模型像素。底层用 16 模型像素表示一格。</p>
      <p>将 JSON 和贴图放在同一工程目录，再运行以下命令。生成目录请与源文件分开。</p>
      <pre>mcstudio prop validate "${escape(boot.label||doc.namespace+".json")}"\nmcstudio prop export "${escape(boot.label||doc.namespace+".json")}" -o output --build</pre>`);
  }

  function download(href,name) {
    const link=document.createElement("a");link.href=href;link.download=name;document.body.append(link);link.click();link.remove();
  }
  function downloadSource() {
    if(editingSource) throw Error("请先应用或重置源码修改");
    const blob=new Blob([JSON.stringify(doc,null,2)+"\n"],{type:"application/json"});
    const url=URL.createObjectURL(blob);download(url,doc.namespace+".json");
    setTimeout(()=>URL.revokeObjectURL(url),60000);
    notify("已生成 JSON 文件，请保留相对路径引用的 PNG");
    if(!live){saved=JSON.stringify(doc);updateStatus()}
  }
  function report() {
    const info=checked.report;
    const block=info.definitions.find(b=>b.id===doc.namespace+":"+key);
    const costs=info.runtime;
    modal("工程检查",`<h3 class="good">${info.blocks} 个方块　${info.states} 种状态</h3>
       <p>方块实体 ${costs.blockEntity}　常驻 Ticker ${costs.ticker}　独立渲染器 ${costs.blockEntityRenderer}</p>`+
       info.warnings.map(v=>note(v,"warn")).join("")+
       (info.externalTextures.length?note("外部纹理在游戏资源包中解析，离线视口使用棋盘格。"):"")+
       `<pre>${escape(JSON.stringify(block,null,2))}</pre>`+note("以上为编译检查。游戏帧时间需要单独实测。"),null,null,true);
  }
  let busy=false;
  async function submit(save=false) {
    if(busy)return;
    if(editingSource)throw Error("请先应用或重置源码修改");
    if(!live) {
      if(save)return downloadSource();
      if(JSON.stringify(doc)===checkSource)return report();
      return modal("离线修改",note("本页未连接 Python 编译器。下载修改后的工程，在源文件目录中校验，或使用本地编辑模式。","warn")+
         `<pre>mcstudio prop validate "${escape(doc.namespace)}.json" --strict\nmcstudio prop edit "${escape(doc.namespace)}.json"</pre>`+act("download","下载 JSON","download","sub"));
    }
    const snapshot=JSON.stringify(doc);
    try {
      busy=true;
      const result=await fetch(location.href,{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({action:save?"save":"validate",source:doc,expected})});
      const response=await result.json();
      if(!response.ok)throw Error(response.error);
      checked=response.compiled;checkSource=snapshot;
      if(save) {saved=snapshot;expected=checked.report.sourceRevision}
      viewport.materials.configure(JSON.parse(snapshot),checked);
      refresh();
      if(save)notify("已保存  "+boot.label);
      else report();
    } finally {busy=false}
  }
  function open() {
    if(busy)throw Error("请等待当前保存结束");
    const pick=()=>$("#fileInput").click();
    if(dirty()||live||editingSource)modal("打开工程副本",note("将在离线模式打开新文件。当前页面中未保存的修改会丢失，原始磁盘文件保持原样。","warn"),pick,"选择文件");
    else pick();
  }
  function applyCode(reset=false) {
    const value=reset?null:JSON.parse($("#code").value);
    if(!reset){
      if(!value||value.format!=="propstudio/1"||typeof value.namespace!=="string")throw Error("需要 propstudio/1 源文件");
      S.entries(value);
      edit(()=>{doc=value;key=key||null;state={};scope="base";index=0});
    }
    editingSource=false;sourceBuffer=null;inspector();notify(reset?"已恢复工程内容":"源码修改已应用");
  }
  const actions={
    undo:()=>history(true),redo:()=>history(false),
    save:()=>submit(true), check:()=>submit(), download:downloadSource, bundle:bundleDialog, open, more, help,
    new:()=>newBlock(), duplicate:()=>addPart(true), add:()=>addPart(), remove, mirror, revert,
    fromModel:()=>fromModel(),useOther:()=>fromModel(true),source:()=>{tab="source";refresh()},
    applyCode:()=>applyCode(),discardCode:()=>applyCode(true),
    resetUv:()=>edit(()=>{
      const face=fieldGroup()[index].faces?.[side];
      if(face&&typeof face==="object"){delete face.uv;delete face.rotation}
    }),
    duplicateBlock:()=>newBlock("custom",row.family?staticCopy():row.src),
    convert:()=>newBlock("custom",staticCopy()),
    deleteBlock:()=>modal("移除 "+row.label,note("不会修改已经发布的包，后续更新时请注意存档兼容。","warn"),()=>edit(()=>{
      if(rows.length===1)throw Error("工程至少保留一个方块");
      if(row.family){sourceForEdit();const f=doc.families[row.family];delete f.forms[row.part];if(!Object.keys(f.forms).length)delete doc.families[row.family]}
      else delete doc.blocks[key];
      key=null;tab="detail";state={};
    },true),"移除"),
    family:familyDialog,material:materialDialog,components:componentsDialog,animation:animationDialog,
    behaviors:()=>{tab="behavior";headings();inspector(true)},
    zones:()=>setMode("regions"),
    sockets:()=>{setMode("sockets");index=row.d.components?.seat?.socket||"seat";refresh()},
    focus:()=>{cam="orbit";viewport.camera(cam);headings()},
    grid:()=>{grid=!grid;headings();viewport.request()},
    layers:()=>modal("视口图层",Object.entries(layers).map(([k,active])=>control(groups[k],`<input type="checkbox" name="${k}" ${active?"checked":""}>`)).join(""),form=>{
      for(const k of Object.keys(layers))layers[k]=!!form[k];
      viewport.request();
    },"应用"),
    capture:()=>{capture=true;try{download(viewport.capture(),key+".png")}finally{capture=false;viewport.request()}},
    first:()=>{stop();jump(0)},last:()=>{stop();jump(scene.clip.length)},play,
    insertKey:()=>edit(()=>{const frames=row.src.clips[clipName].tracks[track];frames.push([tick,...S.sample(scene.clip,track,tick).map(num)]);frames.sort((a,b)=>a[0]-b[0])}),
    removeKey:()=>edit(()=>{const frames=row.src.clips[clipName].tracks[track];const i=frames.findIndex(f=>Math.abs(f[0]-tick)<.0001);if(i>0&&i<frames.length-1)frames.splice(i,1)}),
    cancel:()=>$("#dialog").close(),
  };
  function attempt(task) {
    const fail=e=>{console.warn(e.message);notify(e.message||String(e),true)};
    try{const result=task();if(result?.catch)result.catch(fail)}catch(e){fail(e)}
  }
  document.addEventListener("click",e=>{
    const btn=e.target.closest("button");
    if(!btn||btn.disabled)return;
    const {act:action,tab:nextTab,mode:nextMode,key:id,group,item,view,track:bone,tick:frame,png}=btn.dataset;
    if(btn.closest("dialog")&&btn.type==="submit")return;
    attempt(()=>{
      if(editingSource&&!["applyCode","discardCode","open","cancel"].includes(action))throw Error("请先应用或重置源码修改");
      if(btn.closest("dialog"))$("#dialog").close();
      if(action?.startsWith("detach_")){
        const component=action.slice(7);
        return modal("移除组件",note("移除"+(B.names[component]||component)+"及关联交互。删除动作会将立方体固定在初始姿态，可用撤销恢复。","warn"),
          ()=>edit(()=>B.remove(row.src,component)),"移除");
      }
      if(action?.startsWith("motion_")){
        clipName=B.parts(row.d)[action.slice(7)].clip;tick=0;
        return setMode("animation");
      }
      if(action) return actions[action]?.();
      if(nextTab) {tab=nextTab;headings();inspector(true)}
      if(nextMode)setMode(nextMode);
      if(id)selectBlock(id);
      if(group!==undefined){if(collapsed.has(group))collapsed.delete(group);else collapsed.add(group);assets()}
      if(item!==undefined){index=list()[+item].index;tab="detail";tree();headings();inspector(true);viewport.request()}
      if(view){cam=view;viewport.camera(cam);headings()}
      if(bone){track=bone;refresh()}
      if(frame!==undefined){stop();jump(+frame)}
      if(png!==undefined){pngTarget=bindings[+png];$("#pngInput").click()}
    });
  });
  document.addEventListener("change",e=>{
    const el=e.target;
    if(el.id==="clip"){stop();clipName=el.value;tick=0;refresh()}
    if(el.id==="snapSize")snap=+el.value;
    if(!Object.hasOwn(el.dataset,"input"))return;
    attempt(()=>{
      if(el.type==="number"&&!el.checkValidity()){inspector();throw Error("数值超出允许范围")}
      const value=el.type==="number"?el.valueAsNumber:el.type==="checkbox"?el.checked:el.value;
      if(el.type==="number"&&!Number.isFinite(value)) {inspector();throw Error("请填写有效数值")}
      bindings[+el.dataset.input](value);
    });
  });
  $("#fileInput").onchange=e=>attempt(async()=>{
    const file=e.target.files[0];if(!file)return;
    e.target.value="";
    if(file.size>16*1024*1024)throw Error("文件超过 16 MiB");
    const incoming=JSON.parse(await file.text());
    if(incoming?.format!=="propstudio/1")throw Error("需要 propstudio/1 JSON 文件");
    const next=S.entries(incoming);for(const r of next)S.scene(r,{},null,0);
    doc=incoming;key=next[0].key;live=false;
    saved=JSON.stringify(doc);checkSource="";editingSource=false;sourceBuffer=null;
    viewport.materials.configure(doc,{images:{},inputs:{},aliases:{}});
    undo=[];redo=[];$("#search").value="";selectBlock(key);
    notify("已打开离线副本。外部 PNG 需用本地编辑器加载。");
  });
  $("#pngInput").onchange=e=>attempt(async()=>{
    const file=e.target.files[0];if(!file)return;
    e.target.value="";
    if(file.type!=="image/png"||file.size>4*1024*1024)throw Error("请输入不超过 4 MiB 的 PNG");
    const bitmap=await createImageBitmap(file);
    const size=bitmap.width, valid=bitmap.height===size&&size>0&&size<=1024&&(size&(size-1))===0;bitmap.close();
    if(!valid)throw Error("请选择边长为 2 的幂的方形 PNG，最大 1024 像素");
    const fileData=await new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(r.result);r.onerror=reject;r.readAsDataURL(file)});
    pngTarget(fileData);
  });

  $("#search").oninput=assets;$("#assets").onscroll=scheduleThumbs;
  const split=$("#splitter");
  split.onpointerdown=e=>split.setPointerCapture(e.pointerId);
  split.onpointermove=e=>{
    if(!split.hasPointerCapture(e.pointerId))return;
    const rect=$("#library").getBoundingClientRect();
    $(".assets").style.height=clamp((e.clientY-rect.top)/rect.height,.22,.77)*100+"%";
  };
  window.addEventListener("keydown",e=>{
    if($("#dialog").open||viewport.busy())return;
    const input=e.target.matches("input,textarea,select"),mod=e.ctrlKey||e.metaKey,k=e.key.toLowerCase();
    let f=mod&&k==="s"?actions.save:null;
    if(!input&&!editingSource)f=(mod?{s:actions.save,z:e.shiftKey?actions.redo:actions.undo,y:actions.redo,d:actions.duplicate}:
      {g:actions.grid,f:actions.focus,delete:actions.remove," ":play,home:actions.first,end:scene.clip?actions.last:null})[k];
    if(f){e.preventDefault();attempt(f)}
  });
  window.addEventListener("beforeunload",e=>{
    if(dirty()||editingSource){e.preventDefault();e.returnValue=""}
  });
  function view(){
    return {scene,mode,index,layers,grid,snap,capture,playing};
  }
  sync();
  viewport=PropView.create($("#viewport"),{
    view,textures:scheduleThumbs,angle:v=>{if(cam!==v){cam=v;headings()}},
    pick(obj,face){
      index=obj.index;side=face;tab="detail";
      tree();headings();inspector(true);viewport.request();
      const el=$(".tree.on");if(el)el.scrollIntoView({block:"nearest"});
    },
    start(){stop();dragState=snapshot()},
    change(b){
      if(!dragState)return;
      try{mutateBox(b);sync();inspector();updateStatus()}
      catch(e){restore(dragState);dragState=null;notify(e.message,true)}
    },
    commit(cancel){
      if(!dragState)return;
      if(cancel)restore(dragState);
      else{remember(dragState);refresh()}
      dragState=null;
    },
  });
  viewport.materials.configure(doc,checked);
  refresh(true);
  $(".asset.on")?.scrollIntoView({block:"nearest"});
  const raf=()=>new Promise(resolve=>requestAnimationFrame(resolve));
  window.propstudio={
    async frame(opts={}) {
      stop();
      if(opts.key)selectBlock(opts.key);
      for(const [k,v] of Object.entries(opts.state||{}))if(!row.props[k]?.includes(String(v)))throw Error("Unknown state "+k+"="+v);
      state=S.normalize(row,opts.state||{});
      if(opts.layers){
        if(!Array.isArray(opts.layers)||opts.layers.some(k=>!Object.hasOwn(layers,k)))throw Error("Unknown viewport layer");
        for(const k of Object.keys(layers))layers[k]=opts.layers.includes(k);
      }
      if(opts.clip){if(!row.d.clips?.[opts.clip])throw Error("Unknown clip");clipName=opts.clip}
      tick=opts.tick||0;
      if(!(tick>=0&&tick<=(row.d.clips?.[clipName]?.length||0)))throw Error("Tick outside selected clip");
      capture=!opts.editor;document.body.classList.toggle("capture",capture);refresh(true);
      await raf();viewport.draw();await viewport.materials.ready();await raf();viewport.draw();
      return {id:doc.namespace+":"+key,state,tick,clip:clipName,layers:{...layers},objects:scene.objects.length};
    },
    snapshot:()=>({...snapshot(),doc:clone(doc),handles:viewport.handles(),scope}),
    ready:async()=>{await raf();await viewport.materials.ready();await raf()},
  };
})();
