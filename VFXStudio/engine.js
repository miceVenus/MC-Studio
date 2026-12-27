/* Tick-addressable, deterministic VFX runtime. Used unchanged by Node and the online/offline viewer. */
(function(root){
 'use strict';
 const C=typeof module!=='undefined'?require('../studio_common/core.js'):root.StudioCore;
 const {color,check:V,TAU,mul,mix,sub,add,cross,norm,lerp,hash,random,smooth,clamp}=C;
 const {sin,cos,pow,max,min,abs}=Math;
 const kinds={
   particles:'shape radius height target points attract velocity spread gravity drag noise life stagger speed sprite plane frames fps',
   ribbon:'path height radius points turns length segments leaves plane',
   orb:'',
   petals:'radius height edge',
   ring:'radius thickness plane warp',
   rune:'radius thickness plane',
   column:'radius height',
   event:'event'
 };
 const shapes=['point','line','disk','ring','sphere','ball','cone','surface','custom','bezier'];
 const sprites=['square','diamond','dot','cross'];
 const axes={xz:[[1,0,0],[0,0,1],[0,1,0]],xy:[[1,0,0],[0,1,0],[0,0,1]],yz:[[0,1,0],[0,0,1],[1,0,0]]};
 const origin=[0,0,0],identity=[[1,0,0],[0,1,0],[0,0,1]];
 const defaults={particles:80,ribbon:1,orb:48,petals:9,ring:60,rune:12,column:1,event:0};
 const maxCounts={particles:10000,ribbon:48,orb:512,petals:64,ring:1000,rune:80,column:32,event:0};
 const fmt='vfx/1';
 const numParticles=t=>t.count??defaults[t.kind];
 function series(keys,x,convert=v=>v){
   if(!Array.isArray(keys))return convert(keys);
   if(x<=keys[0][0])return convert(keys[0][1]);
   for(let i=1;i<keys.length;i++){
     if(x>keys[i][0])continue;
     const a=keys[i-1],b=keys[i],t=(x-a[0])/(b[0]-a[0]);
     const l=convert(a[1]),r=convert(b[1]);
     return Array.isArray(l)?mix(l,r,t):lerp(l,r,t);
   }
   return convert(keys[keys.length-1][1]);
 }
 function curve(field,path,fn,top=1){
   if(!Array.isArray(field))return fn(field,path);
   V.ok(field.length>0&&field.length<=100,path,'曲线应有 1–100 个控制点');
   let last=-1;
   for(const [i,k] of field.entries()){
     const loc=path+'['+i+']';
     V.ok(Array.isArray(k)&&k.length===2,loc,'需要 [时间, 值]');
     V.number(k[0],loc,0,top);V.ok(k[0]>last,loc,'时间必须严格递增');last=k[0];
     fn(k[1],loc);
   }
 }
 function validate(d){
   V.object(d,'format id name duration seed camera tracks anchors','scene');
   V.choice(d.format,[fmt],'format');V.resource(d.id);V.text(d.name,'name');V.seed(d.seed);
   V.number(d.duration,'duration',1,72000,true);V.camera(d.camera);
   V.ok(Array.isArray(d.tracks)&&d.tracks.length>0&&d.tracks.length<=96,'tracks','需要 1–96 条轨道');
   V.ok(Array.isArray(d.anchors)&&d.anchors.length<=96,'anchors','锚点列表无效');
   const ids=new Set(),sockets=new Set(['root']);
   for(const [i,b] of d.anchors.entries()){
     const p='anchors['+i+']';
     V.object(b,'id position keys',p);V.id(b.id,p+'.id');
     V.ok(!sockets.has(b.id),p,'锚点重名');sockets.add(b.id);
     V.vec(b.position,p+'.position');
     if(b.keys!==undefined)curve(b.keys,p+'.keys',(v,l)=>V.vec(v,l),d.duration);
   }
   let complexity=0;
   const warnings=[];
   for(const [i,t] of d.tracks.entries()){
     const p='tracks['+i+']';
     V.choice(t?.kind,Object.keys(kinds),p+'.kind');
     const event=t.kind==='event';
     V.object(t,'name id start end kind enabled '+(event?'':'origin tail color alpha glow size bind spin count space ')+kinds[t.kind],p);
     V.id(t.id,p+'.id');V.ok(!ids.has(t.id),p+'.id','重复标识符');ids.add(t.id);
     V.text(t.name,p+'.name',60);V.number(t.start,p+'.start',0,d.duration,true);
     V.number(t.end,p+'.end',t.start+(event?0:1),d.duration,true);
     if(t.enabled!==undefined)V.choice(t.enabled,[true,false],p+'.enabled');
     if(event){V.id(t.event,p+'.event');V.ok(t.start===t.end,p,'标记事件没有持续时间');continue;}
     if(t.bind!==undefined)V.ok(sockets.has(t.bind),p+'.bind','找不到锚点');
     if(t.space!==undefined)V.choice(t.space,['local','world'],p+'.space');
     if(t.plane!==undefined)V.choice(t.plane,Object.keys(axes),p+'.plane');
     for(const key of ['velocity','target','origin'])if(t[key]!==undefined)V.vec(t[key],p+'.'+key,-2048,2048);
     for(const [key,lo,hi,isInt] of [
       ['tail',0,d.duration,true],['radius',0,2048],['height',0,4096],['turns',-100,100],['spin',-100,100],
       ['gravity',-100,100],['spread',0,100],['drag',0,20],['noise',0,50],['attract',0,1],
       ['glow',0,8],['warp',0,.08],['count',1,maxCounts[t.kind],true],['stagger',0,72000],
       ['life',.01,72000],['segments',3,512,true],['length',.001,1],['thickness',.001,32],['fps',.1,240]
     ])if(t[key]!==undefined)V.number(t[key],p+'.'+key,lo,hi,isInt);
     if(t.tail&&t.end+t.tail>d.duration)warnings.push({id:t.id,field:'tail',message:'余辉将在片尾截断'});
     if(t.color!==undefined)curve(t.color,p+'.color',V.color);
     if(t.edge!==undefined)V.color(t.edge,p+'.edge');
     for(const [key,hi] of [['size',200],['alpha',1],['speed',50]])if(t[key]!==undefined)
       curve(t[key],p+'.'+key,(v,l)=>V.number(v,l,0,hi));
     if(t.kind==='particles'){
       V.choice(t.shape??'point',shapes,p+'.shape');V.choice(t.sprite??'square',sprites,p+'.sprite');
       if(t.stagger>=t.end-t.start)warnings.push({id:t.id,field:'stagger',message:'发射时间超出轨道，部分粒子将被裁掉'});
       if(t.frames!==undefined){
         V.ok(Array.isArray(t.frames)&&t.frames.length>0&&t.frames.length<=64,p+'.frames','需要 1–64 帧像素贴图');
         for(const f of t.frames) V.ok(Array.isArray(f)&&f.length>0&&f.length<=16&&f.every(row=>
           typeof row==='string'&&row.length===f.length&&/^[.1-9a-f]+$/i.test(row)),p+'.frames','每帧为 1–16 行正方形十六进制透明度图，点号表示透明');
       }
     }
     if(t.kind==='ribbon'){
       V.choice(t.path??'helix',['helix','bezier','line','orbit','socket'],p+'.path');
       if(t.leaves!==undefined)V.choice(t.leaves,[true,false],p+'.leaves');
       if(t.path==='socket')V.ok(t.bind&&t.bind!=='root',p+'.bind','插槽轨迹需要绑定锚点');
     }
     const shape=t.shape||t.path;
     if(t.points!==undefined||['line','bezier','surface','custom'].includes(shape)){
       V.ok(Array.isArray(t.points)&&t.points.length>0&&t.points.length<=1024,p+'.points','请提供控制点');
       if(shape==='line'||shape==='bezier')V.ok(t.points.length===(shape==='line'?2:4),p+'.points','直线需要 2 点，三次贝塞尔需要 4 点');
       if(shape==='surface')V.ok(t.points.length%3===0,p+'.points','每 3 个点形成一个三角面');
       t.points.forEach((v,j)=>V.vec(v,p+'.points['+j+']',-2048,2048));
     }
     complexity+=numParticles(t)*(t.kind==='ribbon'?(t.segments??36)*2:t.kind==='petals'?64:t.frames?Math.max(...t.frames.map(f=>f.length**2)):1);
   }
   V.ok(complexity<=85000,'tracks','单帧几何预算超过 85,000 单位，请减少发射数、曲面细分或贴图分辨率');
   return {id:d.id,duration:d.duration,trackCount:d.tracks.length,estimatedUnits:complexity,warnings};
 }
 function bezier(points,s){
   const [a,b,c,d]=points;
   return mix(mix(mix(a,b,s),mix(b,c,s),s),mix(mix(b,c,s),mix(c,d,s),s),s);
 }
 function around(plane,angle,r,h=0){
   const [u,v,w]=axes[plane??'xz'];
   return add(add(mul(u,r*cos(angle)),mul(v,r*sin(angle))),mul(w,h));
 }
 function spawn(t,rng,n){
   const a=rng()*TAU,r=t.radius??1,h=t.height??r,shape=t.shape??'point';
   switch(shape){
     case 'point':return origin;
     case 'sphere':case 'ball':{
       const y=rng()*2-1,l=shape==='sphere'?1:Math.cbrt(rng());
       return around(t.plane,a,Math.sqrt(1-y*y)*r*l,y*h*l);
     }
     case 'cone':{const f=Math.cbrt(rng());return around(t.plane,a,r*Math.sqrt(rng())*f,h*f);}
     case 'disk':return around(t.plane,a,r*Math.sqrt(rng()),t.height?rng()*h:0);
     case 'ring':return around(t.plane,a,r);
     case 'bezier':return bezier(t.points,rng());
     case 'line':return mix(t.points[0],t.points[1],rng());
     case 'surface':{
       const k=3*Math.floor(rng()*t.points.length/3);
       return mix(t.points[k],mix(t.points[k+1],t.points[k+2],rng()),Math.sqrt(rng()));
     }
     case 'custom':return t.points[n%t.points.length];
   }
 }
 function positionAt(d,id,tick,external){
   if(external&&Object.hasOwn(external,id)){
     const s=typeof external[id]==='function'?external[id](tick):external[id];
     const x=Array.isArray(s)?{position:s,basis:identity}:s;
     const vector=a=>Array.isArray(a)&&a.length===3&&a.every(Number.isFinite);
     if(!vector(x?.position)||x.basis!==undefined&&(!Array.isArray(x.basis)||x.basis.length!==3||!x.basis.every(vector)))
       throw Error('anchors.'+id+' @ '+tick+' · 期望格坐标 position 和可选的三个方向 basis');
     return x;
   }
   const b=d.anchors.find(a=>a.id===id);
   return {position:b?add(b.position,b.keys?series(b.keys,tick):origin):origin,basis:identity};
 }
 function transform(point,b){
   if(!b.basis||b.basis===identity)return add(point,b.position);
   return add(b.position,add(mul(b.basis[0],point[0]),add(mul(b.basis[1],point[1]),mul(b.basis[2],point[2]))));
 }
 // For speed keyframes integrate a piecewise linear curve rather than teleporting when speed changes.
 function clock(keys,s){
   if(!Array.isArray(keys))return s*(keys??1);
   let time=0,v=keys[0][1],area=0;
   for(const [t,k] of keys){
     if(t>=s)return area+(s-time)*(v+series(keys,s))*.5;
     area+=(t-time)*(v+k)*.5;time=t;v=k;
   }
   return area+(s-time)*v;
 }
 function trackTime(t,tick){
   const duration=t.end-t.start,elapsed=tick-t.start;
   return {duration,elapsed,u:clamp(elapsed/duration),fade:elapsed<duration?1:1-smooth((elapsed-duration)/(t.tail||1))};
 }
 function particles(t,context,out){
   const {duration,elapsed,rng,fade,anchorAt}=context;
   const total=numParticles(t),stagger=t.stagger??0,life=t.life??duration;
   for(let i=0;i<total;i++){
     // Consume all random draws before skipping invisible particles, keeping indices stable on seek.
     const delay=stagger*rng(),point=spawn(t,rng,i),angle=TAU*rng();
     const direction=norm([rng()-.5,rng()-.5,rng()-.5]),speedRand=rng(),sizeRand=rng(),a=rng();
     const age=elapsed-delay,s=age/life;
     if(s<0||s>=1)continue;
     const at=t.space==='world'?t.start+delay:t.start+elapsed;
     const dt=clock(t.speed,s)*life;
     const k=(t.drag??0),travel=k>0?-Math.expm1(-k*dt)/k:dt;
     const v=add(t.velocity??origin,mul(direction,(t.spread??0)*speedRand));
     const rot=TAU*(t.spin??0)*s;
     const p=[point[0]*cos(rot)-point[2]*sin(rot),point[1],point[0]*sin(rot)+point[2]*cos(rot)];
     let pos=add(add(t.origin??origin,p),mul(v,travel));
     pos[1]+=(t.gravity??0)*(k>0?(dt-travel)/k:.5*dt*dt);
     if(t.noise)pos=add(pos,mul([sin(8*s+angle),cos(7*s+a*9),sin(11*s+angle*2)],sin(s*Math.PI)*t.noise));
     if(t.attract)pos=mix(pos,t.target??origin,smooth(s)*t.attract);
     const opacity=fade*(t.alpha===undefined?min(1,s*14,(1-s)*6):series(t.alpha,s));
     const frame=t.frames?Math.floor(age*(t.fps??10)/20)%t.frames.length:undefined;
     out.points.push({index:i,p:transform(pos,anchorAt(at)),color:series(t.color??'#a1ffcd',s,color),
       size:series(t.size??.062,s)*(.62+sizeRand*.71),alpha:opacity,sprite:t.sprite??'square',
       angle:angle+rot,glow:t.glow??.7,frame});
   }
 }
 function ribbon(t,c,o){
   const {u,origin:base,anchorAt,elapsed,duration}=c;
   const n=numParticles(t),segments=t.segments??36;
   const top=t.path==='socket'?u:smooth(u),lo=max(0,top-(t.length??1));
   for(let j=0;j<n;j++){
     const strand=[],a0=TAU*(j/n+(t.spin??0)*elapsed/duration);
     for(let k=0;k<=segments;k++){
       const f=k/segments,s=lerp(lo,top,f);
       let p;
       if(t.path==='socket'){
         p=transform(t.origin??origin,anchorAt(t.start+s*duration));
       }else{
         let q;
         if(t.path==='bezier'||t.path==='line'){
           const path=t.path==='bezier'?bezier(t.points,s):mix(t.points[0],t.points[1],s);
           q=add(path,around(t.plane,a0,n===1?0:(t.radius??.1)));
         }else{
           const radius=(t.radius??1.9)*(t.path==='orbit'?1:1.04-.51*sin(s*2.92)+.23*s);
           q=around(t.plane,a0+s*(t.turns??1)*TAU,radius,t.path==='orbit'?0:s*(t.height??4.1));
         }
         p=transform(add(t.origin??origin,q),c.anchor);
       }
       const taper=t.length?pow(max(.002,sin(f*Math.PI)),.64):.21+.79*(1-f*.85);
       strand.push({p,width:o.size*taper,k:series(t.color??'#6ae4a9',s,color)});
     }
     o.paths.push(strand);
   }
 }
 function sample(d,tick,options={}){
   V.number(tick,'tick',0,d.duration);
   const out={tick,tracks:[],events:[],particles:0};
   for(const t of d.tracks){
     if(t.enabled===false)continue;
     if(t.kind==='event'){
       if(tick===t.start)out.events.push({tick,id:t.id,event:t.event});
       continue;
     }
     if(options.mute?.includes(t.id)||(options.solo&&options.solo!==t.id))continue;
     if(tick<t.start||tick>=t.end+(t.tail??0))continue;
     const tm=trackTime(t,tick);
     let lastAt,cached;
     const anchorAt=q=>{
       if(q!==lastAt){cached=positionAt(d,t.bind??'root',q,options.anchors);lastAt=q;}
       return cached;
     };
     const anchor=anchorAt(t.space==='world'&&t.kind!=='particles'?t.start:tick);
     const ctr=transform(t.origin??origin,anchor);
     const rng=random(hash(d.seed+'|'+t.id));
     const c={...tm,origin:ctr,rng,anchor,anchorAt};
     const obj={id:t.id,kind:t.kind,origin:ctr,basis:anchor.basis||identity,progress:tm.u,
       phase:(t.spin??0)*TAU*tm.elapsed/tm.duration,fade:tm.fade,
       alpha:series(t.alpha??1,tm.u)*tm.fade,glow:t.glow??.64,
       size:series(t.size??(t.kind==='ribbon'?.1:1),tm.u),
       color:series(t.color??'#c8a8ff',tm.u,color),points:[],paths:[],count:numParticles(t)};
     if(t.kind==='particles')particles(t,c,obj);
     if(t.kind==='ribbon')ribbon(t,c,obj);
     out.particles+=obj.points.length;
     out.tracks.push(obj);
   }
   return out;
 }
 function markers(d,after,through){
   return d.tracks.filter(t=>t.enabled!==false&&t.kind==='event'&&t.start>after&&t.start<=through)
     .map(t=>({id:t.id,tick:t.start,event:t.event})).sort((a,b)=>a.tick-b.tick);
 }
 function inspect(d,tick,opts={}){
   const f=sample(d,tick,opts);
   return {tick,events:f.events,particles:f.particles,tracks:f.tracks.map(t=>{
     const pts=[...t.points.map(x=>x.p),...t.paths.flatMap(path=>path.map(x=>x.p))];
     const low=pts.length?[0,1,2].map(i=>Math.min(...pts.map(p=>p[i]))):null;
     const high=pts.length?[0,1,2].map(i=>Math.max(...pts.map(p=>p[i]))):null;
     return {id:t.id,kind:t.kind,progress:t.progress,origin:t.origin,opacity:t.alpha,
       liveParticles:t.points.length,splines:t.paths.length,sampleBounds:low?[low,high]:null,
       sample:opts.count?t.points.slice(0,opts.count):undefined};
   })};
 }
 function analyze(d,options={}){
   const valid=validate(d);
   const stride=options.stride??max(1,Math.ceil(d.duration/240));
   V.number(stride,'stride',1,72000,true);
   const series=[],byTrack=Object.create(null);let peak=-1,peakTick=0;
   for(let t=0;t<=d.duration;t+=stride){
     const f=sample(d,t,options);series.push([t,f.particles]);
     for(const item of f.tracks)byTrack[item.id]=max(byTrack[item.id]||0,item.points.length);
     if(f.particles>peak){peak=f.particles;peakTick=t;}
   }
   return {...valid,markers:markers(d,-1,d.duration),stride,peak,peakTick,byTrack,series};
 }
 const api={validate,sample,inspect,analyze,series,markers,numParticles,kinds,shapes,sprites,axes,around,fmt};
 if(typeof module!=='undefined')module.exports=api;else root.VFXStudio=api;
})(globalThis);
