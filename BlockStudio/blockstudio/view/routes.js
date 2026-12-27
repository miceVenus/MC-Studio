(() => {
"use strict";
const $=id=>document.getElementById(id);
const {report:R,terrain:T,preview}=JSON.parse($("scene").textContent);
$("preview").hidden=!preview;
const OLD="#ffb16e", NOW="#64e1c3", INK="#101822", MUTED="#9db1c5", WHITE="#eff6fa";
const font='system-ui, "Microsoft YaHei UI", sans-serif', mono='"Cascadia Mono", Consolas, monospace';
const palette=[[17,27,38],[31,67,91],[55,69,84],[76,92,109],[99,112,121],[44,74,73],[104,93,72]];
const fmt=n=>Number.isInteger(n)?String(n):Number(n).toFixed(2).replace(/0+$/,"").replace(/\.$/,"");
const xyz=p=>p.map(fmt).join(", ");
const clamp=(x,a,b)=>Math.max(a,Math.min(b,x));
const label=(tag,content,parent,cls)=>{const el=document.createElement(tag);el.textContent=content;if(cls)el.className=cls;parent.append(el);return el};
const press=(tag,v)=>$(tag).setAttribute("aria-pressed",String(v));
const on=tag=>$(tag).getAttribute("aria-pressed")==="true";
function decode(s){
  const p=atob(s),a=new Uint8Array(T.width*T.height);
  let n=0;
  for(let i=0;i<p.length;i+=2){const m=n+p.charCodeAt(i);a.fill(p.charCodeAt(i+1),n,m);n=m}
  return a;
}
const tops=decode(T.top),layers=T.layers.map(decode),canvas=$("map"),profile=$("profile");
let row,change,baseName,nowName,path,prior,points,selection=-1,hover=null,drag=null,view3=false;
let scale=1,dx=0,dy=0,projection=()=>[0,0],viewW=0,viewH=0,scaleFit=1,midY=0,profileState;
let mapCache=null,cachePts=[],mapPos=[],selectedKey=null;
const source=R.source,transient=!!(source.blocked.length||R.baseline?.source?.blocked.length);
$("mapid").textContent=source.id;
for(const [i,r] of R.routes.entries()){
  const choice=new Option((r.passed?(r.alerts.length?"△  ":""):"!  ")+r.title,String(i));
  $("routes").add(choice);
}
$("routes").hidden=R.routes.length<=1;
const review=R.routes.map((r,i)=>({r,i})).filter(v=>!v.r.passed||v.r.alerts.length)
  .sort((a,b)=>Number(a.r.passed)-Number(b.r.passed)||(b.r.change?.delta||0)-(a.r.change?.delta||0)||a.i-b.i).map(v=>v.i);
if(R.routes.length>1&&review.length){
  $("issues").hidden=false;
  $("issues").textContent="复查 "+review.length+" / "+R.routes.length;
  $("issues").onclick=()=>jump(review[(review.indexOf(+$("routes").value)+1)%review.length]);
}
$("slice").add(new Option("全高度","-1"));
T.levels.forEach((h,i)=>$("slice").add(new Option("Y = "+h,String(i))));
const verdict={
  same:"路径保持不变",rerouted:"步数相同，路线已改道",inconclusive:"搜索预算不足，无法判断变化",
  lost:"原路线已阻断",restored:"恢复通行",unreachable:"两次检查均不可达"
};
function alertText(e){
  const limit=e.threshold;
  return {
    detour:"比水平下限多 "+fmt(e.extra||0)+" 步，达到 "+(e.ratio||0).toFixed(2)+" 倍。"+(e.elevation?"起终点高差 "+fmt(Math.abs(e.elevation))+" 格，请结合设计意图判断。":""),
    vertical_detour:"起终点位于同一列，高差 "+fmt(Math.abs(e.elevation))+" 格。请复查竖向通行路线。",
    inconclusive:"基准路线搜索预算不足，无法判断是否超出相对阈值。",
    longer:"较对照增加 "+e.delta+" 步。",max_steps:"超出 "+limit+" 步的路线预算。",min_steps:"路线短于指定下限 "+limit+" 步。",
    max_ratio:"绕行倍数超过 "+limit+"。",max_increase:"比对照多走超过 "+limit+" 步。",max_growth_pct:"路径增幅超过 "+limit+"%。",
    disconnected:"当前通行条件下没有连接两端的路线。",budget:"搜索已到达上限，可提高预算或限定走廊。",
    invalid_start:"起点缺少支撑、净空不足或已被封闭。",invalid_goal:"终点和允许的接近范围内没有落脚点。"
  }[e.code]||e.code;
}
function selectRoute(idx){
  $("routes").value=String(idx);
  document.querySelector("aside").scrollTop=0;
  row=R.routes[idx]; change=row.change; path=row.path||[];prior=change?.before_path||[];
  points=[...path,...prior,row.start,row.goal];
  baseName=R.baseline?.source?.blocked.length?"封闭对照":"基准路线";
  nowName=source.blocked.length?"封闭测试":"当前路线";
  document.title=row.title+" · 路径回归 · BlockStudio";
  $("title").textContent=row.title;
  $("mode").textContent=(row.binding.movement==="walk"?"纯步行":"允许跳跃")+"  /  "+(row.binding.engine==="tiles"?"格点模型":"碰撞箱模型");
  $("status").className=!row.passed?"error":row.alerts.length?"warn":"";
  $("status").textContent=!row.passed?"未通过":row.alerts.length?"需复查":"已通过";
  $("total").textContent=row.reachable?row.steps:row.reason==="budget"?"未知":"不可达";
  $("unit").hidden=!row.reachable;
  $("delta").textContent=change?.percent!=null&&change.delta!==0?(change.percent>0?"+":"−")+Math.abs(change.percent).toFixed(2)+"%":"";
  $("delta").style.color=change?.percent>0?"#ff968b":NOW;
  $("explain").textContent=change?(change.delta?"比"+baseName+(change.delta>0?"多走 ":"少走 ")+Math.abs(change.delta)+" 步":verdict[change.state]):row.reachable?"水平下限 "+row.horizontal+" 步，多走 "+row.extra+" 步":"请复查起终点与中途净空";
  if(row.expected){
    $("mode").textContent+="  /  "+R.id+" · "+({open:"必须通",closed:"必须断",record:"只记录"})[row.expected];
    if(row.expected==="record")$("status").textContent="只记录";
    if(row.expected==="closed" && row.passed)$("explain").textContent="有效端点之间已按预期断开";
    if(row.expected==="closed" && row.reachable)$("explain").textContent="预期断开，仍有可达路线";
    if(row.result==="inconclusive")$("explain").textContent="达到搜索上限，连通性未确定";
    if(row.permission)$("explain").textContent+=" · 权限备注（未验证）"+row.permission;
  }
  selection=-1;
  $("slice").value="-1";
  $("bars").replaceChildren();
  let longest=Math.max(1,row.steps??0,change?.before_steps??0,row.policy.max_steps??0);
  if(change&&Math.max(change.before_steps||0,row.steps||0)>0)longest=Math.max(change.before_steps||0,row.steps||0);
  function bar(txt,val,color){
    const b=label("div","",$("bars"),"bar");
    label("span",txt,b);
    const meter=label("i","",label("div","",b));
    meter.style.width=(val??0)/longest*100+"%";meter.style.background=color;
    label("b",val??"—",b).style.color=color;
  }
  if(change)bar(baseName,change.before_steps,OLD);
  else if(row.policy.max_steps!=null)bar("预算上限",row.policy.max_steps,MUTED);
  bar(nowName,row.steps,NOW);
  $("stats").replaceChildren();
  for(const [title,value] of [["水平下限",row.horizontal],["额外步数",row.extra],["转弯次数",row.turns]]){
    let div=label("div","",$("stats"));label("small",title,div);label("strong",value??"—",div);
  }
  $("events").replaceChildren();
  for(const event of row.alerts){
    if(event.code==="longer"&&change)continue;
    label("p",alertText(event),$("events"),event.severity);
  }
  if(change?.anchors_moved)label("p","端点位置已经改变，请结合起终点位置判断差异。",$("events"));
  if(R.pending_comparisons?.includes(row.id))label("p","尚未提供对照。当前只核对绝对预算。",$("events"));
  const obstacle=change?.first_break||row.detail;
  if(obstacle){
    const why={closed:"临时封路",outside_corridor:"超出指定走廊",outside:"超出地图",obstructed:"净空不足",collision:"实体碰撞",fluid:"流体阻挡",transition:"台阶或高差不可通行",no_support:"脚下缺少支撑"};
    const block=obstacle.reason==="closed"?obstacle.support:obstacle;
    label("p",(change?.first_break?"原路线第 "+obstacle.step+" 步 · ":"")+(why[obstacle.reason]||obstacle.reason)
      +(block?.state?" · "+block.state:"")+(block?.node?" · "+block.node:""),$("events"),"error");
  }
  if(row.shortcut)label("p","候选连接段相隔 "+row.shortcut.horizontal+" 格，目前要走 "+row.shortcut.current_steps+" 步。尚未验证可建性。",$("events"));
  $("keys").replaceChildren();selectedKey=null;
  function key(name,p,color){
    if(!p)return;
    const b=label("button","",$("keys"),"point");b.title="在地图上定位";
    label("i","",b).style.color=color;label("span",name,b);label("b",xyz(p),b);
    b.onclick=()=>{
      const was=b===selectedKey;
      if(selectedKey)selectedKey.setAttribute("aria-pressed","false");
      selectedKey=was?null:b;
      if(!was){
        b.setAttribute("aria-pressed","true");
        hover={p,color,caption:name};
        const q=projection(p);
        if(q[0]<80||q[0]>viewW-80||q[1]<60||q[1]>viewH-60){dx+=viewW/2-q[0];dy+=viewH/2-q[1];mapCache=null}
      }else hover=null;
      draw();
    };
  }
  key("起点",row.start,NOW);
  key("分路",change?.diverge,OLD);key("汇合",change?.rejoin,OLD);
  key("首个阻断",change?.first_break?.feet,"#ff8882");
  if(row.shortcut){key("候选起点",row.shortcut.from,OLD);key("候选终点",row.shortcut.to,OLD)}
  key("最近可达",row.closest,MUTED);key("受阻位置",row.detail?.world,"#ff8882");
  key("目标",row.goal,NOW);
  if(path.length&&xyz(path.at(-1))!==xyz(row.goal))key("实际落脚",path.at(-1),NOW);
  const note=$("note");note.replaceChildren();
  const simulated=transient&&R.baseline?.source.revision===source.revision;
  label("strong",simulated?"同图模拟 · 临时封路":transient?"临时通行限制":change?"版本对比":"单次检查",note);
  const closure=source.blocked[0]||R.baseline?.source?.blocked[0];
  if(closure){
    label("div","封闭脚底格 ["+xyz(closure.slice(0,3))+"] 至 ["+xyz(closure.slice(3))+(source.blocked.length+(R.baseline?.source?.blocked.length||0)>1?"] 等区域。":"]。"),note);
    label("div",simulated?"两次搜索使用同一张地图，未改写原方块。":"封闭条件仅用于本次寻路。",note);
  }else{
    label("div","按四向相邻格计步。路径为离线计算结果。",note);
    if(row.policy.max_steps!=null)label("div","步数上限 "+row.policy.max_steps+" 步。",note);
  }
  $("old").hidden=!change;
  $("now").disabled=!change;
  $("old").querySelector("span").textContent=baseName;
  $("now").querySelector("span").textContent=nowName;
  press("old",true);press("now",true);
  reset();
}
function prep(can){
  const w=can.clientWidth,h=can.clientHeight,r=Math.min(2,window.devicePixelRatio||1);
  if(can.width!==Math.round(w*r)||can.height!==Math.round(h*r)){
    can.width=Math.round(w*r);can.height=Math.round(h*r);
  }
  const ctx=can.getContext("2d");ctx.setTransform(r,0,0,r,0,0);ctx.clearRect(0,0,w,h);
  return [ctx,w,h,r];
}
function extent(){
  const bounds=[Infinity,Infinity,Infinity,-Infinity,-Infinity,-Infinity];
  for(const p of points)for(let i=0;i<3;i++){bounds[i]=Math.min(bounds[i],p[i]);bounds[i+3]=Math.max(bounds[i+3],p[i])}
  return bounds;
}
function setProjection(w,h){
  const [x0,y0,z0,x1,y1,z1]=extent();
  midY=(y0+y1)*.5;
  const cx=(x1+x0)/2,cz=(z1+z0)/2;
  function local([x,y,z]){
    x-=cx;z-=cz;
    return view3?[(x-z)*.866,(x+z)*.5-(y-midY)*1.4]:[x,z];
  }
  let u=Infinity,v=Infinity,U=-Infinity,V=-Infinity;
  for(const p of points){const [x,y]=local(p);u=Math.min(u,x);U=Math.max(U,x);v=Math.min(v,y);V=Math.max(V,y)}
  scaleFit=Math.max(.000001,Math.min((w-Math.min(172,w*.4))/Math.max(U-u,14),(h-119)/Math.max(V-v,10),26))*scale;
  const a=w/2+dx-(U+u)*scaleFit/2,b=h/2+dy-(V+v)*scaleFit/2;
  projection=p=>{let [x,y]=local(p);return [a+scaleFit*x,b+scaleFit*y]};
}
function stroke(ctx,pairs,color,width=1,dash=[]){
  if(!pairs.length)return;
  ctx.beginPath();ctx.setLineDash(dash);ctx.lineWidth=width;ctx.strokeStyle=color;
  pairs.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y));ctx.stroke();ctx.setLineDash([]);
}
function disk(ctx,x,y,r,fill,edge,width=2){
  ctx.beginPath();ctx.arc(x,y,r,0,Math.PI*2);ctx.fillStyle=fill;ctx.fill();
  if(edge){ctx.lineWidth=width;ctx.strokeStyle=edge;ctx.stroke()}
}
function badge(ctx,text,x,y,color,background=INK){
  ctx.font="600 12px "+font;
  const w=ctx.measureText(text).width+20;
  x=clamp(x,6,viewW-w-6);y=clamp(y,6,viewH-30);
  ctx.beginPath();ctx.roundRect(x,y,w,24,5);ctx.fillStyle=background;ctx.fill();
  ctx.strokeStyle=color+"72";ctx.lineWidth=1;ctx.stroke();ctx.fillStyle=color;ctx.textAlign="left";ctx.fillText(text,x+10,y+16);
}
function terrain(ctx,w,h){
  ctx.fillStyle=INK;ctx.fillRect(0,0,w,h);
  const pad=scaleFit*T.step,colors=new Map(),slice=selection>=0;
  const surface=index=>{
    if(index<0||index>=tops.length)return -1;
    return selection<0?tops[index]-1:selection
  };
  for(let j=0;j<T.height;j++){
    for(let i=0;i<T.width;i++){
      const k=j*T.width+i,level=surface(k);
      if(level<0)continue;
      const x=T.x+T.step*i,z=T.z+T.step*j,y=T.levels[level];
      const [px,py]=projection([x,y,z]);
      if(px< -pad||py< -pad||py>h+pad||px>w+pad)continue;
      const cell=layers[level][k],wall=slice&&!!(cell&120),cls=wall?((cell>>3)&7)||2:cell&7;
      if(!cls)continue;
      let col=palette[cls]||palette[2];
      let light=slice?(wall?-.2:.27):clamp((y-midY)/35,-.32,.24);
      if(!slice){
        if(i&&surface(k-1)<level)light+=.14;
        if(j&&surface(k-T.width)<level)light+=.15;
        if(i<T.width-1&&surface(k+1)<level)light-=.11;
        if(j<T.height-1&&surface(k+T.width)<level)light-=.1;
      }
      const shade=Math.round((.79+light)*16);
      const code=shade*10+cls;
      if(!colors.has(code))colors.set(code,"rgb("+col.map(q=>Math.round(q*shade/16)).join(",")+")");
      ctx.fillStyle=colors.get(code);
      if(view3){
        const l=pad*.867, roof=ctx.fillStyle;
        if(!slice&&pad>2){
          for(const side of [-1,1]){
            const other=surface(side===1?(i<T.width-1?k+1:-1):(j<T.height-1?k+T.width:-1));
            const drop=Math.min(12,y-(T.levels[other]??(T.levels[0]-1)))*1.4*scaleFit;
            if(drop<=0)continue;
            ctx.fillStyle="rgb("+col.map(q=>Math.round(q*(side===1?.42:.59))).join(",")+")";
            ctx.beginPath();ctx.moveTo(px,py+pad*.5);ctx.lineTo(px+l*side,py-.3);
            ctx.lineTo(px+l*side,py+drop+.35);ctx.lineTo(px,py+pad*.5+drop+.7);ctx.closePath();ctx.fill();
          }
          ctx.fillStyle=roof;
        }
        ctx.beginPath();ctx.moveTo(px,py-pad*.51);ctx.lineTo(px+l,py);ctx.lineTo(px,py+pad*.51);ctx.lineTo(px-l,py);ctx.closePath();ctx.fill();
      }else{
        const a=Math.round(px-pad*.5),b=Math.round(py-pad*.5);
        ctx.fillRect(a,b,Math.max(1,Math.round(px+pad*.5)-a),Math.max(1,Math.round(py+pad*.5)-b));
      }
    }
  }
  const fade=ctx.createRadialGradient(w*.5,h*.5,Math.min(w,h)*.21,w*.5,h*.5,Math.hypot(w,h)*.56);
  fade.addColorStop(0,"#08121c08"); fade.addColorStop(.66,"#08121c3b");fade.addColorStop(1,"#09141fa5");
  ctx.fillStyle=fade;ctx.fillRect(0,0,w,h);
  if(!view3){
    const [ax,az]=projection([0,0,0]),g=scaleFit;
    const tick=Math.max(1,Math.pow(2,Math.round(Math.log2(85/g))));
    ctx.font="11px "+mono;ctx.fillStyle="#a2b6c9";ctx.textAlign="center";
    for(let n=Math.ceil(-ax/g/tick)*tick;n<=(w-ax)/g;n+=tick){
      const x=Math.round(ax+n*g)+.5;
      stroke(ctx,[[x,0],[x,h]],"#97b5d52b",1);
      if(x>45&&x<w-55)ctx.fillText("X "+n,x,17);
    }
    for(let n=Math.ceil(-az/g/tick)*tick;n<=(h-az)/g;n+=tick){
      const y=Math.round(az+n*g)+.5;
      stroke(ctx,[[0,y],[w,y]],"#97b5d52b",1);
      if(y>34&&y<h-44)ctx.fillText("Z "+n,26,y+4);
    }
    if(g>=10){
      for(let x=(ax-g/2)%g;x<w;x+=g)stroke(ctx,[[x,0],[x,h]],"#07111a21",.75);
      for(let y=(az-g/2)%g;y<h;y+=g)stroke(ctx,[[0,y],[w,y]],"#07111a21",.75);
    }
    const len=tick*g;
    stroke(ctx,[[19,h-21],[19,h-16],[19+len,h-16],[19+len,h-21]],"#bdcddd",1.25);
    ctx.fillStyle="#d2e1ec";ctx.fillText(tick+" 格",19+len/2,h-26);
  }
  let bx=w-32,by=h-34;
  ctx.save();ctx.translate(bx,by);ctx.rotate(view3?Math.PI/3:0);
  ctx.beginPath();ctx.moveTo(0,-12);ctx.lineTo(7,8);ctx.lineTo(0,4);ctx.lineTo(-7,8);ctx.closePath();
  ctx.fillStyle="#d7e4ed";ctx.fill();ctx.restore();
  ctx.fillStyle="#dfecf6";ctx.font="bold 12px "+mono;ctx.textAlign="center";ctx.fillText("N",bx,by-18);
}
function drawAll(ctx,w,h) {
  setProjection(w,h);terrain(ctx,w,h);
  ctx.lineJoin="round";ctx.lineCap="round";
  mapPos=[];
  const faded=selection>=0;
  function drawRoute(path,color,dashed,title) {
    if(!path.length)return;
    const pairs=path.map(projection);
    let weight=clamp(scaleFit*.67,4,6);
    ctx.save();ctx.globalAlpha=faded?.18:1;
    stroke(ctx,pairs,"#0a151edb",weight+3.75);
    stroke(ctx,pairs,color,weight,dashed?[7,6]:[]);
    ctx.restore();
    if(faded) {
      let filtered=[];
      for(let j=0;j<=pairs.length;j++){
        if(pairs[j]&&Math.abs(path[j][1]-T.levels[selection])<.52)filtered.push(pairs[j]);
        else if(filtered.length){
          stroke(ctx,filtered,"#061821",weight+3.5);
          stroke(ctx,filtered,color,weight,dashed?[6,5]:[]);
          if(filtered.length===1)disk(ctx,...filtered[0],4,color,INK,1.5);
          filtered=[];
        }
      }
    }
    pairs.forEach(([x,y],i)=>mapPos.push({x,y,p:path[i],i,color,caption:title+" · 第 "+i+" 步"}));
  }
  if(on("old"))drawRoute(prior,OLD,true,baseName);
  if(on("now"))drawRoute(path,NOW,false,nowName);
  if(row.shortcut){
    const a=projection(row.shortcut.from),b=projection(row.shortcut.to);
    stroke(ctx,[a,b],WHITE,2,[3,4]);disk(ctx,...a,4,INK,WHITE);disk(ctx,...b,4,INK,WHITE);
  }
  const regions=[...(R.baseline?.source.blocked||[]),...source.blocked];
  for(const [x,y,z,X,Y,Z] of regions){
    let ymid=(y+Y)/2;
    const b=[[x-.47,ymid,z-.47],[X+.47,ymid,z-.47],[X+.47,ymid,Z+.47],[x-.47,ymid,Z+.47],[x-.47,ymid,z-.47]];
    stroke(ctx,b.map(projection),"#ff9c88",1.6,[4,3]);ctx.fillStyle="#fa7b7136";ctx.fill();
  }
  function tag(p,content,color,up,side){
    if(!p)return;
    const [x,y]=projection(p);
    if(x<0||y<0||x>w||y>h)return;
    disk(ctx,x,y,7,INK,color,2.75);
    disk(ctx,x,y,2.4,color);
    ctx.font="600 12px "+font;
    const badgeW=ctx.measureText(content).width+20;
    let px=side==="left"?x-badgeW-14:x+14;
    if(px<9||px+badgeW>w-9)px=side==="left"?x+14:x-badgeW-14;
    let py=y+(up?-31:8);
    badge(ctx,content,px,py,color);
  }
  if(change?.diverge&&change.rejoin){
    const [a,b]=projection(change.diverge),[x,y]=projection(row.goal);
    if(Math.hypot(a-x,b-y)>52&&Math.hypot(a-projection(row.start)[0],b-projection(row.start)[1])>65){
      tag(change.diverge,"分路",OLD,true,"right");
    }
  }
  const titles=row.title.split(/\s*→\s*/);
  const p=projection(row.start),q=projection(row.goal);
  const labels=titles.length===2&&titles.every(s=>s.length>0&&s.length<=9)?titles:["起点","目标"];
  if(xyz(row.start)===xyz(row.goal))tag(row.start,"起终点",WHITE,true,"right");
  else{
    tag(row.start,labels[0],NOW,p[1]<q[1],p[0]<q[0]?"left":"right");
    tag(row.goal,labels[1],WHITE,q[1]<p[1],q[0]<p[0]?"left":"right");
  }
  if(row.detail?.world||change?.first_break?.feet){
    const q=projection(change?.first_break?.feet||row.detail.world);
    disk(ctx,...q,6,"#fb958a",INK,2);
    stroke(ctx,[[q[0]-3,q[1]-3],[q[0]+3,q[1]+3]],INK,1.6);
    stroke(ctx,[[q[0]+3,q[1]-3],[q[0]-3,q[1]+3]],INK,1.6);
  }
}
function drawChart(){
  const [ctx,w,h]=prep(profile);
  const [left,right,top,bottom]=[33,w-20,13,h-24];
  const ext=extent();
  let lo=Math.floor(ext[1]),hi=Math.ceil(ext[4]);
  if(lo===hi){lo--;hi++}
  let longest=Math.max(1,path.length-1,prior.length-1);
  const xx=i=>left+(right-left)*i/longest;
  const yy=y=>bottom-(bottom-top)*(y-lo)/(hi-lo);
  profileState={xx,yy,left,right,top,bottom,longest};
  const step=Math.max(1,Math.ceil((hi-lo)/3));
  ctx.font="11px "+mono;ctx.fillStyle=MUTED;ctx.textAlign="right";
  const ticks=new Set([lo,hi]);
  for(let t=lo+step;t<hi-step*.5;t+=step)ticks.add(t);
  for(let t of ticks){
    const y=yy(t);
    stroke(ctx,[[left,y],[right,y]],"#324152");
    ctx.fillText(t,left-8,y+4);
  }
  ctx.textAlign="center";
  let n=Math.min(longest,Math.max(2,Math.floor(w/130)));
  for(let i=0;i<=n;i++){
    const s=Math.round(i*longest/n),x=xx(s);
    ctx.fillText(s,x,h-5);
    stroke(ctx,[[x,bottom],[x,top]],"#39465770");
  }
  cachePts=[];
  function line(route,col,dash,title){
    if(!route.length)return;
    let pts=route.map((p,i)=>[xx(i),yy(p[1])]);
    ctx.save();ctx.beginPath();ctx.moveTo(left,bottom);
    for(const [a,b] of pts)ctx.lineTo(a,b);
    ctx.lineTo(pts.at(-1)[0],bottom);ctx.closePath();
    const grad=ctx.createLinearGradient(0,top,0,bottom);grad.addColorStop(0,col+"24");grad.addColorStop(1,col+"00");ctx.fillStyle=grad;ctx.fill();ctx.restore();
    stroke(ctx,pts,col,2.4,dash?[6,4]:[]);
    disk(ctx,...pts.at(-1),4,col,INK,1.3);
    pts.forEach(([x,y],i)=>cachePts.push({x,y,i,p:route[i],caption:title+" · 第 "+i+" 步",color:col}));
  }
  if(on("old"))line(prior,OLD,true,baseName);
  if(on("now"))line(path,NOW,false,nowName);
  if(hover&&hover.i!==undefined){
    const x=xx(hover.i),y=yy(hover.p[1]);
    stroke(ctx,[[x,top],[x,bottom]],"#e3eef488",1,[3,3]);
    disk(ctx,x,y,5,hover.color,WHITE,2);
  }
  $("distance").textContent=hover?.i!=null?hover.caption+"   /   Y "+fmt(hover.p[1]):
    row.reachable?"上升 "+fmt(row.rise)+" 格 · 下降 "+fmt(row.drop)+" 格":"沿路线步数";
}
function draw(){
  const [ctx,w,h,ratio]=prep(canvas);
  if(w<2||h<2)return;
  if(!mapCache||w!==viewW||h!==viewH||canvas.width!==mapCache.width){
    viewW=w;viewH=h;
    mapCache=document.createElement("canvas");mapCache.width=canvas.width;mapCache.height=canvas.height;
    const base=mapCache.getContext("2d");base.scale(ratio,ratio);drawAll(base,w,h);
  }
  ctx.drawImage(mapCache,0,0,w,h);
  if(hover){
    const [x,y]=projection(hover.p);
    disk(ctx,x,y,11,hover.color+"55",hover.color,1.3);disk(ctx,x,y,4,INK,WHITE,2);
    const tip=$("tip");
    tip.textContent=hover.caption+"\n"+xyz(hover.p);tip.hidden=false;
    let tx=x+16;
    if(x+tip.offsetWidth+20>w)tx=x-16-tip.offsetWidth;
    tip.style.left=clamp(tx,0,Math.max(0,w-tip.offsetWidth))+"px";tip.style.top=clamp(y-64,0,Math.max(0,h-tip.offsetHeight))+"px";
  }else $("tip").hidden=true;
  $("cursor").textContent=hover?"XYZ   "+xyz(hover.p):"XYZ   "+xyz(row.start)+"  →  "+xyz(row.goal);
  $("context").textContent=(selection<0?"当前地表示意":"脚底剖面 Y "+T.levels[selection])+(T.step>1?" · 间隔 "+T.step+" 格":"");
  drawChart();
}
function reset(){
  scale=1;dx=dy=0;mapCache=null;hover=null;
  if(selectedKey)selectedKey.setAttribute("aria-pressed","false");selectedKey=null;
  draw();
}
function zoom(factor,x=viewW/2,y=viewH/2){
  const prev=scale;scale=clamp(scale*factor,.17,28);factor=scale/prev;
  dx=(dx-x+viewW/2)*factor+x-viewW/2;
  dy=(dy-y+viewH/2)*factor+y-viewH/2;
  hover=null;mapCache=null;draw();
}
function nearest(pts,x,y,maximum){
  let best;
  for(const p of pts){
    const d=(p.x-x)**2+(p.y-y)**2;
    if(d<=maximum){maximum=d;best=p}
  }
  return best||null;
}
function jump(index){
  const hash=new URLSearchParams({route:R.routes[index].id}).toString();
  if(location.hash.slice(1)===hash)selectRoute(index);
  else location.hash=hash;
}
function selectHash(){
  const id=new URLSearchParams(location.hash.slice(1)).get("route");
  let index=R.routes.findIndex(v=>v.id===id);
  selectRoute(index>=0?index:review[0]??0);
}
window.addEventListener("hashchange",selectHash);
$("routes").onchange=e=>jump(+e.target.value);
$("slice").onchange=e=>{selection=+e.target.value;mapCache=null;draw()};
$("plus").onclick=()=>zoom(1.38);$("minus").onclick=()=>zoom(1/1.38);
$("fit").onclick=reset;
$("download").onclick=()=>{const a=document.createElement("a");a.download="route-"+(+$("routes").value+1)+".png";a.href=canvas.toDataURL();a.click()};
for(const key of ["old","now"]){
  $(key).onclick=()=>{
    if(!change)return;
    press(key,!on(key));
    if(!on("old")&&!on("now"))press(key==="old"?"now":"old",true);
    mapCache=null;hover=null;draw();
  };
}
for(const key of ["ortho","iso"]){
  $(key).onclick=()=>{view3=key==="iso";press("ortho",!view3);press("iso",view3);reset()};
}
canvas.ondblclick=reset;
canvas.onwheel=e=>{e.preventDefault();zoom(Math.exp(-e.deltaY*.0015),e.offsetX,e.offsetY)};
canvas.onpointerdown=e=>{drag=[e.clientX-dx,e.clientY-dy,e.clientX,e.clientY];canvas.setPointerCapture(e.pointerId)};
canvas.onpointermove=e=>{
  if(drag){
    dx=e.clientX-drag[0];dy=e.clientY-drag[1];mapCache=null;hover=null;
  }else hover=nearest(mapPos,e.offsetX,e.offsetY,Math.max(13,scaleFit*.65)**2);
  draw();
};
canvas.onpointerup=e=>{if(drag&&Math.hypot(e.clientX-drag[2],e.clientY-drag[3])<4){hover=nearest(mapPos,e.offsetX,e.offsetY,450);draw()}drag=null};
canvas.onpointercancel=()=>{drag=null};
profile.onpointermove=e=>{hover=nearest(cachePts,e.offsetX,e.offsetY,Infinity);draw()};
for(const el of [profile,canvas]){
  el.onpointerleave=()=>{if(!drag){hover=null;draw()}};
  el.onkeydown=e=>{
    if(e.key==="+"||e.key==="=")zoom(1.4);
    else if(e.key==="-")zoom(1/1.4);
    else if(e.key==="Home"||e.key==="Escape")reset();
    else if(e.key==="ArrowRight"||e.key==="ArrowLeft"){
      const use=on("now")&&path.length?path:prior;
      if(use.length){
        const i=clamp((hover?.i??-1)+(e.key==="ArrowLeft"?-1:1),0,use.length-1);
        hover={i,p:use[i],caption:"第 "+i+" 步",color:use===path?NOW:OLD};draw();
      }
    }else return;
    e.preventDefault();
  };
}
let resume;
new ResizeObserver(()=>{cancelAnimationFrame(resume);resume=requestAnimationFrame(()=>{mapCache=null;draw()})}).observe($("map").parentElement);
new ResizeObserver(()=>drawChart()).observe($("profile"));
selectHash();
document.documentElement.dataset.ready="true";
})();
