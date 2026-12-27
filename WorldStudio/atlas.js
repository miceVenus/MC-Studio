/* Orthographic X/Z review. The same canvas is exported with coordinates and source labels. */
(function(root){
 'use strict';
 const {clamp,hex,mix,color}=StudioCore;
 const {min,max,abs,floor,ceil,round,log10,pow,PI}=Math;
 const palette={planned:'#74dcc0',placed:'#86bfff',prediction:'#cfa6ff',spawn:'#f5cb76',issue:'#ff796c',
   unknown:'#a5b3c5',bearing:'#6ad6b2',bridge:'#8fc2ed',overhang:'#c29deb',path:'#ffe98f',door:'#83cedf'};
 const font='"Segoe UI","Microsoft YaHei UI",sans-serif',mono='Consolas,monospace';
 const nice=v=>{const y=pow(10,floor(log10(v)));return [1,2,5,10].find(i=>i*y>=v)*y;};
 const vec=a=>'['+a.map(x=>Number(x.toFixed(2))).join(', ')+']';
 function goal(world){
   const b=world.markers.boss_center?.at??Object.values(world.markers).find(m=>m.kind==='spawn')?.at;
   return b??world.origin.map((v,i)=>(v+world.maxInclusive[i])/2);
 }
 function viewport(mode,d,projection,w,h){
   const {x,z}=d.bounds;
   let cx=(x[0]+x[1]+1)/2,cz=(z[0]+z[1]+1)/2,dx=x[1]+1-x[0],dz=z[1]+1-z[0];
   if(mode==='site'){
     const p=goal(projection);
     cx=p[0]+.5;cz=p[2]+1.5;
     const list=[...projection.foundation.columns.map(v=>[v.x,0,v.z]),...projection.entrances.flatMap(e=>[e.at,e.to])];
     if(list.length){
       const bounds=(i,c,n)=>list.reduce((m,p)=>max(m,abs(p[i]+.5-c)),n)*2;
       dx=bounds(0,cx,8);dz=bounds(2,cz,8);
     }else{dx=min(48,projection.size[0]+4);dz=min(48,projection.size[2]+4);}
   }
   return {cx,cz,scale:max(.000001,min((w-(w<560?48:166))/dx,(h-145)/dz))};
 }
 function draw(canvas,state){
   const c=canvas.getContext('2d');
   const w=canvas.clientWidth,h=canvas.clientHeight;
   if(w<1||h<1)return;
   const dpi=Math.min(2,window.devicePixelRatio||1);
   if(canvas.width!==round(w*dpi)||canvas.height!==round(h*dpi)){canvas.width=round(w*dpi);canvas.height=round(h*dpi);}
   c.setTransform(dpi,0,0,dpi,0,0);
   const {data,result,mask,mode,instance,selected,pin}=state;
   const {project:d,grid:g,source}=data;
   const {projections,report}=result;
   const focus=projections[instance],narrow=w<660;
   const {cx,cz,scale:s}=state.camera??=viewport(mode,d,focus,w,h);
   const x=v=>(v-cx)*s+w/2,z=v=>(v-cz)*s+h/2+5;
   const back=(px,pz)=>[(px-w/2)/s+cx,(pz-h/2-5)/s+cz];
   const xy=(p,o=.5)=>[x(p[0]+o),z(p[2]+o)];
   const loc=(p,o=.5)=>{const [u,v]=xy(p,o);return u>5&&u<w-5&&v>43&&v<h-33;};
   const style=(k,width,dash=[])=>{c.strokeStyle=k;c.lineWidth=width;c.setLineDash(dash);};
   function rect(u,v,a,b,fill,stroke,l=1,dash=[]){
     if(fill){c.fillStyle=fill;c.fillRect(u,v,a,b);}
     if(stroke){style(stroke,l,dash);c.strokeRect(u,v,a,b);}
   }
   function box(a,b,fill,k,width,dash){
     rect(x(a[0]),z(a[2]),(b[0]+1-a[0])*s,(b[2]+1-a[2])*s,fill,k,width,dash);
   }
   function path(points,k,width=1,dash=[],fill){
     if(points.length<2)return;
     c.beginPath();for(const [i,p] of points.entries())i?c.lineTo(...p):c.moveTo(...p);
     if(fill){c.fillStyle=fill;c.fill();}
     if(k){style(k,width,dash);c.stroke();}
   }
   function dot(u,v,r,fill,k,l=1){
     c.beginPath();c.arc(u,v,r,0,2*PI);
     if(fill){c.fillStyle=fill;c.fill();}
     if(k){style(k,l);c.stroke();}
   }
   function text(label,u,v,k='#a4b7c1',size=11,align='left',family=mono,weight=400){
     c.font=weight+' '+size+'px '+family;c.fillStyle=k;c.textAlign=align;c.textBaseline='middle';
     c.fillText(label,u,v);
   }
   function label(label,u,v,k,align='left',family=font){
     c.font='500 12px '+family;
     const a=ceil(c.measureText(label).width)+18;
     const p=clamp(u-(align==='right'?a:align==='center'?a/2:0),6,w-a-6),q=clamp(v-12,49,h-63);
     c.beginPath();c.roundRect(p,q,a,24,5);c.fillStyle='#0d161ff2';c.fill();style(k+'78',1);c.stroke();
     text(label,p+9,q+12,k,12,'left',family,500);
     return [align==='right'?p+a:align==='center'?p+a/2:p,q+12];
   }
   function pinLabel(at,labelText,dx,dy,k,offset=.5){
     if(!loc(at,offset))return;
     const [u,v]=xy(at,offset),mid=[u+dx*.42,v+dy],dest=[u+dx,v+dy];
     path([[u,v],mid,dest],k,1);
     dot(u,v,3,k,'#121820',1.2);
     label(labelText,...dest,k,dx>0?'left':'right');
   }
   function cross(u,v,r,k){
     path([[u-r,v],[u+r,v]],k,1.2);path([[u,v-r],[u,v+r]],k,1.2);
   }
   c.fillStyle='#10171e';c.fillRect(0,0,w,h);
   const [x0,z0]=back(0,0),[x1,z1]=back(w,h);
   let gridStep=nice(44/s);
   if(s>12&&s<36)gridStep=2;if(s>=36)gridStep=1;
   function hatches(u,v,a,b,k){
     if(a<=0||b<=0)return;
     c.save();c.beginPath();c.rect(u,v,a,b);c.clip();
     const start=max(0,u),end=min(w,u+a),top=max(0,v),bottom=min(h,v+b);
     for(let i=start-bottom+top;i<=end;i+=9)path([[i,top],[i+bottom-top,bottom]],k,.85);
     c.restore();
   }
   const b=d.bounds;
   const world0=[b.x[0],0,b.z[0]],world1=[b.x[1],0,b.z[1]];
   const width=(b.x[1]-b.x[0]+1)*s,height=(b.z[1]-b.z[0]+1)*s;
   if(mask.bounds){
     box(world0,world1,'#14222a');
     if(mode==='world')hatches(x(world0[0]),z(world0[2]),width,height,'#2250622c');
   }
   const dataset=g??source;
   if(mask.terrain&&dataset){
     const a=dataset.size*dataset.step;
     const size=dataset.step*s;
     if(g){
       const level=goal(focus)[1]-2;
       for(let i=0;i<g.columns.length;i++){
         const px=x(g.x0+(i%g.size)*g.step),pz=z(g.z0+floor(i/g.size)*g.step);
         if(px+size<0||px>w||pz+size<0||pz>h)continue;
         const t=WorldSite.top(g,i,state.ceiling);
         const relative=(t?.y??level-8)-level;
         const low=color('#13283b'),mid=color('#265258'),high=color('#779071');
         let k=!t?'#0a141c':hex(relative<=0?mix(low,mid,clamp(1+relative/4)):mix(mid,high,clamp(relative/6)));
         if(t?.id==='minecraft:water')k='#23476e';
         const length=size>8?size-.4:max(size+.4,1);
         if(g.step===1)rect(px,pz,length,length,k,null);
         else{
           rect(px,pz,size,size,k+'52');
           if(size>=2)dot(px+s*.5,pz+s*.5,min(.34*s,3.5),k,'#aacac98f');
         }
         if(t&&size>46&&!narrow&&g.step===1)text(String(t.y),px+4,pz+10,'#ceeaed77',10);
       }
     }
     if(!g||dataset.step!==1)hatches(x(dataset.x0),z(dataset.z0),a*s,a*s,'#ffd39420');
     rect(x(dataset.x0),z(dataset.z0),a*s,a*s,null,'#92b3c278',1.1,[4,4]);
   }
   if(mask.grid){
     c.save();
     for(let n=ceil(x0/gridStep)*gridStep;n<=x1;n+=gridStep){
       const X=round(x(n))+.5;
       path([[X,0],[X,h]],n===0?'#e4a27b66':'#bcdbee16');
     }
     for(let n=ceil(z0/gridStep)*gridStep;n<=z1;n+=gridStep){
       const Z=round(z(n))+.5;
       path([[0,Z],[w,Z]],n===0?'#90baff80':'#bcdbee16');
     }
     c.restore();
   }
   if(mask.bounds){
     box(world0,world1,null,'#92b1c4',1.4,[6,4]);
     if(mode==='world'&&loc(world0,0)){
       text('X '+b.x[0]+' … '+b.x[1]+'   Z '+b.z[0]+' … '+b.z[1],x(world0[0]),z(world0[2])-11,'#bedaec',11);
     }
   }
   if(mask.predictions)for(const prediction of d.predictions??[]){
     box(prediction.origin,prediction.maxInclusive,'#cfa6ff13',palette.prediction,1.5,[4,4]);
     if(loc(prediction.origin))label('预测 · '+prediction.id,...xy(prediction.origin),palette.prediction);
   }
   for(const [i,p] of projections.entries()){
     if(!mask[p.status])continue;
     const k=palette[p.status],active=i===instance;
     box(p.origin,p.maxInclusive,mode==='world'?k+(active?'19':'0d'):null,k,active?2:1.35,p.status==='planned'?[8,3]:[]);
     if(mode==='world'&&loc(p.origin,0)){
       const u=x(p.origin[0]),v=z(p.origin[2]);
       text((p.status==='placed'?'回执':'规划')+' · '+p.instanceId.slice(0,19),u+8,v+15,k,12,'left',font,600);
       if(!narrow&&active)text(p.size.join(' × ')+'   ·   '+p.pieces.length+' NBT',u+8,v+34,'#b7cdc8');
     }
     if(!active&&mode==='site')continue;
     if(mask.footing&&s>=4){
       for(const col of p.foundation.columns){
         const shade=palette[col.role];
         const u=x(col.x),v=z(col.z);
         rect(u+.8,v+.8,max(0,s-1.6),max(0,s-1.6),shade+'29',shade+'9f',1);
         if(col.role!=='bearing'&&s>=12)hatches(u+1,v+1,s-2,s-2,shade+'60');
       }
     }
     if(mask.paths){
       for(const line of p.paths){
         const pts=line.points.map(p=>xy(p,0));
         path(pts,line.closed?'#b4f3da9e':palette.path,line.closed?1.35:2.1,line.closed?[3,4]:[]);
         if(!line.closed&&s>9){
           dot(...pts[0],3.5,palette.path);dot(...pts.at(-1),3.5,palette.path);
         }
       }
     }
     if(mask.markers&&s>=4){
       for(const e of p.entrances)box(e.at,e.to,palette.door+'1a',palette.door,1.8);
       for(const item of Object.values(p.markers)){
         const at=item.at;if(!loc(at))continue;
         const [u,v]=xy(at);
         if(item.kind==='spawn'){
           const boss=item.data?.role==='boss',r=boss?7:4;
           dot(u,v,r,boss?palette.spawn:'#c9eada','#112627',1.8);
           if(boss){dot(u,v,r+4,null,palette.spawn,1.3);cross(u,v,14,palette.spawn);}
         }else if(item.kind==='loot'){
           const a=clamp(s*.19,2,5);rect(u-a,v-a,a*2,a*2,'#af976a','#e6c788');
         }else if(item.kind==='camera'){
           path([xy(item.eye,0),xy(item.look,0)],'#abe2ffb0',1.2,[5,5]);
           path([[u-6,v+5],[u,v-5],[u+6,v+5],[u-6,v+5]],'#c8ebff',1,[],'#5ea1ce');
         }else if(item.kind==='vfx')dot(u,v,4,'#dc95ef','#1d212a');
       }
     }
   }

   if(mask.markers&&d.spawn&&loc(d.spawn)){
     const [u,v]=xy(d.spawn);dot(u,v,6,'#8ebee7','#13232b',1.5);
     pinLabel(d.spawn,'世界出生点 '+vec(d.spawn),narrow?38:95,32,'#a7cfff');
   }
   if(mask.markers&&mask[focus.status]){
     const boss=focus.markers.boss_center;
     if(boss&&loc(boss.at)){
       if(mode==='world')pinLabel(boss.at,'花心 '+vec(boss.at),narrow?28:95,-39,palette.spawn);
       else if(!narrow)pinLabel(boss.at,'花心脚底 '+vec(boss.at),120,-60,palette.spawn);
     }
     const line=focus.paths[0];
     if(line&&mode==='site'&&!narrow&&mask.paths&&loc(line.points.at(-1),0))
       pinLabel(line.points.at(-1),'路径 · '+line.arcLength.at(-1).toFixed(3)+' 格',58,-22,palette.path,0);
     if(mask.footing&&mode==='site'&&!narrow){
       const bridge=focus.foundation.zones.find(v=>v.role==='bridge');
       if(bridge&&loc(bridge.at))pinLabel(bridge.at,'设计桥洞',-132,16,palette.bridge);
     }
   }
   if(mask.issues){
     const labels=new Set();
     for(const [i,item] of report.issues.entries()){
       const p=item.world,u=x(p[0]),v=z(p[2]);
       const k=item.severity==='error'?palette.issue:'#ffb967';
       if(item.maxInclusive)box(p,item.maxInclusive,k+'55',k,2);
       if(!loc(p))continue;
       if(s>7)rect(u+1,v+1,s-2,s-2,k+'56',k,2);
       const [a,b]=xy(p),active=selected===item;
       dot(a,b,active?9:6,k,'#442a2c',1.6);
       if(active)dot(a,b,13,null,'#ffe4dc',1.4);
       if(!labels.has(item.rule)&&labels.size<(narrow?1:4)){
         const left=item.rule==='support'||item.rule==='spawn_clearance'||item.rule==='bounds';
         const dx=(left?-1:1)*(narrow?42:140);
         const dy=mode==='world'?48:item.rule==='entrance'?-34:item.rule==='support'?36:item.rule==='sight'?-36:47;
         pinLabel(p,item.title+' '+vec(p),dx,dy,k);
         labels.add(item.rule);
       }
     }
     if(selected?.severity==='unknown'){
       for(const at of selected.worlds)if(loc(at)){
         const [a,b]=xy(at);dot(a,b,7,'#1c2935',palette.unknown,1.1);
         text('?',a,b+.5,'#c5d6ea',11,'center');
       }
       pinLabel(selected.world,'待核实 '+vec(selected.world),75,-40,'#bdd0ea');
     }
   }
   if(pin&&loc(pin.at)){
     const [u,v]=xy(pin.at);
     cross(u,v,16,'#d7fcfe');dot(u,v,10,null,'#ffffff',1.5);
     pinLabel(pin.at,pin.name+' '+vec(pin.at),74,-40,'#ccf7f2');
   }
   const n=nice((narrow?42:69)/s),L=s*n;
   rect(0,h-34,w,34,'#10171ef5');
   rect(0,h-34,w,1,'#253943');
   const scaleX=20,scaleY=h-17;
   path([[scaleX,scaleY-4],[scaleX,scaleY+2],[scaleX+L,scaleY+2],[scaleX+L,scaleY-4]],'#b9cfd5',1.2);
   text(n+' 格',scaleX+L+8,scaleY,'#b6c3cc',11,'left',font);
   const facts={synthetic:'合成样本',snapshot:'实机快照',unknown:'地形未知','vanilla-base':'原版基础列'};
   const labelText=facts[report.summary.evidence]??'本地样本';
   const slice=dataset?'   Y '+dataset.minY+'…'+(state.ceiling??(dataset.maxY-1)):'';
   const note=narrow?labelText+slice:labelText+'   ·   '+d.dimension+'   ·   seed '+d.seed+'   ·   '+(dataset?'step '+dataset.step+slice:'规划坐标');
   text(note,w-16,scaleY,'#a8bdc9',11,'right',font);
   const tickStep=nice(76/s);
   if(mask.grid){
     for(let i=ceil(x0/tickStep)*tickStep;i<=x1;i+=tickStep){
       const v=x(i);if(v<34||v>w-32)continue;
       text(''+i,v,h-45,'#97aeb8',10,'center');
     }
     for(let j=ceil(z0/tickStep)*tickStep;j<=z1;j+=tickStep){
       const v=z(j);if(v<70||v>h-65)continue;
       if(narrow||v<h-192)text(''+j,9,v,'#97aeb8',10);
     }
     text('X',w-16,h-45,'#bed4d8',11,'center');text('Z',10,60,'#bed4d8',11);
   }
   if(!narrow){
     const u=w-43,v=101;
     dot(u,v,21,'#0a131bcb','#415961');text('N',u,v-32,'#d4e4ed',12,'center');
     path([[u,v-14],[u+7,v+8],[u,v+4],[u-7,v+8],[u,v-14]],'#9ae1d5',1,[],'#67b6ab');
     path([[u,v-14],[u,v+4],[u-7,v+8]],null,0,[],'#d0f6f2');
     const legend=mode==='world'?
       [[palette[focus.status],focus.status==='planned'?'规划轮廓':'回执轮廓'],[palette.spawn,'花心'],[palette.issue,'冲突格']]:
       [[palette.bearing,'承重'],[palette.bridge,'桥洞'],[palette.overhang,'悬挑'],[palette.spawn,'出生'],[palette.issue,'冲突']];
     if(!mask.footing&&mode==='site')legend.splice(0,3);
     const a=23,b=h-76;
     for(const [i,[k,t]] of legend.entries()){
       const y=b-23*(legend.length-i-1);
       rect(a,y-5,10,10,k+'68',k);text(t,a+18,y+.5,'#c2d2da',11,'left',font);
     }
   }
   return {back,xy};
 }
 root.SiteAtlas={draw,viewport,goal,vec,palette};
})(globalThis);
