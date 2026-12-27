(() => {
"use strict";
const $ = id => document.getElementById(id);
const data = JSON.parse($("data").textContent), map = !!data.png;
const rows = map ? data.issues : data.blocks;
const labels = {floating:"悬浮组",unsupported:"支撑缺失",clearance:"净空不足",trap:"陷阱",spawner:"刷怪笼",structure_block:"结构方块",jigsaw:"拼图方块",container:"容器"};
const say = (id,text) => $(id).textContent = text;
const el = (tag,parent,text,cls) => {
  const node = document.createElement(tag);
  if(cls) node.className=cls;
  node.textContent=text; parent.append(node); return node;
};
const short = id => id.split("/").pop();
let active=null, piece=null, list=[], start=0, draw=()=>{};
const page=12;
say("title",map?"整图完整性检查":"多片结构清点");
say("project",map?data.source.id+"　·　"+data.source.size.join(" × "):data.structure+"　·　"+data.type);
say("summary",map?(data.failures?data.failures+" 项异常":"检查通过"):data.templates.length+" 份模板　·　"+data.connections.length+" 条候选连接");
say("lefttitle",map?"俯视图　X →　Z ↓":"模板与拼接方向");
say("righttitle",map?"异常样本":"交互方块");
$("kind").add(new Option("全部类型",""));
for(const [key,n] of Object.entries(data.counts)) {
  $("kind").add(new Option((labels[key]||key)+" ("+n+")",key));
  const tag=el("span",$("legend"),"","tag");
  if(map) el("i",tag,"").style.background=data.legend[key];
  el("small",tag,(labels[key]||key)+" "+n);
}
function select(row){
  active=row;
  for(const b of $("list").children)b.classList.toggle("active",b.row===row);
  const detail=row?{...row}:map?{groups:data.groups,rules:data.rules}:{unresolved:data.unresolved};
  if(!map && row){
    detail.source=data.templates.find(t=>t.id===row.template)?.source;
    if(row.kinds.includes("jigsaw"))detail.links=data.connections.filter(c=>[c.from,c.to].some(e=>e.template===row.template&&e.local.join()===row.local.join()));
  }
  say("selection",row?(map?"世界坐标　":"模板局部坐标　")+(row.world||row.local).join(", "):map?"分组与规则":"未解析项");
  say("details",JSON.stringify(detail,null,2)); $("details").scrollTop=0;
  draw();
}
function show(index){
  $("list").replaceChildren();
  start=Math.max(0,Math.floor(index/page)*page);
  for(const row of list.slice(start,start+page)){
    const type=map?row.kind:row.kinds[0];
    const b=el("button",$("list"),(labels[type]||type)+"　"+(row.world||row.local).join(", "));
    b.row=row;
    el("span",b,(map?row.rule+" · "+row.blocks+" 格":short(row.template))+"　"+row.block);
    b.onclick=()=>select(row);
  }
  say("counter",list.length?(start+1)+" – "+Math.min(start+page,list.length)+" / "+list.length:"无匹配项");
  $("prev").disabled=!start; $("next").disabled=start+page>=list.length;
  $("list").scrollTop=0;
  select(list[index]||null);
}
function filter(){
  const key=$("kind").value, text=$("search").value.trim().toLowerCase().replaceAll(" ","");
  list=rows.filter(r=>(!piece||piece===r.template)&&(!key||(map?r.kind===key:r.kinds.includes(key)))&&
    (!text||JSON.stringify(r).toLowerCase().replaceAll(" ","").includes(text)));
  say("total",list.length+" 条"); show(0);
}
$("kind").onchange=$("search").oninput=filter;
$("prev").onclick=()=>show(start-page); $("next").onclick=()=>show(start+page);
if(map){
  const [x0,,z0]=data.source.origin,[sx,,sz]=data.source.size;
  const canvas=el("canvas",$("left"),"");canvas.id="canvas";
  const ctx=canvas.getContext("2d"), img=new Image();
  img.onload=()=>{
    const k=Math.max(1,Math.ceil(960/Math.max(sx,sz)));
    canvas.width=sx*k;canvas.height=sz*k;
    canvas.style.maxWidth=(62*sx/sz)+"vh";canvas.style.margin="auto";
    draw=()=>{
      ctx.imageSmoothingEnabled=false;ctx.drawImage(img,0,0,canvas.width,canvas.height);
      if(!active)return;
      const [a,,b,c,,d]=active.bounds,[x,,z]=active.world;
      ctx.strokeStyle=data.legend[active.kind];ctx.lineWidth=2;
      ctx.strokeRect((a-x0)*k,(b-z0)*k,(c-a+1)*k,(d-b+1)*k);
      ctx.strokeStyle="#ffffff";ctx.beginPath();ctx.arc((x-x0+.5)*k,(z-z0+.5)*k,Math.max(8,k),0,2*Math.PI);ctx.stroke();
    };
    draw();
  };
  img.src=data.png;
  function coords(e){
    const b=canvas.getBoundingClientRect();
    return [Math.floor((e.clientX-b.left)*sx/b.width)+x0,Math.floor((e.clientY-b.top)*sz/b.height)+z0];
  }
  canvas.onpointermove=e=>{const [x,z]=coords(e);say("coords","X "+x+"　Z "+z)};
  canvas.onclick=e=>{
    const [x,z]=coords(e);
    let best=Infinity,match=0;
    list.forEach((row,i)=>{const d=(x-row.world[0])**2+(z-row.world[2])**2;if(d<best){best=d;match=i}});
    show(match);
  };
  say("note","十字标出每项的一个样本，点击地图定位已列出的最近样本。方框为整组范围。"+(data.truncated?"另有 "+data.truncated+" 项未列出，可缩小报告区域。":""));
  const info=el("button",$("note"),"查看分组与规则");info.onclick=()=>select(null);
}else{
  const cards=[];
  function card(id,text,hint){
    const b=el("button",$("left"),text,"card"); cards.push(b);
    if(hint)el("span",b,hint);
    b.onclick=()=>{piece=id;cards.forEach(c=>c.classList.toggle("active",c===b));filter()};
  }
  card(null,"全部模板",data.start_pool?("入口池　"+data.start_pool):"无可用入口池");
  for(const t of data.templates){
    const edges=data.connections.filter(e=>e.from.template===t.id);
    card(t.id,short(t.id)+"　·　"+t.size.join(" × "),t.id+"\n"+edges.map(e=>" → "+short(e.to.template)+" ("+e.target+")").join("　"));
  }
  say("note","按原始模板各计一次。连接仅按池与目标名匹配，未模拟生成或旋转放置。"+(data.omitted?"另有 "+data.omitted+" 条请查 JSON。":""));
  const unresolved=el("button",$("note"),"未解析项　"+data.unresolved.length);
  unresolved.onclick=()=>select(null);
}
filter();
})();
