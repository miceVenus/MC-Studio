/* BlockStudio handoff math. Coordinates in a structure are always local, in blocks.
   The result of project() is for display. It cannot be projected a second time. */
(function(root){
 'use strict';
 const C=typeof module!=='undefined'?require('./core.js'):root.StudioCore;
 const {add,mix,clamp}=C;
 const xyz=(p,integer=false)=>Array.isArray(p)&&p.length===3&&p.every(n=>Number.isFinite(n)&&Math.abs(n)<=31000000&&(!integer||Number.isInteger(n)));
 const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
 const show=x=>JSON.stringify(x??null).slice(0,140);
 function need(ok,file,path,expected,actual,hint='请按同一修订重新导出结构、标记和几何'){
   if(ok)return;
   const e=Error(file+' · '+path+' 期望 '+show(expected)+'，实际 '+show(actual)+'。'+hint);
   Object.assign(e,{file,path,expected,actual,hint});throw e;
 }
 const eq=(a,b,f,p,hint)=>need(same(a,b),f,p,b,a,hint);
 function motion(row,file='project.json',prefix='instance'){
   const h='当前只支持平移。请先在结构工程内应用变换';
   eq(row.rotation??0,0,file,prefix+'.rotation',h);
   eq(row.mirror??'none','none',file,prefix+'.mirror',h);
   need(xyz(row.origin,true),file,prefix+'.origin','XYZ 最小方块格',row.origin);
 }
 function pathCheck(path,file='geometry.json',key='paths'){
   const {points,arcLength,closed}=path;
   need(typeof path.uid==='string'&&path.uid.length>0,file,key+'.uid','非空路径 ID',path.uid);
   need(Array.isArray(points)&&points.length>=2&&points.length<=100000&&points.every(v=>xyz(v)),file,key+'.points','至少两个 XYZ 点',points);
   need(Array.isArray(arcLength)&&arcLength.length===points.length,file,key+'.arcLength','与 points 等长',arcLength?.length);
   need(typeof closed==='boolean'&&(!closed||same(points[0],points.at(-1))),file,key+'.closed','闭线包含重复终点',closed);
   let d=0;
   for(const [i,v] of points.entries()){
     if(i)d+=Math.hypot(...C.sub(v,points[i-1]));
     need(Number.isFinite(arcLength[i])&&(!i?arcLength[i]===0:arcLength[i]>arcLength[i-1])&&
       Math.abs(arcLength[i]-d)<=Math.max(.00001,d*.000001),file,key+'.arcLength['+i+']',d,arcLength[i]);
   }
   need(d>0,file,key+'.arcLength','正长度',d);
   return path;
 }
 // Binary search on accumulated distance, independent of segment tessellation.
 function along(path,d,origin=[0,0,0]){
   const {points:p,arcLength:a,closed}=path,n=p.length-1,L=a[n];
   if(!Number.isFinite(d))throw Error('distance must be finite');
   const s=closed?((d%L)+L)%L:clamp(d,0,L);
   let lo=0,hi=n;
   while(hi-lo>1){const mid=(lo+hi)>>1;if(a[mid]<=s)lo=mid;else hi=mid;}
   const factor=(s-a[lo])/(a[hi]-a[lo]);
   const r=factor===0?p[lo]:factor===1?p[hi]:mix(p[lo],p[hi],factor);
   return {position:add(origin,r),tangent:C.norm(C.sub(p[hi],p[lo])),distance:s,segment:lo};
 }
 function check(input){
   const {bundle:b,layout:l,markers:m,geometry:g}=input;
   const file='bundle.json';
   eq(b.format,'web-structure/1',file,'format');eq(b.space,'structure',file,'space');eq(b.units,'block',file,'units');
   need(xyz(b.size,true)&&b.size.every(v=>v>=1),file,'size','正整数三维尺寸',b.size);
   need(/^[a-f0-9]{64}$/.test(b.revision),file,'revision','SHA-256',b.revision);
   motion(b,file,'structure');
   C.check.resource(b.id,'bundle.json.id');
   const local=(v,f,k,fractional=false)=>{
     need(xyz(v,!fractional)&&v.every((n,i)=>n>=0&&(fractional?n<=b.size[i]:n<b.size[i])),f,k,'结构局部范围内坐标',v);
   };
   for(const [obj,f,format] of [[l,'layout.json','blockstudio.chunks/1'],[m,'markers.json','blockstudio.markers/1']]){
     eq(obj?.format,format,f,'format');eq(obj.id,b.id,f,'id');eq(obj.size,b.size,f,'size');eq(obj.origin,b.origin,f,'origin');
     motion(obj,f,'structure');
   }
   eq(l.marker_sha256,b.marker_sha256,'layout.json','marker_sha256');
   eq(m.sha256,b.marker_sha256,'markers.json','sha256');
   need(Array.isArray(l.chunks),'layout.json','chunks','NBT 分片列表',l.chunks);
   const pieces=new Set();
   for(const [i,item] of l.chunks.entries()){
     const p='chunks['+i+']',f='layout.json';
     need(item.id&&!pieces.has(item.id),f,p+'.id','唯一分片',item.id);pieces.add(item.id);
     local(item.offset,f,p+'.offset');eq(item.world,add(item.offset,b.origin),f,p+'.world');
     need(xyz(item.size,true)&&item.size.every((n,j)=>n>0&&n+item.offset[j]<=b.size[j]),f,p+'.size','未超出结构的尺寸',item.size);
   }
   const seen=new Set(),pathIds=new Set();
   const markers=Object.entries(m.markers);
   eq(markers.length,m.count,'markers.json','count');
   for(const [name,item] of markers){
     const key='markers.'+name,f='markers.json';
     need(typeof item.uid==='string'&&item.uid.length&&!seen.has(item.uid),f,key+'.uid','唯一的标记 UID',item.uid);
     seen.add(item.uid);
     local(item.at,f,key+'.at');
     if(item.to)local(item.to,f,key+'.to');
     if(item.path)item.path.forEach((p,i)=>local(p,f,key+'.path['+i+']'));
     if(item.world)eq(item.world,add(item.at,b.origin),f,key+'.world');
   }
   const f='geometry.json';
   if(g){
     eq(g.format,'web-geometry/1',f,'format');eq(g.space,'structure',f,'space');eq(g.units,'block',f,'units');
     eq(g.structureId,b.id,f,'structureId');eq(g.revision,b.revision,f,'revision');eq(g.size,b.size,f,'size');
     for(const [i,p] of (g.paths??[]).entries()){
       pathCheck(p,f,'paths['+i+']');
       need(!pathIds.has(p.uid),f,'paths['+i+'].uid','唯一的路径 UID',p.uid);
       pathIds.add(p.uid);
       p.points.forEach((v,j)=>local(v,f,'paths['+i+'].points['+j+']',true));
     }
     for(const [i,surface] of (g.surfaces??[]).entries()){
       surface.vertices.forEach((v,j)=>local(v,f,'surfaces['+i+'].vertices['+j+']',true));
       for(const t of surface.triangles)need(xyz(t,true)&&t.every(i=>i>=0&&i<surface.vertices.length),f,'surfaces['+i+'].triangles','三角面顶点索引',t);
     }
     const cols=new Set();
     for(const [i,c] of (g.foundation?.columns??[]).entries()){
       const k='foundation.columns['+i+']',v=[c.x,c.bottom,c.z];
       local(v,f,k);
       need(['bearing','bridge','overhang'].includes(c.role),f,k+'.role','bearing / bridge / overhang',c.role);
       need(seen.has(c.markerUid),f,k+'.markerUid','已声明标记',c.markerUid);
       need(Number.isInteger(c.maxDrop)&&c.maxDrop>=0&&c.maxDrop<=2048,f,k+'.maxDrop','允许落差 0–2048',c.maxDrop);
       need(!cols.has(v.join()),f,k,'唯一底面格',v);cols.add(v.join());
     }
     for(const [i,e] of (g.entrances??[]).entries()){
       const k='entrances['+i+']';
       local(e.at,f,k+'.at');local(e.to,f,k+'.to');
       need(seen.has(e.uid),f,k+'.uid','已声明入口标记',e.uid);
       need(e.at.every((v,j)=>v<=e.to[j])&&Number.isInteger(e.maxStep)&&e.maxStep>=0&&e.maxStep<=64&&
         e.to.reduce((n,v,j)=>n*(v-e.at[j]+1),1)<=262144,f,k,'有效的入口格范围及抬脚高度',e);
     }
   }
   for(const [key,item] of markers){
     if(item.kind==='camera'){
       need(seen.has(item.data?.target),'markers.json','markers.'+key+'.data.target','已声明目标 UID',item.data?.target);
       need(xyz(item.data?.eyeOffset),'markers.json','markers.'+key+'.data.eyeOffset','局部眼高偏移',item.data?.eyeOffset);
     }
     if(g&&item.data?.pathUid)need(pathIds.has(item.data.pathUid),'markers.json','markers.'+key+'.data.pathUid','几何文件内路径',item.data.pathUid);
   }
   return input;
 }
 function project(input,row,dimension){
   const {bundle:b,markers:m,geometry:g,layout}=input;
   eq(b.space,'structure','bundle.json','space');
   motion(row);
   if(row.structureId!==undefined)eq(row.structureId,b.id,'project.json','structureId');
   if(row.structureRevision!==undefined)eq(row.structureRevision,b.revision,'project.json','structureRevision');
   const {origin,instanceId}=row,move=p=>add(p,origin);
   const markers=Object.create(null),index=new Map();
   for(const [name,v] of Object.entries(m.markers)){
     const at=move(v.at),value={uid:v.uid,kind:v.kind,data:v.data,at};
     for(const key of ['group','facing','yaw','pitch'])if(v[key]!==undefined)value[key]=v[key];
     if(v.to)value.to=move(v.to);
     if(v.path)value.path=v.path.map(move);
     if(v.kind==='spawn')value.feet=add(at,[.5,0,.5]);
     if(v.kind==='camera')value.eye=add(at,v.data.eyeOffset);
     markers[name]=value;index.set(v.uid,value);
   }
   for(const v of index.values())if(v.kind==='camera')v.look=add(index.get(v.data.target).at,[.5,.5,.5]);
   const shifted=e=>({...e,at:move(e.at),to:move(e.to)});
   const foundation=g?.foundation;
   return {
     instanceId,structureId:b.id,structureRevision:b.revision,markerSha256:b.marker_sha256,dimension,
     origin:origin.slice(),size:b.size.slice(),maxInclusive:b.size.map((v,i)=>origin[i]+v-1),
     rotation:0,mirror:'none',space:'world',units:'block',markers,
     paths:(g?.paths??[]).map(p=>({...p,points:p.points.map(move)})),
     surfaces:(g?.surfaces??[]).map(p=>({...p,vertices:p.vertices.map(move)})),
     entrances:(g?.entrances??[]).map(shifted),
     foundation:{coverage:foundation?.coverage??'unknown',zones:(foundation?.zones??[]).map(shifted),
       columns:(foundation?.columns??[]).map(c=>({...c,x:c.x+origin[0],bottom:c.bottom+origin[1],z:c.z+origin[2]}))},
     pieces:layout.chunks.map(p=>({id:p.id,origin:move(p.offset),size:p.size,sha256:p.sha256}))
   };
 }
 const api={along,check,project,pathCheck,motion,need,eq,xyz};
 if(typeof module!=='undefined')module.exports=api;else root.StudioGeometry=api;
})(globalThis);
