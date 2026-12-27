(function(root){
 'use strict';
 const {clamp,mix,mul,add,norm,sub,hash,color,hex,rad,random,lerp}=StudioCore;
 const {Mesh,Renderer}=StudioView,W=WorldStudio;
 const {sin,cos,min,max,sqrt,floor,ceil,round,abs}=Math;
 const lightness=e=>e.brightness*(.38+.68*clamp(sin((e.time-6)*Math.PI/12)+.06));
 const lit=(c,b)=>[c[0]*b,c[1]*b,c[2]*b];
 function meshWorld(m,view,geometry,marks){
   const {g,d}=m,e=d.environment,sea=g.sea,n=g.size,skip=ceil(n/184),delta=g.step*skip;
   const rows=ceil(n/skip),extent=.5*rows*delta;
   const light=1,water=color(e.water);
   const limit=clamp(view.cut??1,.01,1),rowEnd=ceil(rows*limit);
   const stage=geometry.reset(),markers=marks.reset();
   const cap=clamp(view.cap??g.maxY-1,g.minY,g.maxY-1);
   const accent=view.primary||'natural',useColor=accent!=='natural';
   const scale=view.vertical||1,sy=y=>sea+(y-sea)*scale;
   const cache=Array.from({length:rows*rowEnd});
   const at=(x,z)=>x>=0&&z>=0&&x<rows&&z<rowEnd?cache[z*rows+x]:null;
   for(let z=0;z<rowEnd;z++)for(let x=0;x<rows;x++){
     const i=(z*n+x)*skip,y=sy(m.surface[i]+1);
     const key=g.columns[i];
     let r=key;
     if(cap<g.maxY-1){
       r=[];
       for(let k=0;k<key.length;k+=2){
         r.push(min(cap,key[k]),key[k+1]);if(key[k]>=cap)break;
       }
     }
     let top=g.minY-1;
     for(let k=r.length-1;k>=0;k-=2)if(m.materials[r[k]]){top=r[k-1];break;}
     cache[z*rows+x]={i,r,top,y,paint:useColor?W.paint(m,i,accent):null};
   }
   const pos=(x,y,z)=>[x*delta-extent,sy(y),z*delta-extent];
   const point=i=>[i%n*g.step-extent+.5*delta,sy(m.surface[i]+1),floor(i/n)*g.step-extent+.5*delta];
   const width=delta;
   for(let z=0;z<rowEnd;z++)for(let x=0;x<rows;x++){
     const cell=at(x,z),{i,r,top}=cell;
     if(top<g.minY)continue;
     const rng=random(hash(g.seed+'|trees|'+W.pos(g,i).join(',')));
     const biome=g.biomes[g.biome[i]];
     const [wx,,wz]=pos(x,0,z),x1=wx+width,z1=wz+width;
     const east=at(x+1,z),west=at(x-1,z),north=at(x,z-1),south=at(x,z+1);
     let shade=1;
     for(let j=1;j<=5;j++){
       const h=at(x-j,z+j)?.top??top;
       shade=min(shade,1-.34*clamp((h-top)/(delta*j*1.8)));
     }
     const rough=((west?.top??top)-(east?.top??top)+(south?.top??top)-(north?.top??top))/delta;
     const shadow=clamp(shade*(.91+clamp(rough*.067,-.17,.19)+.075*rng()),.47,1.2);
     const neighbors=[north,east,south,west];
     let y0=g.minY;
     for(let j=0;j<r.length;j+=2){
       const y1=r[j]+1,id=r[j+1],type=m.materials[id];
       if(!type){y0=y1;continue;}
       let k=m.materialColors[id],liquid=type===1;
       const exposed=y1===top+1;
       if(exposed&&top===m.surface[i]){
         if(W.short(g.blocks[id])==='water'){
           k=mix(mul(water,1.44),mul(water,.72),clamp((sea-m.heights[i])/19));
         }else if(W.short(g.blocks[id])==='grass'){
           k=mix(k,m.biomeColors[g.biome[i]],.79);
         }
       }
       if(useColor&&exposed)k=cell.paint;
       if(view.overlay&&view.amount&&exposed)k=mix(k,W.paint(m,i,view.overlay),view.amount);
       const high=sy(y1),low=sy(y0);
       if(exposed||!m.materials[r[j+3]]){
         stage.quad([wx,high,wz],[wx,high,z1],[x1,high,z1],[x1,high,wz],lit(k,(liquid?1:shadow)*light*(exposed?1:.67)));
       }
       if(j>0&&!m.materials[r[j-1]]){
         stage.quad([wx,low,wz],[wx,low,z1],[x1,low,z1],[x1,low,wz],lit(k,.38*light));
       }
       for(let f=0;f<4;f++){
         const nbr=neighbors[f];
         const draw=(lo,hi)=>{
           if(hi<=lo)return;
           const a=sy(lo),b=sy(hi);
           const v=mul(k,[.55,.59,.82,.93][f]*light*(exposed?shadow:.79));
           if(f===0||f===2){
             const h=f===0?wz:z1;
             stage.quad([wx,a,h],[x1,a,h],[x1,b,h],[wx,b,h],v);
           }else{
             const u=f===1?x1:wx;
             stage.quad([u,a,wz],[u,b,wz],[u,b,z1],[u,a,z1],v);
           }
         };
         if(!nbr)draw(y0,y1);
         else{
           let lo=g.minY;
           for(let q=0;q<nbr.r.length&&lo<y1;q+=2){
             const hi=nbr.r[q]+1;
             if(hi>y0&&!m.materials[nbr.r[q+1]])draw(max(lo,y0),min(hi,y1));
             lo=hi;
           }
         }
       }
       y0=y1;
     }
     if(!m.imported&&view.trees!==false&&!useColor&&m.surface[i]===top&&top>sea&&
        ['lab:pine_forest','lab:grassland','lab:sky_garden','lab:meadow'].includes(biome)){
       const f=biome==='lab:pine_forest'?.37:biome==='lab:sky_garden'?.24:.067;
       if(rng()<d.terrain.trees*f){
         const y=sy(top+1),cx=wx+width*.49,cz=wz+width*.49,size=.5+rng()*.74;
         const trunk=[.23,.17,.12],leaves=mix([.06,.20,.17],[.16,.43,.27],rng());
         stage.box(cx-.3,y,cz-.3,.6,3*size,.6,mul(trunk,light));
         for(let j=0;j<4;j++){
           const w=(3.8-j*.89)*size;
           stage.box(cx-w/2,y+(1.1+j*1.34)*size,cz-w/2,w,1.52*size,w,mul(leaves,light*(.86+j*.13)));
         }
       }
     }
   }
   if(view.structures!==false){
     for(const s of m.structures){
       const [x,y,z]=point(s.index);
       if(s.y-1>cap||floor(s.index/n)>=rowEnd*skip)continue;
       const radius=s.radius,h=s.height*scale;
       const stone=mul([.71,.62,.49],light),wood=mul([.34,.24,.18],light);
       for(let j=0;j<3;j++){
         const r=radius-j*radius*.17;
         stage.box(x-r,y+j*.61*scale,z-r,2*r,.65*scale,2*r,stone);
       }
       if(h>8){
         stage.box(x-radius*.45,y+scale,z-radius*.45,radius*.9,h*.7,radius*.9,stone);
         for(const u of [-1,1])for(const v of [-1,1]){
           stage.box(x+u*radius*.54-.5,y+h*.63,z+v*radius*.54-.5,1,h*.26,1,wood);
         }
         stage.box(x-radius*.67,y+h*.64,z-radius*.67,1.34*radius,.9*scale,1.34*radius,wood);
       }
       for(let j=0;j<4;j++){
         const r=radius*(.84-.16*j);
         stage.box(x-r,y+h*(h>8?.84:.31)+j*.71*scale,z-r,2*r,.79*scale,2*r,mul([.68,.25,.13],light));
       }
       if(view.pins!==false){
         const k=color('#ffbe61');
         markers.box(x-.18,y,z-.18,.36,h+21,.36,k,.81);markers.box(x-1.5,y+h+21,z-1.5,3,3,3,k,.98);
       }
     }
   }
   const selected=view.focus;
   if(selected!==null&&selected!==undefined&&selected>=0&&selected<n*n){
     const [x,y,z]=point(selected),k=color('#ffe89d');
     if(z<rowEnd*delta-extent){
       const floorY=min(y,sy(cap+1));
       markers.box(x-.22,floorY,z-.22,.44,32,.44,k,.88);
       markers.box(x-1.4,floorY+32,z-1.4,2.8,2.8,2.8,k,.92);
     }
   }
   return {extent,delta,rows,rowEnd,cache,cap,skip,scale};
 }
 function pick(m,grid,cam,u,v,aspect){
   const b=StudioCore.basis(cam,aspect),dx=b.slope*(2*u-1)*aspect,dy=b.slope*(1-2*v);
   const dir=norm(add(b.dir,add(mul(b.r,dx),mul(b.up,dy))));
   const {extent:E,delta:h,rows,rowEnd,cache,scale}=grid;
   const origin=b.eye;
   let begin=0,finish=Infinity;
   for(const k of [0,2]){
     const maxCoord=k?rowEnd*h-E:E,d=dir[k]||1e-12;
     const a=(-E-origin[k])/d,b=(maxCoord-origin[k])/d;
     begin=max(begin,min(a,b));finish=min(finish,max(a,b));
   }
   const sea=m.g.sea,vertical=y=>sea+(y-sea)*scale;
   for(let t=begin+1e-5;t<finish;){
     const p=add(origin,mul(dir,t)),x=floor((p[0]+E)/h),z=floor((p[2]+E)/h);
     if(x<0||z<0||x>=rows||z>=rowEnd)break;
     const next=(k,i)=>abs(dir[k])<1e-10?Infinity:(((i+(dir[k]>0?1:0))*h-E)-origin[k])/dir[k];
     const last=min(next(0,x),next(2,z),finish);
     const {r,i}=cache[z*rows+x];
     let lo=m.g.minY,best=Infinity,selected=null;
     for(let j=0;j<r.length;j+=2){
       const hi=r[j]+1;
       if(m.materials[r[j+1]]){
         const d=dir[1]||1e-10,entrance=(vertical(lo)-origin[1])/d,exit=(vertical(hi)-origin[1])/d;
         const hit=max(t,min(entrance,exit));
         if(hit<=min(last,max(entrance,exit))&&hit<best){
           best=hit;selected={index:i,y:clamp(floor((origin[1]+d*hit-sea)/scale+sea),lo,hi-1)};
         }
       }
       lo=hi;
     }
     if(selected)return selected;
     t=max(t+1e-5,last+1e-5);
   }
   return null;
 }
 class Scene {
   constructor(canvas){
     this.renderer=new Renderer(canvas);
     this.mesh=new Mesh(16384);this.marks=new Mesh();this.atmosphere=new Mesh();
     this.grid=null;
   }
   update(m,view){
     this.grid=meshWorld(m,view,this.mesh,this.marks);
   }
   draw(m,camera,view,time=0){
     if(!this.grid)this.update(m,view);
     const e=m.d.environment;
     const cloud=e.weather==='clear'?1:.67;
     const fog=mul(color(e.fog),(.43+.57*lightness(e))*cloud);
     const sky=mul(color(e.sky),lightness(e)*cloud);
     const env={fog,sky,horizon:fog,bloom:.085,vignette:.18,near:e.near,far:e.far,illumination:lightness(e),
        sun:(e.time-6)*15,celestial:e.celestial?1:0,clouds:e.clouds*(e.weather==='clear'?.7:1),
        cloudHeight:e.cloudHeight,stars:e.stars*clamp(1-lightness({...e,brightness:1})),time};
     const renderer=this.renderer;
     const cam=renderer.begin(camera,env);
     renderer.draw(this.mesh);renderer.draw(this.marks,1);
     const marks=this.atmosphere.reset();
     if(e.particles!=='off'||e.weather!=='clear'){
       const rng=random(381),rain=e.weather==='rain',wet=e.weather!=='clear';
       const density=rain?1200:wet?640:100;
       for(let i=0;i<density;i++){
         const r=camera.distance*(.12+rng()*.69);
         const spread=r*cam.slope*2;
         const x=(rng()-.5)*spread*renderer.width/renderer.height;
         const y=((rng()+time*(rain?.93:wet?.108:.029))%1-.5)*spread;
         const p=add(cam.eye,add(mul(cam.dir,r),add(mul(cam.r,x),mul(cam.up,wet?-y:y))));
         const k=wet?[.67,.78,.92]:e.particles==='pollen'?[1,.88,.46]:[.73,.89,1];
         marks.sprite(p,mul(cam.r,spread*(rain?.00092:.0027)),mul(cam.up,spread*(rain?.018:.0027)),k,
           rain?.29:wet?.56:.58,wet?2:3);
       }
       renderer.draw(marks,wet?1:2);
     }
     return renderer.end();
   }
   pick(m,camera,x,y){
     return pick(m,this.grid,camera,x,y,this.renderer.width/this.renderer.height);
   }
 }
 root.WorldView={Scene};
})(globalThis);
