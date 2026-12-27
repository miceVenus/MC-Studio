/* Shared site analysis. Calculations use inclusive cells and never interpolate a missing column. */
(function(root){
 'use strict';
 const node=typeof module!=='undefined';
 const C=node?require('../studio_common/core.js'):root.StudioCore;
 const G=node?require('../studio_common/geometry.js'):root.StudioGeometry;
 const E=node?require('./engine.js'):root.WorldStudio;
 const {need,eq,xyz}=G;
 const {add,sub,check:V}=C;
 const {min,max,abs,sign,floor}=Math;
 const title={
   bounds:'建筑越界',overlap:'建筑重叠',spawn_bounds:'出生点越界',spawn_inside:'出生点落入核心区',
   spawn_clearance:'出生净空',spawn_floor:'出生立足点',support:'地基支撑',relief:'支撑高差',buried:'地基埋入',
   entrance:'入口净空',approach:'入口台阶',sight:'关键视线',geometry:'几何资料',foundation:'承重区',
   terrain:'地形样本',path:'环境路径'
 };
 const uncertain={
   missing:'缺少完整样本',coarse:'粗采样不能判定逐格通行',outside:'该位置超出采样范围',
   state:'仅有方块 ID，需补方块状态与碰撞形状',base:'原版基础列未包含最终地表及结构',
   geometry:'未声明完整结构几何'
 };
 const air=new Set(['minecraft:air','minecraft:cave_air','minecraft:void_air','worldstudio:air','lab:air']);
 const unstable=/(?:stairs|slab|wall|fence|pane|door|sign|chest|campfire|plate|carpet|torch|rail|button|trapdoor|lantern|chain|ladder|scaffolding|grass|bush|sapling|flower|vine|kelp|mushroom|water|lava|powder_snow|snow|leaves)$/;
 const isAir=id=>air.has(id);
 function occupancy(id){
   if(!id)return 'outside';
   if(air.has(id))return 'air';
   if(unstable.test(id))return 'state';
   if(!/^(?:minecraft|worldstudio|lab):/.test(id))return 'state';
   if(id.startsWith('minecraft:')&&!/^minecraft:(?:stone|grass_block|dirt|coarse_dirt|sand|gravel|deepslate|tuff|clay|bedrock|obsidian|granite|andesite|diorite|netherrack|end_stone|cobblestone|prismarine|mud|soul_soil|moss_block|.*(?:_ore|_concrete|_planks|_log|_bricks|_terracotta))$/.test(id))return 'state';
   return 'solid';
 }
 function index(g,x,z){
   if(!g)return -1;
   const a=(x-g.x0)/g.step,b=(z-g.z0)/g.step;
   return Number.isInteger(a)&&Number.isInteger(b)&&a>=0&&b>=0&&a<g.size&&b<g.size?a+g.size*b:-1;
 }
 function block(g,[x,y,z]){
   const i=index(g,x,z);
   if(i<0||!Number.isSafeInteger(y))return null;
   const b=E.blockAt(g,i,y);
   return b<0?null:g.blocks[b];
 }
 function top(g,i,ceiling=g.maxY-1){
   const runs=g.columns[i];
   for(let n=runs.length-2;n>=0;n-=2){
     if((n?runs[n-2]+1:g.minY)>ceiling)continue;
     const id=g.blocks[runs[n+1]];
     if(!isAir(id))return {y:Math.min(ceiling,runs[n]),id};
   }
   return null;
 }
 function* voxels(a,b){
   const u=a.map(floor),end=b.map(floor);
   const delta=sub(b,a),inc=delta.map(sign);
   const step=delta.map(v=>v===0?Infinity:abs(1/v));
   const t=u.map((v,i)=>inc[i]===0?Infinity:((inc[i]>0?v+1:v)-a[i])/delta[i]);
   const count=sub(end,u).reduce((acc,n)=>acc+abs(n),1)+1;
   if(count>100000)throw Error('camera.look · 视线长度超出 100000 格');
   for(let i=0;i<count;i++){
     yield u.slice();
     if(u.every((v,j)=>v===end[j]))break;
     const next=min(...t);
     for(let k=0;k<3;k++)if(t[k]<=next+1e-10&&u[k]!==end[k]){
       u[k]+=inc[k];t[k]+=step[k];
     }
   }
 }
 function validateProject(d,structure){
   const file='project.json';
   eq(d.format,'world-site/1',file,'format');
   V.resource(d.id);V.resource(d.dimension,'dimension');
   need(typeof d.seed==='string',file,'seed','有符号 64 位十进制种子字符串',d.seed);
   V.seed(d.seed);
   for(const k of ['x','z']){
     const b=d.bounds?.[k];
     V.vec(b,'bounds.'+k,-30000000,30000000,2,true);
     need(b[0]<=b[1],file,'bounds.'+k,'闭区间 [最小, 最大]',b);
   }
   if(d.spawn!=null)V.vec(d.spawn,'spawn',-30000000,30000000,3,true);
   V.number(d.maxRelief??1,'maxRelief',0,256,true);
   need(Array.isArray(d.instances)&&d.instances.length>0&&d.instances.length<=128,file,'instances','1–128 座实例',d.instances?.length);
   const ids=new Set();
   for(const [i,r] of d.instances.entries()){
     const p='instances['+i+']';
     V.text(r.instanceId,p+'.instanceId',160);
     need(!ids.has(r.instanceId),file,p+'.instanceId','唯一实例 ID',r.instanceId);
     ids.add(r.instanceId);
     eq(r.structureId,structure.bundle.id,file,p+'.structureId');
     eq(r.structureRevision,structure.bundle.revision,file,p+'.structureRevision');
     G.motion(r,file,p);
     eq(r.status??'planned','planned',file,p+'.status','实机已放置状态必须来自同场次回执');
   }
   for(const r of d.predictions??[]){
     V.text(r.id,'predictions.id',160);
     need(xyz(r.origin,true)&&xyz(r.maxInclusive,true)&&r.origin.every((v,i)=>v<=r.maxInclusive[i]),file,'predictions','合法的预测包围盒',r);
   }
 }
 function matching(d,g,source,file='grid.json'){
   const actual=g??source;
   if(!actual)return;
   const hint='拒绝合并。请重新选择同一维度和种子的样本';
   for(const key of ['dimension','seed'])eq(actual[key],d[key],file,key,hint);
   if(g){
     E.validateGrid(g);
     if(g.source==='external'){
       eq(source?.format,'web-grid-source/1','source.json','format','请提供与 grid.json 匹配的实机来源文件');
       eq(source?.complete,true,'source.json','complete');
       for(const k of ['dimension','seed','source','size','step','noiseY','x0','z0','maxY','minY','sea'])
         eq(source[k],g[k],'source.json',k);
     }
   }
 }
 function checkReceipt(receipt,p,source,bundle,seed){
   const file='receipt.json';
   const request={session:source?.session,dimension:p.dimension,seed,origin:p.origin,size:p.size,
     structureId:p.structureId,revision:p.structureRevision,markerSha256:p.markerSha256,status:'placed',state:'complete',
     total:p.pieces.length,verified:p.pieces.length,placed:p.pieces.length,remaining:[],
     layoutSha256:bundle.dependencies.find(d=>d.path==='layout.json')?.sha256};
   need(!!source?.session&&source.complete,file,'session','完整实机来源',source?.session);
   for(const [key,val] of Object.entries(request))eq(receipt[key],val,file,key);
   eq([...receipt.completed].sort(),p.pieces.map(c=>c.id).sort(),file,'completed');
   for(const item of p.pieces){
     const at=receipt.coordinates.find(c=>c.id===item.id);
     eq(at?.origin,item.origin,file,'coordinates.'+item.id+'.origin');eq(at?.size,item.size,file,'coordinates.'+item.id+'.size');
   }
   for(const [name,v] of Object.entries(p.markers)){
     const m=receipt.resolved?.[name];
     eq(m?.uid,v.uid,file,'resolved.'+name+'.uid');
     eq(m?.at,v.at,file,'resolved.'+name+'.at');
     if(v.feet)eq(m?.feet,v.feet,file,'resolved.'+name+'.feet');
   }
 }
 function survey(input){
   const {project:d,structure,grid:g,source,receipts=[]}=input;
   G.check(structure);validateProject(d,structure);matching(d,g,source,g?'grid.json':'source.json');
   const summary={dimension:d.dimension,seed:d.seed,source:g?.source??source?.source??'none',
     evidence:g?.source==='external'?'snapshot':g?.source==='reference'?'synthetic':g?'vanilla-base':'unknown',
     complete:!!g,resolution:g?.step??source?.step??null,precision:g?g.step===1?'material-only':'coarse':'unknown',
     biomeY:g?.noiseY??null,session:source?.session??null,gridSha256:source?.gridSha256??input.gridSha256??null,
     samples:g?.columns.length??0,missingColumns:source?.missingColumns??null};
   const projections=d.instances.map(r=>{
     const p=G.project(structure,r,d.dimension);
     const receipt=receipts.find(c=>c.instanceId===p.instanceId);
     p.status='planned';
     if(receipt){
       checkReceipt(receipt,p,source,structure.bundle,d.seed);
       p.status='placed';p.receipt={session:receipt.session,gameTime:receipt.context?.gameTime,world:receipt.context?.world};
     }
     return p;
   });
   eq(receipts.length,projections.filter(p=>p.status==='placed').length,'receipt.json','instances');
   const issues=[],unknown=[],unknownMap=new Map(),boundary=d.bounds;
   const evidence=summary.evidence;
   const inside=(pos,p)=>pos.every((v,i)=>p.origin[i]<=v&&v<=p.maxInclusive[i]);
   const inBounds=([x,y,z])=>x>=boundary.x[0]&&x<=boundary.x[1]&&z>=boundary.z[0]&&z<=boundary.z[1];
   const record=(level,rule,p,uid,at,detail,suggestion,owner='WorldStudio',kind=evidence,extra={})=>{
     const item={severity:level,rule,title:title[rule],instanceId:p?.instanceId??null,structureId:p?.structureId??null,
       markerUid:uid,world:at,source:kind,detail,owner,suggestion,...extra};
     if(level==='unknown'){
       const key=JSON.stringify([p?.instanceId,rule,uid,detail]);
       if(!unknownMap.has(key)){unknownMap.set(key,item);unknown.push(item);item.worlds=[];}
       unknownMap.get(key).worlds.push(at);
     }else issues.push(item);
   };
   const doubt=(rule,p,uid,at,why)=>record('unknown',rule,p,uid,at,uncertain[why],
     why==='geometry'?'补导 geometry.json 或声明检查范围':why==='state'?'抽取局部 NBT 和方块状态，再复核碰撞':'对定位格及邻域补采 step=1 的完整实机列',
     why==='geometry'?'BlockStudio':'GameBridge',why==='geometry'?'structure':evidence,{reason:why});
   const precision=!g?'missing':g.step!==1?'coarse':g.source==='vanilla-1.21.1-base'?'base':null;
   const stats={instances:projections.length,pieces:0,markers:0,paths:0,bearing:0,bridge:0,overhang:0,
      supported:0,entranceColumns:0,spawnPoints:0,sightLines:0};
   function sample(at){
     const id=block(g,at),value=occupancy(id);
     return {id,value,known:value==='solid'||value==='air'};
   }
   function clearance(p,uid,at,rule,height=2){
     if(precision){doubt(rule,p,uid,at,precision);return;}
     for(let j=0;j<height;j++){
       const pos=add(at,[0,j,0]),v=sample(pos);
       if(!v.known){doubt(rule,p,uid,pos,v.value);return;}
       if(v.value==='solid'){
         record('error',rule,p,uid,pos,'净空内有 '+v.id,'清理占用格或移动标记，复测头顶与脚底','BlockStudio',evidence,{blockId:v.id});
         return;
       }
     }
   }
   function spawn(p,uid,at){
     stats.spawnPoints++;
     clearance(p,uid,at,'spawn_clearance');
     if(!p||p.status==='placed'){
       const floor=add(at,[0,-1,0]),v=sample(floor);
       if(precision||!v.known)doubt('spawn_floor',p,uid,floor,precision??v.value);
       else if(v.value==='air')record('error','spawn_floor',p,uid,floor,'脚下为空','提供稳定落脚面或移动出生点');
     }
   }
   if(d.spawn){
     if(!inBounds(d.spawn))record('error','spawn_bounds',null,'@world_spawn',d.spawn,'出生点在设计边界外','移动世界出生点','WorldStudio','design');
     spawn(null,'@world_spawn',d.spawn);
   }
   for(const [i,p] of projections.entries()){
     const a=p.origin,b=p.maxInclusive;
     stats.pieces+=p.pieces.length;stats.markers+=Object.keys(p.markers).length;stats.paths+=p.paths.length;
     if(!inBounds(a)||!inBounds(b)){
       const violation=a.slice();
       for(const [axis,k] of [[0,'x'],[2,'z']]){
         if(a[axis]<boundary[k][0])violation[axis]=a[axis];
         else if(b[axis]>boundary[k][1])violation[axis]=max(a[axis],boundary[k][1]+1);
       }
       record('error','bounds',p,null,violation,'闭区间超出世界边界','平移结构使每个占用格都落在设计边界内','WorldStudio','design');
     }
     if(d.spawn&&inside(d.spawn,p))record('error','spawn_inside',p,'@world_spawn',d.spawn,'世界出生格被核心区占用','在核心区外预留出生空间','WorldStudio','design');
     for(const q of projections.slice(0,i)){
       const lo=a.map((n,k)=>max(n,q.origin[k])),hi=b.map((n,k)=>min(n,q.maxInclusive[k]));
       if(lo.every((v,k)=>v<=hi[k]))record('error','overlap',p,null,lo,'占用范围重叠 · '+q.instanceId,'检查两座建筑的间距与尺寸','WorldStudio','design',
         {otherInstanceId:q.instanceId,maxInclusive:hi});
     }
     if(!structure.geometry)doubt('geometry',p,null,a,'geometry');
     if(!p.foundation.columns.length)doubt('foundation',p,null,a,'geometry');
     const support=[];
     for(const c of p.foundation.columns){
       stats[c.role]++;
       if(c.role!=='bearing')continue;
       const pos=[c.x,c.bottom-1,c.z],uid=c.markerUid;
       if(precision){doubt('support',p,uid,pos,precision);continue;}
       let gap=0,s=sample(pos);
       while(s.value==='air'&&gap<max(16,c.maxDrop+1)){gap++;s=sample(add(pos,[0,-gap,0]));}
       if(s.value==='solid')support.push({y:pos[1]-gap,world:pos,uid});
       if(gap>c.maxDrop)record('error','support',p,uid,pos,'承重列缺少支撑，允许落差 '+c.maxDrop+' 格',
         '填补承重空隙或调整地基，保留设计桥洞','BlockStudio',evidence,{gap,allowed:c.maxDrop});
       else if(!s.known)doubt('support',p,uid,pos,s.value);
       else stats.supported++;
       if(p.status==='planned'){
         const at=add(pos,[0,1,0]),v=sample(at);
         if(!v.known)doubt('buried',p,uid,at,v.value);
         else if(v.value==='solid')record('warning','buried',p,uid,at,'原地形已进入地基层','检查挖方范围与建筑埋深','WorldStudio');
       }
     }
     if(support.length>1){
       const low=support.reduce((m,v)=>m.y>v.y?v:m),high=support.reduce((m,v)=>m.y<v.y?v:m);
       if(high.y-low.y>(d.maxRelief??1))record('warning','relief',p,low.uid,low.world,
          '承重高差 '+(high.y-low.y)+' 格','平整承重面或改用不同高度地脚','BlockStudio',evidence,{high:high.world,relief:high.y-low.y});
     }

     for(const entry of p.entrances){
       const [x0,y,z0]=entry.at,[x1,topY,z1]=entry.to;
       for(let x=x0;x<=x1;x++)for(let z=z0;z<=z1;z++){
         const at=[x,y,z];stats.entranceColumns++;
         clearance(p,entry.uid,at,'entrance',max(2,topY-y+1));
         if(precision)continue;
         // A block below a planned threshold may be provided by the template.
         // Check unmodified approaches and existing thresholds independently.
         let depth=0,v;
         do{v=sample([x,y-depth-1,z]);depth++;}while(v.value==='air'&&depth<=entry.maxStep);
         if(!v.known)doubt('approach',p,entry.uid,at,v.value);
         else if(v.value==='air')record('warning','approach',p,entry.uid,[x,y-1,z],'门槛下方超过允许落差 '+entry.maxStep+' 格','核对入口平台或补做台阶','BlockStudio');
       }
     }
     for(const m of Object.values(p.markers)){
       if(m.kind==='spawn')spawn(p,m.uid,m.at);
       if(m.kind==='camera'){
         stats.sightLines++;
         if(precision){doubt('sight',p,m.uid,m.at,precision);continue;}
         for(const a of voxels(m.eye,m.look)){
           const v=sample(a);
           if(!v.known){doubt('sight',p,m.uid,a,v.value);continue;}
           if(v.value==='solid'){
             record('warning','sight',p,m.uid,a,'到 '+m.data.target+' 的射线遇到 '+v.id,'核对目标遮挡或调整相机眼高','BlockStudio',evidence,{target:m.data.target});
             break;
           }
         }
       }
       if(m.data?.pathUid&&!structure.geometry)doubt('path',p,m.uid,m.at,'geometry');
     }
   }
   const report={format:'world-site-report/1',id:d.id,summary,bounds:d.bounds,spawn:d.spawn??null,stats,issues,unknown,
     verdict:issues.some(v=>v.severity==='error')?'conflict':unknown.length?'unknown':issues.length?'review':'no-id-conflict',
     scope:'包含端点的占用格与已声明标记。通行检查使用方块 ID，未核对方块状态、碰撞形状及未声明区域。'};
   return {report,projections};
 }
 const api={survey,index,block,top,occupancy,voxels,matching,checkReceipt,validateProject};
 if(node)module.exports=api;else root.WorldSite=api;
})(globalThis);
