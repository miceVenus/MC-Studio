/* Environmental VFX. A stream owns a local path, instance origin and clock.
   The render layer consumes reusable world-space point samples, even after a seek. */
(function(root){
 'use strict';
 const node=typeof module!=='undefined';
 const G=node?require('../studio_common/geometry.js'):root.StudioGeometry;
 const C=node?require('../studio_common/core.js'):root.StudioCore;
 const {color,check:V,clamp}=C;
 class Streams {
   constructor(){this.active=new Map();}
   // A binding is (dimension, instanceId, pathUid). No mutable world vertices are retained.
   attach(geometry,instance,uid,rule={}){
     const f='geometry.json';
     G.eq(geometry?.format,'web-geometry/1',f,'format');G.eq(geometry.space,'structure',f,'space');G.eq(geometry.units,'block',f,'units');
     G.eq(instance.structureId,geometry.structureId,'placement.json','structureId');
     G.eq(instance.structureRevision,geometry.revision,'placement.json','structureRevision');
     G.motion(instance,'placement.json');
     V.text(instance.instanceId,'instanceId',160);V.resource(instance.dimension,'dimension');
     const candidates=geometry.paths.filter(p=>p.uid===uid);
     G.eq(candidates.length,1,f,'paths.'+uid,'请重新指定唯一的路径 UID');
     const path=structuredClone(G.pathCheck(candidates[0]));
     const style={speed:.095,count:6,trail:.86,glow:1.2,base:'#32dfc2',tip:'#ffe896',...rule};
     V.object(style,'speed count trail glow base tip','style');
     V.number(style.speed,'speed',.001,4);V.number(style.count,'count',1,64,true);
     V.number(style.trail,'trail',.01,64);V.number(style.glow,'glow',0,4);
     V.color(style.base,'base');V.color(style.tip,'tip');
     const key=JSON.stringify([instance.dimension,instance.instanceId,uid]);
     this.active.set(key,{path,origin:instance.origin.slice(),uid,length:path.arcLength.at(-1),style,
       dimension:instance.dimension,instanceId:instance.instanceId,structureId:instance.structureId});
     return key;
   }
   unload(dimension,id){
     for(const [k,v] of this.active)if(v.dimension===dimension&&v.instanceId===id)this.active.delete(k);
   }
   clear(){this.active.clear();}
   at(key,d){
     const v=this.active.get(key);
     return v?G.along(v.path,d,v.origin):null;
   }
   sample(key,tick){
     const v=this.active.get(key);
     if(!v)return [];
     const {length:L,path:{closed},style:s}=v;
     const span=closed?L:L+s.trail,heads=[];
     const segments=Math.min(48,Math.max(5,Math.ceil(s.trail*15)));
     for(let i=0;i<s.count;i++){
       const range=tick*s.speed+span*(i/s.count);
       const distance=((range%span)+span)%span;
       const path=[];
       for(let j=0;j<=segments;j++){
         const u=j/segments,d=distance-u*s.trail;
         if(!closed&&(d<0||d>L))continue;
         const sample=this.at(key,d);
         const edge=closed?1:clamp(Math.min(d,L-d)/.14,.12,1);
         path.push({...sample,fade:edge*(1-u)**1.2,shade:C.mix(color(s.tip),color(s.base),Math.min(1,u*3))});
       }
       if(path.length)heads.push({id:i,distance,tip:closed||distance<=L,path});
     }
     return heads;
   }
 }
 class Display {
   constructor(canvas,onchange){
     this.view=new StudioView.Renderer(canvas);
     this.solid=new StudioView.Mesh();
     this.light=new StudioView.Mesh();
     this.streams=new Streams();
     StudioView.orbit(canvas,()=>this.camera,onchange,[1,350]);
   }
   mount(input,instance,uid,rule,reset=true){
     const {add,sub,mul,mix,norm,cross,random}=C;
     this.streams.clear();
     this.key=this.streams.attach(input.geometry,instance,uid,rule);
     const stream=this.streams.active.get(this.key),{length:L}=stream;
     const points=stream.path.points.map(p=>add(instance.origin,p));
     const lo=[0,1,2].map(i=>Math.min(...points.map(p=>p[i])));
     const hi=[0,1,2].map(i=>Math.max(...points.map(p=>p[i])));
     // Work in local camera-relative coordinates to preserve fractions at very large world origins.
     this.zero=mix(lo,hi,.5);
     const aspect=this.view.canvas.clientWidth/Math.max(1,this.view.canvas.clientHeight);
     if(reset)this.camera={target:[0,-.25,0],yaw:-14,pitch:16,distance:Math.max(4,Math.hypot(...sub(hi,lo))*Math.max(1.17,1.77/aspect)),fov:37};
     const local=d=>sub(this.streams.at(this.key,d).position,this.zero);
     const mesh=this.solid.reset(),rng=random(728);
     const ground=lo[1]-this.zero[1]-1.2;
     const width=Math.min(24,Math.max(10,Math.ceil(Math.max(hi[0]-lo[0],hi[2]-lo[2]))));
     for(let x=-width;x<=width;x++)for(let z=-width;z<=width;z++){
       const edge=clamp((Math.hypot(x,z)-5)/5);
       const h=ground-.3*edge+edge*rng()*.45;
       const k=mul(mix(color('#183444'),color('#15534c'),rng()*.6),.56+.45*rng());
       mesh.box(x+.013,h-.66,z+.013,.974,.66,.974,k);
       if(Math.abs(x)<7&&Math.abs(z)<6&&rng()>.78){
         const p=[x+.5,h,z+.5];
         for(let i=0;i<5;i++){
           const a=rng()*Math.PI*2,off=[Math.sin(a)*.12,0,Math.cos(a)*.12];
           mesh.tri(sub(p,off),add(p,off),add(p,[rng()-.5,rng()*.75,rng()-.5]),mix(color('#177666'),color('#3ba690'),rng()));
         }
       }
     }
     for(const d of stream.path.closed?[0]:[0,L]){
       const p=local(d);
       const pad=(h,w,t,k)=>mesh.box(p[0]-w*.5,h,p[2]-w*.5,w,t,w,color(k));
       pad(ground,.91,.22,'#2d5556');pad(ground+.22,.64,p[1]-ground-.38,'#315763');pad(p[1]-.22,.8,.09,'#b69556');
       pad(p[1]-.13,.48,.14,'#3ec4b5');
     }
     let previous;
     for(let i=0,n=Math.min(800,Math.ceil(L*14));i<=n;i++){
       const d=L*i/n,p=local(d),v=this.streams.at(this.key,d);
       if(previous)mesh.tube(add(previous,[0,-.062,0]),add(p,[0,-.062,0]),.049,color('#168678'),1,7);
       if(i%6===2){
         const r=norm(cross(v.tangent,Math.abs(v.tangent[1])>.96?[0,0,1]:[0,1,0]));
         const u=cross(v.tangent,r),dir=i%12===2?-1:1;
         const off=add(mul(r,dir*(.32+rng()*.3)),mul(u,(rng()-.75)*.74));
         const origin=add(p,[0,-.061,0]),end=add(add(origin,off),mul(v.tangent,.53));
         const m=mix(origin,end,.5),w=mul(v.tangent,.17);
         const green=mix(color('#1a7661'),color('#7dd989'),rng());
         mesh.tri(origin,add(m,w),end,green);mesh.tri(origin,end,sub(m,w),mul(green,.69));
       }
       previous=p;
     }
   }
   draw(tick){
     if(!this.streams.active.size)return null;
     const {add,sub,mul,mix}=C;
     const stream=this.streams.active.get(this.key),cam=this.view.begin(this.camera,{
       sky:'#061025',horizon:'#1a5358',fog:'#102933',stars:.68,bloom:.4,time:tick/20,near:13,far:29
     });
     const mesh=this.light.reset(),glow=stream.style.glow;
     const flare=(p,r,k,a,m=1)=>mesh.sprite(p,mul(cam.r,r),mul(cam.up,r),k,a,m);
     const heads=this.streams.sample(this.key,tick);
     for(const group of heads){
       let last=null;
       for(const [i,sample] of group.path.entries()){
         const p=sub(sample.position,this.zero),a=sample.fade,k=sample.shade;
         if(last)mesh.tube(p,last,.008+.031*a,k,glow*a,6);
         flare(p,.26,k,.24*a*glow);
         if(!i&&group.tip){
           flare(p,.54,k,.52*glow);flare(p,.29,[1,1,.9],1.27*glow,3);flare(p,.10,k,1.35*glow,4);
         }else if(i%3===2){
           const h=i*1.84+group.id*3.12;
           const q=add(p,[.12*Math.cos(h),.25*Math.sin(h)+.052,.23*Math.cos(h)]);
           flare(q,.039,mix(k,[1,1,1],.5),a*glow*1.55,4);
         }
         last=p;
       }
     }
     for(let i=0;i<60;i++){
       const a=tick*.022+i*7.12;
       const v=this.streams.at(this.key,stream.length*i/60);
       const p=add(sub(v.position,this.zero),[.45*Math.sin(a),.42*Math.sin(a*.7+3),.56*Math.cos(a*1.5)]);
       flare(p,i%6===0?.066:.027,i%3===0?color('#ffe580'):color('#54ffd6'),glow*(.5+.4*Math.cos(a*.6)),i%6===0?3:4);
     }
     this.view.draw(this.solid);this.view.draw(mesh,2);
     const metrics=this.view.end([0,0,0,0]);
     return {metrics,heads,stream};
   }
 }
 const api={Streams,Display};
 if(node)module.exports=api;else root.EnvironmentFlow=api;
})(globalThis);
