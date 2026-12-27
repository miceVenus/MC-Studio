/* The editable reference generator has no dependency on Minecraft. Vanilla and other
   probes enter at prepare(), keeping measured and designed layers distinguishable. */
(function(root){
 'use strict';
 const C=typeof module!=='undefined'?require('../studio_common/core.js'):root.StudioCore;
 const Density=typeof module!=='undefined'?require('./density.js'):root.StudioDensity;
 const {check:V,hash,random,clamp,lerp,mix,color,smooth}=C;
 const {abs,floor,ceil,round,min,max,sin,pow,hypot,imul,sqrt}=Math;
 const fmt='world/1',gridFmt='studio-grid/1',reviewFmt='world-review/1';
 const fieldIds=['continent','ridge','erosion','river','cavern','islands','temperature','moisture','density'];
 const mapIds=['height','biome','surface','solid','caves','ore'];
 const biomes=['deep_sea','river','dunes','grassland','pine_forest','meadow','alpine','snowfield','sky_garden'];
 const blocks=['air','stone','soil','grass','sand','snow','granite','water','copper_ore','iron_ore','gold_ore','amethyst','slate','ice'];
 const biomeNames={deep_sea:'深海',ocean:'海洋',river:'河流',dunes:'沙丘',grassland:'草甸',pine_forest:'松林',
    meadow:'高地草甸',alpine:'高山',snowfield:'雪原',sky_garden:'浮岛林',forest:'森林',plains:'平原',
    savanna:'热带稀树草原',sparse_jungle:'稀疏丛林',beach:'沙滩',jungle:'丛林',lush_caves:'繁茂洞穴',
    birch_forest:'桦木林',old_growth_birch_forest:'原始桦木林',stony_shore:'石岸',
    lukewarm_ocean:'温水海洋',dark_forest:'黑森林',desert:'沙漠',taiga:'针叶林'};
 const biomeColors={deep_sea:'#254d75',ocean:'#376b94',river:'#4c9bb4',dunes:'#d4b178',grassland:'#8fb864',pine_forest:'#377965',
    meadow:'#a8c479',alpine:'#9c9c94',snowfield:'#d6e9f1',sky_garden:'#80b6a0',forest:'#498a4e',plains:'#9bbc68',
    savanna:'#cabb72',sparse_jungle:'#82aa48',beach:'#e6cf8c',jungle:'#5e9c48',lush_caves:'#c481b6',
    birch_forest:'#75af92',old_growth_birch_forest:'#60a388',stony_shore:'#778d94',lukewarm_ocean:'#4386a5',
    dark_forest:'#315e3a',desert:'#e4be78',taiga:'#377569'};
 const blockColors={air:'#10181f',stone:'#696d77',soil:'#795847',dirt:'#795847',grass:'#82a855',grass_block:'#82a855',
   sand:'#e5ce9e',snow:'#dceef6',granite:'#af7968',water:'#3d8dab',lava:'#ff6429',copper_ore:'#f58c55',
   iron_ore:'#cec8b5',gold_ore:'#f6c153',amethyst:'#c38bed',slate:'#434952',deepslate:'#3d4148',
   ice:'#7dc8ff',netherrack:'#8e4446',end_stone:'#d0c392',tuff:'#626b61'};
 const layerNames={height:'地形高度',biome:'群系分布',surface:'地表方块',solid:'实体顶面',caves:'地下空腔',ore:'矿物分布',hazard:'生物生成潜力',
    continent:'大陆轮廓',ridge:'山脊',erosion:'侵蚀',river:'河道切割',islands:'浮岛分布',cavern:'洞穴强度',density:'最终密度',
    temperature:'温度',moisture:'湿润度'};
 const short=s=>s.slice(s.lastIndexOf(':')+1);
 function fallback(name){
   let x=hash(name);
   return [0,8,16].map(b=>.32+((x>>>b)&255)/524);
 }
 const biomeRGB=name=>biomeColors[short(name)]?color(biomeColors[short(name)]):fallback(name);
 function blockRGB(name){
   let k=short(name);
   if(blockColors[k])return color(blockColors[k]);
   k=k.replace(/^deepslate_/,'');
   return blockColors[k]?color(blockColors[k]):k.endsWith('_ore')?[.96,.69,.35]:fallback(name);
 }
 function validate(d){
   V.object(d,'format id name seed bounds terrain structures spawn siting environment checks camera view volume','world');
   V.choice(d.siting,['dry','fit'],'siting');
   V.choice(d.format,[fmt],'format');V.resource(d.id);V.text(d.name,'name');V.seed(d.seed);V.camera(d.camera);
   const b=d.bounds,t=d.terrain,e=d.environment,c=d.checks;
   V.object(b,'center size step','bounds');V.vec(b.center,'bounds.center',-29e6,29e6,2,true);
   V.number(b.size,'bounds.size',16,384,true);V.number(b.step,'bounds.step',1,2048,true);
   V.vec(d.spawn,'spawn',-3e7,3e7,2,true);
   V.object(t,'base sea relief scale erosion river caves islands trees','terrain');
   for(const [k,a,b] of [['base',0,148],['sea',-15,168],['relief',0,160],['scale',8,100000],
     ['river',0,50],['erosion',0,1],['caves',0,1],['islands',0,1],['trees',0,1]])V.number(t[k],'terrain.'+k,a,b,k==='sea');
   V.object(e,'sky fog water near far brightness stars time cloudHeight clouds celestial weather particles','environment');
   for(const k of ['fog','sky','water'])V.color(e[k],'environment.'+k);
   for(const [k,a,b] of [['near',0,3e6],['far',e.near+.01,5e6],['brightness',.05,3],['time',0,24],
     ['cloudHeight',1,500],['clouds',0,1],['stars',0,1]])V.number(e[k],'environment.'+k,a,b);
   V.choice(e.celestial,[true,false],'environment.celestial');V.choice(e.weather,['clear','rain','snow'],'environment.weather');
   V.choice(e.particles,['off','pollen','stars'],'environment.particles');
   V.object(c,'minSupport maxBurial maxStep headroom connect','checks');V.choice(c.connect,[true,false],'checks.connect');
   for(const k of ['minSupport','maxBurial'])V.number(c[k],'checks.'+k,0,1);
   V.number(c.maxStep,'checks.maxStep',0,32,true);V.number(c.headroom,'checks.headroom',1,10,true);
   V.ok(Array.isArray(d.structures)&&d.structures.length<=32,'structures','结构集最多 32 种');
   const ids=new Set();
   for(const [i,s] of d.structures.entries()){
     const p='structures['+i+']';
     V.object(s,'id name count tries height radius',p);V.id(s.id,p+'.id');
     V.ok(!ids.has(s.id),p+'.id','重复的结构标识');ids.add(s.id);V.text(s.name,p+'.name');
     V.number(s.count,p+'.count',0,40,true);V.number(s.tries,p+'.tries',s.count,2000,true);
     V.number(s.height,p+'.height',1,200,true);V.number(s.radius,p+'.radius',1,64,true);
   }
   const volume=densityGraph(d);
   const idsForView=[...fieldIds,...(volume?.names??[])];
   if(d.view!==undefined)validateView(d.view,{size:b.size,minY:-16,maxY:192,noise:Object.fromEntries(idsForView.map(k=>[k,[]]))},false);
   return {id:d.id,columns:b.size*b.size,width:b.size*b.step,source:'reference',warnings:b.step>1?['间隔超过一格，通路和地基检查为抽样结果']:[]};
 }
 function validateView(input,g,imported){
   const defaults={mode:'terrain',primary:'natural',overlay:'',amount:.42,shade:false,contours:false,structures:!imported,pins:false,reach:false,
     trees:!imported,focus:null,cut:1,cap:g.maxY-1,vertical:1,axis:'x',slice:floor(g.size/2),zoom:1,pan:[0,0]};
   V.object(input,Object.keys(defaults).join(' '),'view');
   const v={...defaults,...input},available=layers({g,imported});
   V.choice(v.mode,['terrain','map','slice','noise'],'view.mode');
   V.choice(v.primary,['natural',...available],'view.primary');
   V.choice(v.overlay,['',...available],'view.overlay');V.choice(v.axis,['x','z'],'view.axis');
   for(const [k,low,high] of [['cut',.01,1],['amount',0,1],['zoom',.4,20],['vertical',.1,4]])V.number(v[k],'view.'+k,low,high);
   V.vec(v.pan,'view.pan',-1000000,1000000,2);
   V.number(v.slice,'view.slice',0,g.size-1,true);V.number(v.cap,'view.cap',g.minY,g.maxY-1,true);
   if(v.focus!==null)V.number(v.focus,'view.focus',0,g.size*g.size-1,true);
   for(const k of ['shade','contours','structures','pins','reach','trees'])V.choice(v[k],[false,true],'view.'+k);
   if(imported)for(const k of ['structures','reach','trees'])V.ok(!v[k],'view.'+k,'此采样没有结构、道路或植被数据');
   return v;
 }
 function makeReview(g,base){
   validateGrid(g);
   const scene=structuredClone(base),span=g.size*g.step,mid=floor(g.size/2);
   const nether=g.dimension==='minecraft:the_nether',end=g.dimension==='minecraft:the_end';
   scene.name=(g.source==='vanilla-1.21.1-base'?'原版采样':'方块列采样')+' · '+short(g.dimension).slice(0,68);
   scene.id=g.dimension;scene.seed=g.seed;
   scene.bounds={size:clamp(g.size,16,384),step:min(2048,g.step),center:pos(g,mid*g.size+mid).map(v=>clamp(v,-29e6,29e6))};
   scene.spawn=scene.bounds.center;scene.structures=[];delete scene.view;
   scene.camera={yaw:23,pitch:nether?20:32,fov:44,distance:max(span*(end?.86:1.15),24),target:[0,nether?60:end?46:g.sea,0]};
   const env=scene.environment;
   Object.assign(env,{near:.76*span,far:max(80,2.1*span),particles:'off'});
   if(nether)Object.assign(env,{sky:'#361726',fog:'#cc633c',stars:0,clouds:0,celestial:false});
   if(end)Object.assign(env,{sky:'#151231',fog:'#685283',stars:1,clouds:0,celestial:false,time:20,brightness:2});
   const view=validateView({primary:(nether||end)?'natural':'biome',vertical:nether||end?1:clamp(span/320,.5,3),
     cut:nether?.54:1,cap:nether?clamp(100,g.minY,g.maxY-1):g.maxY-1},g,true);
   return {format:reviewFmt,scene,grid:g,view};
 }
 function validateReview(data){
   V.object(data,'format scene grid view','review');
   V.choice(data.format,[reviewFmt],'format');
   const meta=validateGrid(data.grid),d=data.scene;
   validate(d);
   V.ok(d.id===data.grid.dimension&&String(d.seed)===String(data.grid.seed),'grid','工程与采样的维度或种子不一致');
   V.ok(!Object.hasOwn(d,'view'),'scene.view','采样工程的视图位于顶层 view');
   validateView(data.view,data.grid,true);
   return {...meta,format:reviewFmt};
 }
 function densityGraph(d){
   return Density.compile(d.volume,fieldIds,blocks,['constructor','prototype','natural','hazard',...mapIds],noise2,d.bounds.size);
 }
 function noise2(s,x,z){
   function lattice(x,z){
     let v=s^imul(x,0x1f123bb5)^imul(z,0x5f356495);
     v=imul(v^(v>>>16),0x45d9f3b);v=imul(v^(v>>>16),0x45d9f3b);
     return ((v^(v>>>16))>>>0)/2147483648-1;
   }
   const i=floor(x),j=floor(z),a=smooth(x-i),b=smooth(z-j);
   return lerp(lerp(lattice(i,j),lattice(i+1,j),a),lerp(lattice(i,j+1),lattice(i+1,j+1),a),b);
 }
 function sampleColumn(t,seed,x,z){
   const a=x/t.scale,b=z/t.scale;
   const n=(salt,f)=>noise2(seed+salt,a*f+31.39,b*f-88.17);
   const detail=n(611,11)*.075+n(922,24)*.032+n(1001,55)*.019;
   const continent=n(33,1.1)*.76+n(2,2.75)*.35;
   const temp=n(354,1.3),moisture=n(44,1.91);
   const erosion=clamp(.51+n(92,2.39)*.56);
   const ridge=pow(1-abs(n(17,2.13)*.82+n(333,5)*.21+n(35,12)*.052),2.86);
   const path=abs(n(63,1.32)+.26*n(65,3.07)+.066*n(18,9));
   const river=t.river===0?0:1-smooth((path-.018)/(.061+t.river*.0085));
   const peak=clamp(t.base+t.relief*(continent*.76+ridge*(.94-erosion*t.erosion)+detail),-10,173);
   const bed=min(peak,max(-12,t.sea-t.river*(.41+detail)));
   const y=round(lerp(peak,bed,river));
   const islands=t.islands===0?0:clamp((n(131,2.3)+.27*n(125,5.7)-.87+t.islands*.86)*2.1);
   const sky=round(119+n(215,1.3)*18+n(63,4)*4+islands*5);
   const isle=islands>.02&&sky-islands*26>y+6;
   const biome=isle?8:y<t.sea-7?0:y<t.sea?1:y>=t.sea+49?7:y>t.sea+31?6:
     temp>.39&&moisture<.15?2:moisture>.13?4:y>t.sea+14?5:3;
   const top=y<=t.sea+1||biome===2?4:biome===7?5:biome===6?1:3;
   const runs=[];
   let at=-17;
   function span(to,index){
     to=round(to);
     if(to<=at)return;
     if(runs[runs.length-1]===index)runs[runs.length-2]=to;else runs.push(to,index);
     at=to;
   }
   const veins=n(838,11.2);
   const cave1=n(72,5.3)+n(19,12)*.24;
   const cave2=n(81,2.88)+n(15,9.4)*.34;
   let caveMask=0;
   span(min(y-6,-10),12);
   for(let layer=0;layer<4;layer++){
     const center=round(-2+layer*21+noise2(seed+99+layer,a*4,b*4)*6);
     const raw=layer%2===0?cave1:cave2;
     const thick=max(0,round((t.caves-abs(raw+.09*layer)-.16)*[9,14,12,20][layer]));
     if(center>y-5)break;
     const ore=(veins+sin(layer*7.1)*.17)>.62;
     const rock=layer===0?12:layer===2?6:1;
     const base=min(y-4,center-thick);
     if(ore){span(base-2,rock);span(base,layer===0?10:layer===1?9:8);}
     else span(base,rock);
     if(thick>0){
       caveMask=max(caveMask,thick/17);
       span(min(y-3,center+thick),0);
       if(veins<-.52)span(min(y-2,center+thick+2),11);
     }
   }
   span(y-3,1);span(y-1,top===3?2:1);span(y,top);
   span(t.sea,7);
   if(isle){span(sky-4-round(islands*20),0);span(sky-3,12);span(sky-1,2);span(sky,3);}
   span(191,0);
   const density=Density.densityAt(runs,t.sea);
   return {runs,biome,land:y,noise:[continent,ridge,erosion,river,caveMask,isle?islands:0,temp,moisture,density]};
 }
 function generate(d){
   validate(d);
   const t=d.terrain,b=d.bounds,n=b.size,s=b.step,seed=hash(d.seed),x0=b.center[0]-floor(n/2)*s,z0=b.center[1]-floor(n/2)*s;
   const volume=densityGraph(d);
   const names=[...fieldIds,...(volume?.names??[])];
   const g={format:gridFmt,source:'reference',seed:String(d.seed),dimension:d.id,size:n,step:s,x0,z0,minY:-16,maxY:192,
     sea:t.sea,noiseY:d.volume?.sampleY??t.sea,biomes:biomes.map(s=>'lab:'+s),blocks:blocks.map(s=>'lab:'+s),
     biome:new Array(n*n),noise:Object.fromEntries(names.map(s=>[s,new Array(n*n)])),columns:new Array(n*n)};
   const densityIndex=fieldIds.indexOf('density');
   const arrays=Object.values(g.noise);let storage=0;
   for(let z=0,i=0;z<n;z++)for(let x=0;x<n;x++,i++){
     const v=sampleColumn(t,seed,x0+x*s,z0+z*s);
     if(volume){
       volume.apply(v,seed,x0+x*s,z0+z*s,t.sea);
       v.noise[densityIndex]=Density.densityAt(v.runs,g.noiseY);
     }
     storage+=v.runs.length;
     V.ok(storage<=6400000,'bounds.size','列数据过大，请减小范围或垂直细节');
     g.biome[i]=v.biome;g.columns[i]=v.runs;
     for(let j=0;j<arrays.length;j++)arrays[j][i]=round(v.noise[j]*10000);
   }
   return g;
 }
 function validateGrid(g){
   V.object(g,'format source dimension seed size step x0 z0 minY maxY sea noiseY biomes blocks biome columns noise','grid');
   V.choice(g.format,[gridFmt],'format');V.choice(g.source,['reference','vanilla-1.21.1-base','external'],'source');
   V.resource(g.dimension);V.ok(typeof g.seed==='string','seed','地形列使用十进制种子字符串');V.seed(g.seed);
   V.number(g.size,'size',4,512,true);V.number(g.step,'step',1,4096,true);
   for(const k of ['x0','z0'])V.number(g[k],k,-3e7,3e7,true);
   V.number(g.minY,'minY',-8192,8191,true);V.number(g.maxY,'maxY',g.minY+1,8192,true);
   for(const k of ['sea','noiseY'])V.number(g[k],k,-8192,8192,true);
   for(const k of ['biomes','blocks']){
     V.ok(Array.isArray(g[k])&&g[k].length>0&&g[k].length<=4096,k,'无效调色板');
     g[k].forEach((name,i)=>V.resource(name,k+'['+i+']'));
   }
   const N=g.size*g.size;
   V.ok(Array.isArray(g.columns)&&g.columns.length===N&&Array.isArray(g.biome)&&g.biome.length===N,'grid','列数或群系数量错误');
   let total=0;
   for(let i=0;i<N;i++){
     V.number(g.biome[i],'biome',0,g.biomes.length-1,true);
     const r=g.columns[i];
     V.ok(Array.isArray(r)&&r.length>=2&&r.length%2===0&&r[r.length-2]===g.maxY-1,'columns['+i+']','方块列必须覆盖完整高度');
     total+=r.length;
     V.ok(total<=6400000,'grid','样本过大，建议分区');
     for(let j=0;j<r.length;j+=2){
       V.number(r[j],'top',j>0?r[j-2]+1:g.minY,g.maxY-1,true);
       V.number(r[j+1],'block',0,g.blocks.length-1,true);
     }
   }
   V.ok(C.obj(g.noise)&&Object.keys(g.noise).length<=32,'noise','噪声图层过多');
   for(const [key,v] of Object.entries(g.noise)){
     V.id(key,'noise');V.ok(!['constructor','prototype','natural','hazard',...mapIds].includes(key),'noise','保留字段名');
     V.ok(Array.isArray(v)&&v.length===N,key,'噪声数量错误');
     for(const val of v)V.number(val,key,-2147483648,2147483647,true);
   }
   return {source:g.source,columns:N,dimension:g.dimension};
 }
 function blockAt(g,index,y){
   if(index<0||index>=g.columns.length||y<g.minY||y>=g.maxY)return -1;
   const r=g.columns[index];
   for(let i=0;i<r.length;i+=2)if(y<=r[i])return r[i+1];
   return -1;
 }
 function cell(g,x,z){
   const a=round((x-g.x0)/g.step),b=round((z-g.z0)/g.step);
   return a>=0&&a<g.size&&b>=0&&b<g.size?a+b*g.size:-1;
 }
 function pos(g,i){return [g.x0+i%g.size*g.step,g.z0+floor(i/g.size)*g.step];}
 function indexMaterials(g){
   return g.blocks.map(name=>{
     const s=short(name);
     return ['air','cave_air','void_air'].includes(s)?0:['lava','water'].includes(s)?1:s.endsWith('_ore')||s==='amethyst'||/^raw_.*_block$/.test(s)?3:2;
   });
 }
 function prepare(d,grid=null){
   if(grid)validateGrid(grid);
   const g=grid||generate(d),n=g.size,N=n*n;
   const layerY=Object.fromEntries(Object.keys(g.noise)
     .filter(k=>g.source!=='reference'||k==='density'||!fieldIds.includes(k)).map(k=>[k,g.noiseY]));
   const m={g,d,layerY,imported:!!grid,heights:new Int16Array(N),surface:new Int16Array(N),solidId:new Int16Array(N),
     surfaceId:new Int16Array(N),ore:new Uint16Array(N),caves:new Uint16Array(N),
     hazard:new Float32Array(N),materials:indexMaterials(g),biomeColors:g.biomes.map(biomeRGB),
     materialColors:g.blocks.map(blockRGB),counts:{},min:g.maxY,max:g.minY,structures:[],oreBlocks:{},peakCaves:0,peakOre:0};
   for(let i=0;i<N;i++){
     let y=g.minY,runs=g.columns[i],voids=0,cavities=0,land=g.minY-1,top=land,block=-1,ground=-1,ores=0;
     for(let j=0;j<runs.length;j+=2){
       const h=runs[j],k=runs[j+1],type=m.materials[k],thickness=h-y+1;
       if(type===0)voids+=thickness;
       if(type>0){block=k;top=h;}
       if(type>1){ground=k;land=h;cavities=voids;}
       if(type===3){
         ores+=thickness;
         const name=g.blocks[k];
         m.oreBlocks[name]=(m.oreBlocks[name]??0)+thickness;
       }
       y=h+1;
     }
     const name=g.biomes[g.biome[i]];
     m.counts[name]=(m.counts[name]??0)+1;
     m.heights[i]=land;m.surface[i]=top;
     m.solidId[i]=ground;m.surfaceId[i]=block;m.ore[i]=ores;m.caves[i]=cavities;
     m.peakCaves=max(m.peakCaves,cavities);m.peakOre=max(m.peakOre,ores);
     m.min=min(m.min,land);m.max=max(m.max,land);
     if(!grid)m.hazard[i]=clamp(cavities*.019+(.42*(g.biome[i]===4)+.24*(g.biome[i]===8)+.07)*(top===land));
   }
   if(!grid){
     const s=d.spawn;m.spawn=cell(g,...s);
     const reach=d.siting==='fit'&&d.checks.connect?walk(m,m.spawn):null;
     for(const rule of d.structures){
       const rng=random(hash(d.seed+'|structure|'+rule.id));let found=0;
       const pad=ceil(rule.radius/g.step)+1;
       if(2*pad>=n)continue;
       const candidates=[];
       for(let j=0;j<rule.tries&&rule.count>0;j++){
         const x=pad+floor(rng()*(n-2*pad)),z=pad+floor(rng()*(n-2*pad)),index=z*n+x;
         if(m.heights[index]!==m.surface[index]||m.surface[index]<g.minY)continue;
         const [wx,wz]=pos(g,index);
         const s={type:rule.id,name:rule.name,x:wx,z:wz,y:m.heights[index]+1,index,radius:rule.radius,height:rule.height};
         let score=0;
         if(d.siting==='fit'){
           const test=foundation(m,s);
           score=test.support-test.buried+(reach?.[index]||0)*.47;
         }
         candidates.push({s,score});
         if(d.siting==='dry'&&candidates.length===rule.count)break;
       }
       candidates.sort((a,b)=>b.score-a.score);
       for(const {s} of candidates){
         if(d.siting==='fit'&&m.structures.some(o=>abs(s.x-o.x)<=o.radius+s.radius+2&&abs(s.z-o.z)<=o.radius+s.radius+2))continue;
         s.id=s.type+'_'+(++found);m.structures.push(s);
         if(found===rule.count)break;
       }
     }
   }
   return m;
 }
 function inspect(m,x,z,y){
   const g=m.g,i=cell(g,x,z);
   V.ok(i>=0,'position','选择点超出本次取样范围');
   const r=g.columns[i],col=[];
   for(let j=0;j<r.length;j+=2)col.push({from:j?r[j-2]+1:g.minY,to:r[j],block:g.blocks[r[j+1]]});
   if(y!==undefined)V.number(y,'y',g.minY,g.maxY-1,true);
   return {position:pos(g,i),index:i,dimension:g.dimension,source:g.source,seed:g.seed,
     biome:g.biomes[g.biome[i]],biomeY:g.source==='reference'?'base-surface':g.noiseY,
     noiseY:g.noiseY,layerY:m.layerY,
     solidHeight:m.heights[i],height:m.surface[i],surface:g.blocks[m.surfaceId[i]]??null,
     ore:m.ore[i],openBelow:m.caves[i],hazard:m.imported?null:m.hazard[i],
     selected:y===undefined?undefined:{y,block:g.blocks[blockAt(g,i,y)]},
     layers:Object.fromEntries(Object.entries(g.noise).map(([k,v])=>[k,v[i]/10000])),
     structures:m.imported?null:m.structures.filter(s=>abs(s.x-x)<=s.radius&&abs(s.z-z)<=s.radius),
     column:col};
 }
 function walk(m,start){
   const {g,d}=m,n=g.size,N=n*n;
   const reach=new Uint8Array(N);
   if(start<0||m.surface[start]!==m.heights[start]||m.heights[start]<g.minY||
      m.surface[start]+d.checks.headroom>=g.maxY)return reach;
   const todo=new Int32Array(N);todo[0]=start;let tail=1;reach[start]=1;
   for(let at=0;at<tail;at++){
     const i=todo[at],x=i%n;
     for(const j of [x?i-1:-1,x<n-1?i+1:-1,i-n,i+n]){
       if(j<0||j>=N||reach[j]||abs(m.heights[j]-m.heights[i])>d.checks.maxStep||
           m.surface[j]!==m.heights[j]||m.heights[j]<g.minY||m.heights[j]+d.checks.headroom>=g.maxY)continue;
       reach[j]=1;todo[tail++]=j;
     }
   }
   return reach;
 }
 function foundation(m,s){
   const g=m.g,r=floor(s.radius/g.step);
   let supported=0,buried=0,total=0,air=0;
   for(let dz=-r;dz<=r;dz++)for(let dx=-r;dx<=r;dx++){
     const i=s.index+dz*g.size+dx;
     total++;
     if(m.materials[blockAt(g,i,s.y-1)]>=2)supported++;
     if(m.materials[blockAt(g,i,s.y)]>=2)buried++;
     if(m.heights[i]<s.y-1)air++;
   }
   return {support:supported/total,buried:buried/total,openUnder:air/total};
 }
 function analyze(m){
   const {g,d}=m;
   const N=g.size**2;
   const biome=Object.fromEntries(Object.entries(m.counts).sort((a,b)=>b[1]-a[1]).map(([k,n])=>[k,n/N]));
   const report={dimension:g.dimension,source:g.source,seed:g.seed,columns:N,step:g.step,origin:[g.x0,g.z0],end:pos(g,N-1),
     biome,range:[m.min,m.max],oreBlocks:m.oreBlocks,
     spawn:null,structures:null,meanDistance:null,failures:[],skipped:[],verdict:'unobserved'};
   if(m.imported){
     report.skipped=['spawn','structure list','structure collisions','mob simulation','traversal','chunk timings'];
     if(g.source==='vanilla-1.21.1-base')report.skipped.push('surface rules and later features');
     return report;
   }
   report.skipped=['actual chunk timings','mob simulation'];
   const c=d.checks,idx=m.spawn;
   m.reach=walk(m,idx);
   report.spawn={requested:d.spawn,sampled:idx<0?null:pos(g,idx),safe:idx>=0&&!!m.reach[idx]};
   if(!report.spawn.safe)report.failures.push({code:idx<0?'spawnOutside':'unsafeSpawn',at:d.spawn});
   const list=report.structures=[];
   for(const rule of d.structures){
     const found=m.structures.filter(s=>s.type===rule.id).length;
     if(found<rule.count)report.failures.push({code:'missing',type:rule.id,expected:rule.count,observed:found});
   }
   let sum=0,pairs=0;
   for(const s of m.structures){
     const h=s.height;
     const check={...s,...foundation(m,s),
       reachable:c.connect&&report.spawn.safe?!!m.reach[s.index]:null};
     const problem=(code,more={})=>report.failures.push({code,id:s.id,at:[s.x,s.y,s.z],...more});
     if(check.support<c.minSupport)problem('unsupported',{support:check.support});
     if(check.buried>c.maxBurial)problem('buried',{fraction:check.buried});
     if(s.y+h>g.maxY)problem('verticalOverflow');
     if(check.reachable===false)problem('unreachable');
     for(const p of list){
       const dx=abs(p.x-s.x),dz=abs(p.z-s.z);
       sum+=hypot(dx,dz);pairs++;
       if(dx<=p.radius+s.radius&&dz<=p.radius+s.radius&&p.y<s.y+h&&s.y<p.y+p.height)problem('overlap',{other:p.id});
     }
     list.push(check);
   }
   if(!c.connect||!report.spawn.safe)report.skipped.push('traversal');
   report.meanDistance=pairs?sum/pairs:null;
   report.verdict=report.failures.length?'review':'passed';
   report.spatialResolution=g.step===1?'block':'sampled';
   return report;
 }
 function runOne(d,seed){
   const t0=performance.now();
   const m=prepare({...d,seed});
   const t1=performance.now();
   const report=analyze(m);
   return {...report,sampleMs:+(t1-t0).toFixed(2),checkMs:+(performance.now()-t1).toFixed(2)};
 }
 function seedList(d,count){
   V.number(count,'count',1,500,true);
   return Array.from({length:count},(_,i)=>BigInt.asIntN(64,BigInt(d.seed)+BigInt(i)).toString());
 }
 function summarize(rows){
   const flags={},ratios={};
   for(const row of rows){
     for(const key of new Set(row.failures.map(a=>a.code)))flags[key]=(flags[key]||0)+1;
     for(const [k,v] of Object.entries(row.biome))ratios[k]=(ratios[k]||0)+v/rows.length;
   }
   const times=rows.map(r=>r.sampleMs).sort((a,b)=>a-b);
   return {count:rows.length,source:'reference',seedFailures:flags,meanBiome:ratios,
     spawnSafe:rows.filter(r=>r.spawn?.safe).length,passed:rows.filter(r=>r.verdict==='passed').length,
     sampleMs:{median:times[floor(times.length*.5)],p95:times[ceil(times.length*.95)-1]},
     replaySeeds:rows.filter(r=>r.verdict!=='passed').map(r=>r.seed)};
 }
 function survey(d,opts={}){
   const seeds=opts.seeds??seedList(d,opts.count??50);
   V.ok(Array.isArray(seeds)&&seeds.length>0&&seeds.length<=500,'seeds','最多 500 个种子');
   const rows=seeds.map(seed=>runOne(d,seed));
   return {summary:summarize(rows),rows};
 }
 const gradient=(palette,t)=>{
   const s=clamp(t)*(palette.length-1),i=floor(s);
   return mix(palette[i],palette[min(i+1,palette.length-1)],s-i);
 };
 const ramp=['#132d49','#27647f','#539687','#9ab069','#e5c57c','#bc7957','#eee2c3','#fffaf1'].map(color);
 const deep=['#111b31','#425694','#8d75b5','#de99a8','#ffeac3'].map(color);
 const ore=['#17242f','#145267','#1c9d91','#dfad4e','#fff8c1'].map(color);
 const hazard=['#162936','#42656d','#c1a551','#df654e','#aa2549'].map(color);
 const noiseRamp=['#182344','#2e6392','#76afba','#e1cf90','#db7649'].map(color);
 const scale=(m,k,v)=>['ridge','river','erosion','islands','cavern'].includes(k)&&!m.imported?clamp(v):clamp(.5+.5*v);
 function paint(m,i,layer){
   const g=m.g;
   if(layer==='height')return gradient(ramp,(m.heights[i]-m.min)/max(1,m.max-m.min));
   if(layer==='surface'||layer==='solid')return m.materialColors[layer==='surface'?m.surfaceId[i]:m.solidId[i]]??[.045,.061,.083];
   if(layer==='biome')return m.biomeColors[g.biome[i]];
   if(layer==='caves')return gradient(deep,m.caves[i]/max(1,m.peakCaves));
   if(layer==='ore')return gradient(ore,sqrt(m.ore[i]/max(1,m.peakOre)));
   if(layer==='hazard'&&!m.imported)return gradient(hazard,m.hazard[i]);
   if(Object.hasOwn(g.noise,layer))return gradient(noiseRamp,scale(m,layer,g.noise[layer][i]/10000));
   throw Error('未采集此图层 '+layer);
 }
 const layers=m=>[...mapIds,...(m.imported?[]:['hazard']),...Object.keys(m.g.noise)];
 const api={fmt,gridFmt,reviewFmt,validate,validateView,validateReview,makeReview,generate,validateGrid,prepare,analyze,runOne,seedList,summarize,survey,inspect,cell,pos,blockAt,
   biomeNames,biomeRGB,blockRGB,layers,layerNames,paint,short,noise2};
 if(typeof module!=='undefined')module.exports=api;else root.WorldStudio=api;
})(globalThis);
