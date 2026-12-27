(function(root){
 'use strict';
 const {TAU,clamp,lerp,smooth,color,random,add,sub,mul,mix,norm,cross}=StudioCore;
 const {Mesh,Renderer}=StudioView;
 const {sin,cos,max,min,sqrt,pow,PI}=Math;
 const white=[1,1,1],up=[0,1,0],origin=[0,0,0];
 const circle=(a,r,h=0)=>[cos(a)*r,h,sin(a)*r];
 function loop(mesh,point,segments,w,k,a,start=0,end=TAU){
   let p=point(start,-w/2),q=point(start,w/2);
   for(let i=1;i<=segments;i++){
     const t=lerp(start,end,i/segments),r=point(t,w/2),s=point(t,-w/2);
     mesh.quad(p,q,r,s,k,a);p=s;q=r;
   }
 }
 function stone(m,pos,w,h,k,alpha=1){
   m.box(pos[0]-w*.5,pos[1],pos[2]-w*.5,w,h,w,k,alpha);
 }
 function spike(m,p,r,h,k,n=5){
   for(let i=0;i<n;i++){
     const a=add(p,circle(i*TAU/n,r,h*.35)),b=add(p,circle((i+1)*TAU/n,r,h*.35));
     const light=.7+.3*sin(TAU*i/n+1.3);
     m.tri(a,b,add(p,[0,h,0]),mul(k,light));
     m.tri(p,b,a,mul(k,light*.62));
   }
 }
 function makeStage(style){
   const m=new Mesh(),rng=random(8453),lights=[];
   const lit=(p,r,k,a)=>lights.push({p,r,k,a});
   if(style==='empty')return {m,lights};
   if(style==='grid'){
     m.quad([-16,-.05,-16],[16,-.05,-16],[16,-.05,16],[-16,-.05,16],color('#151923'));
     for(let i=-16;i<=16;i++){
       const k=i%5===0?color('#455466'):color('#293545');
       m.ribbon([i,-.04,-16],[i,-.04,16],[.008,0,0],i===0?color('#4974bd'):k,1);
       m.ribbon([-16,-.04,i],[16,-.04,i],[0,0,.008],i===0?color('#b05c61'):k,1);
     }
     return {m,lights};
   }
   // The fixture is procedural geometry. No textures, models or shaders from a game.
   const jade=color('#4de3ad'),gold=color('#f3c885'),rock=color('#414859');
   for(let z=-14;z<14;z++)for(let x=-14;x<14;x++){
     const px=x+.5,pz=z+.5,r=Math.hypot(px,pz);
     if(r>14)continue;
     const top=r<4.3?-.04:r<5.1?-.28:r<6?-.51:r<8?-.7:-1+rng()*.45;
     const value=(.65+.36*rng())*(1-.42*clamp((r-2)/10));
     const k=mul(mix(rock,color('#275457'),rng()*.45),value);
     m.box(x+.009,top-1,z+.009,.982,1,.982,k);
     for(let i=0;i<4;i++){
       const sx=Math.floor(rng()*6)/8,sz=Math.floor(rng()*7)/8;
       m.box(x+.02+sx,top,z+.016+sz,.12*(rng()>.5?1:2),.005,.117,mul(k,.84+.28*rng()));
     }
     if(r>5.2&&rng()<.52){
       for(let j=0;j<7;j++){
         const a=rng()*TAU,h=.24+rng()*.77;
         const p=[x+rng(),top,z+rng()],q=add(p,circle(a,h*.56,h));
         m.tri(add(p,circle(a+PI/2,.12)),sub(p,circle(a+PI/2,.12)),q,mix(color('#102933'),color('#318780'),rng()*.7));
         if(rng()<.12){stone(m,q,.07,.07,jade);lit(q,.46,jade,.33);}
       }
     }
   }
   for(const [r,w] of [[2.16,.016],[3.43,.045],[3.55,.013]]){
     loop(m,(a,d)=>circle(a,r+d,-.02),128,w,mul(gold,.57),1);
   }
   for(let i=0;i<48;i++){
     const a=TAU*i/48;
     m.ribbon(circle(a,3.18,-.018),circle(a,3.34,-.018),circle(a+PI/2,i%4===0?.054:.013),mul(gold,.61),1);
     if(i%4===0)m.quad(circle(a,2.64,-.017),circle(a-.037,2.92,-.017),circle(a,3.09,-.017),circle(a+.037,2.92,-.017),mul(jade,.56),1);
   }
   for(let i=0;i<32;i++){
     let a=(i+.21)*TAU/32;
     let p=circle(a,10+rng()*4,-1);
     const h=1.3+rng()*5.6;
     if(p[2]>-.05)continue;
     stone(m,p,1.9,h*.8,mul(rock,.44));
     stone(m,add(p,[0,h*.8,0]),1.53,h*.21,mul(rock,.57));
     if(i%2===0){
       stone(m,add(p,[0,h,0]),1.77,.3,mul(rock,.8));
       stone(m,add(p,[0,h+.31,0]),.57,.11,mul(gold,.8));
       spike(m,add(p,[0,h+.54,0]),.35,1.35,jade);
       lit(add(p,[0,h+1,0]),1.23,jade,.58);
     }
     for(let j=0;j<4;j++){
       const q=add(p,[(rng()-.5)*2,rng()*h*.6,(rng()-.5)*2]);
       stone(m,q,.13,rng()*3,mul(jade,.19));
     }
   }
   for(let i=0;i<10;i++){
     const a=TAU*(i+.17)/10,p=circle(a,6.55,-.71);
     stone(m,p,.93,.28,mul(rock,.65));
     stone(m,add(p,[0,.28,0]),.71,.95,mul(rock,.8));
     stone(m,add(p,[0,1.22,0]),.84,.058,gold);
     stone(m,add(p,[0,1.29,0]),.94,.14,rock);
     spike(m,add(p,[0,1.63,0]),.19,.69,gold);
     lit(add(p,[0,1.93,0]),.91,gold,.54);
   }
   for(let i=0;i<235;i++){
     const a=TAU*rng(),p=circle(a,5.4+rng()*12,rng()*7);
     const sz=.01+.027*rng();
     stone(m,p,sz,sz,mul(mix(jade,gold,rng()),.51+rng()*.45));
   }
   return {m,lights};
 }
 // Geometry emission is independent of the stage and of WebGL. The clip baker uses
 // this same code and defers camera-facing primitives to the receiving renderer.
 class Geometry {
   glow(p,r,k,a,z=0){
     if(a<.002||r<.0001)return;
     this.billboard(p,r,k,Math.min(a,1),1,0,0,0,z);
   }
   fleck(p,r,k,a,glow,sprite=2,angle=0){
     if(a<=.001||r<=0)return;
     this.billboard(p,r,k,a,sprite,angle);
     this.glow(p,r*4,k,a*glow*.23);
   }
   particle(t,pt){
     const {p,size:r,color:k,alpha:a,angle}=pt;
     if(t.frames){
       const grid=t.frames[pt.frame],w=2*r/grid.length;
       for(let i=0;i<grid.length;i++)for(let j=0;j<grid.length;j++){
         const v=grid[i][j];if(v==='.')continue;
         this.billboard(p,w*.5,k,a*parseInt(v,16)/15,0,0,(j+.5)*w-r,r-(i+.5)*w);
       }
       this.glow(p,r*2,k,a*pt.glow*.35);
     }else this.fleck(p,r,k,a,pt.glow,({dot:5,square:2,cross:3,diamond:4})[pt.sprite],pt.sprite==='square'?0:angle*.25);
   }
   renderTrack(t,b,frame){
     const {origin:p,color:k,alpha:a,size,progress:u,glow,phase,count}=b;
     const local=v=>add(p,add(mul(b.basis[0],v[0]),add(mul(b.basis[1],v[1]),mul(b.basis[2],v[2]))));
     const plane=(a,r,h=0)=>local(VFXStudio.around(t.plane,a,r,h));
     const mt=a>.92?this.solid:this.alpha;
     if(t.kind==='particles'){
       for(const pt of b.points)this.particle(t,pt);
     }else if(t.kind==='ribbon'){
       for(const strand of b.paths){
         for(let i=1;i<strand.length;i++){
           const prev=strand[i-1],{p:v,k:c,width:w}=strand[i];
           const dir=norm(sub(v,prev.p)),side=norm(cross(dir,Math.abs(dir[1])>.99?[0,0,1]:up));
           mt.tube(prev.p,v,prev.width,mul(c,.69),a,5,w/prev.width||1);
           this.strip(prev.p,v,w*.39,c,a);
           this.strip(prev.p,v,w*1.45,c,a*glow*.34);
           if(i%2===0)this.glow(v,w*4,c,.14*a*glow);
           if(t.leaves&&i%4===0){
             const l=mul(norm(add(side,mul(up,.64))),(.3+w*2.7)*(i%8?-1:1));
             const end=add(v,add(l,[0,.19,0])),m=mix(v,end,.52);
             const z=mul(dir,.12);
             mt.quad(v,sub(m,z),end,add(m,z),mul(c,.8),a);
             this.light.tube(v,end,.018,mix(c,white,.22),a*.94,3,.2);
             this.fleck(end,.048,c,a,glow,4);
           }
         }
         const end=strand[strand.length-1];
         this.glow(end.p,.49,end.k,glow*a*.5);
         this.fleck(end.p,.09,end.k,a,glow,3);
       }
     }else if(t.kind==='orb'){
       const t0=frame.tick*.065;
       for(let j=0;j<14;j++){
         const h=(j/14-.5)*size*1.6,q=(j+1)/14-.5;
         const r=size*sqrt(max(.0001,1-(h/(size*.8||1))**2))*.67;
         const ring=mul(mix(k,white,.08+.65*(1-Math.abs(q)*2)),1.15);
         for(let i=0;i<22;i++){
           const ang=TAU*i/22+phase;
           const at=local(circle(ang,r,h));
           const len=.105*size;
           stone(mt,sub(at,[len*.5,0,len*.5]),len*1.68,len*1.5,ring,a);
         }
       }
       for(let i=0;i<count;i++){
         const f=(i+.5)/count,j=phase+i*2.39996,rad=size*(.83+.31*sin(i*28.8+t0));
         const h=Math.asin(2*f-1);
         const pos=local([rad*cos(j)*cos(h),size*sin(h)*1.26,rad*sin(j)*cos(h)]);
         const tip=add(pos,mul(norm(sub(pos,p)),.12*size));
         this.light.tube(mix(pos,p,.45),tip,.015*size,k,a*.89,3);
         this.fleck(tip,.05*size,mix(k,white,.51),a,glow);
       }
       this.glow(p,3.2*size,k,a*glow*.58);
       this.glow(p,1.24*size,mix(k,white,.32),.4*a,-.73*size);
       this.glow([p[0],.12,p[2]],1.26*size,k,.32*a);
       for(let i=0;i<4;i++){
         this.fleck(local(circle(i*PI/2+t0,.92*size,.11)),.15*size,white,a*.88,glow,3);
       }
     }else if(t.kind==='petals'){
       const rim=color(t.edge??'#e683fb'),op=smooth(u);
       const slice=(j,s,f)=>{
         const h=(t.height??3)*size,r=size*(t.radius??2.8);
         const a=j*TAU/count+phase*.42;
         const outer=j%2===0;
         const offset=.15*sin(s*PI);
         const reach=r*(.093+pow(s,1.66)*lerp(.24,outer?1:.73,op)+offset);
         const width=sin(PI*pow(s,1.26))*PI/count*1.42;
         const lift=h*(sin(s*1.52)*lerp(1,outer?.25:.57,op)+pow(s,5)*.18);
         return local(circle(a+width*f+sin(s*PI)*.13,reach+absF(f)*size*.18*sin(s*PI),lift+f*f*.16*sin(s*PI)));
       };
       function absF(f){return Math.abs(f);}
       for(let j=0;j<count;j++){
         let last=[-1,0,1].map(f=>slice(j,0,f));
         for(let i=1;i<=15;i++){
           const v=i/15,pts=[-1,0,1].map(f=>slice(j,v,f));
           for(let s=0;s<2;s++){
             const c=mix(k,rim,(.036+pow(v,5)*.28+.041*s)*(j%2?.84:1));
             mt.quad(last[s],last[s+1],pts[s+1],pts[s],c,a);
           }
           for(const s of [0,2]){
             this.light.tube(last[s],pts[s],.016*size,rim,a*glow*.59,3);
             if(i%3===0)this.glow(pts[s],.26*size,rim,a*glow*.27);
           }
           this.light.tube(last[1],pts[1],.021*size,rim,a*glow*.46,3);
           last=pts;
         }
         this.fleck(last[1],.072*size,rim,a,glow,3);
       }
     }else if(t.kind==='ring'||t.kind==='rune'){
       const r=size*(t.radius??3),w=(t.thickness??.055);
       const stroke=(rr,width,tint,alpha,from=0,to=TAU)=>loop(this.light,(s,d)=>plane(s,rr+d,.01),max(4,Math.ceil(122*(to-from)/TAU)),width,tint,alpha,from,to);
       stroke(r,w,k,a);
       stroke(r+w*.17,w*.24,mix(k,white,.65),a);
       stroke(r*.924,w*.28,k,a*.71);
       stroke(r,3*w,k,glow*a*.11);
       for(let j=0;j<64;j++)this.glow(plane(j/64*TAU,r),w*4+Math.min(.23,r*.12),k,glow*a*.085);
       if(t.kind==='rune'){
         const draw=(u,v)=>this.light.tube(u,v,w*.37,k,a*.93,4);
         for(let j=0;j<count;j++){
           const angle=TAU*j/count+phase,step=TAU/count;
           const top=plane(angle,r*1.11),inner=plane(angle,r*.77),left=plane(angle-.17*step,r*.965),right=plane(angle+.17*step,r*.965);
           draw(top,left);draw(top,right);draw(inner,left);draw(inner,right);
           draw(inner,plane(angle+step*2,r*.77));
           stroke(r*1.052,w*.33,k,a,angle+.17*step,angle+.83*step);
           this.fleck(plane(angle,r*.97),.066,k,a,glow,4);
         }
       }else{
         for(let j=0;j<count;j++){
           const angle=j/count*TAU+phase,f=sin(j*139.16);
           const x=plane(angle,r*(1+f*.118),.14+f*f*.63*a);
           this.light.tube(plane(angle,r*.98),x,.021,k,a*.83,3,.32);
           this.fleck(x,.057,k,a,glow);
         }
         if(t.warp)this.distort(p,r,t.warp*a);
       }
     }else if(t.kind==='column'){
       const h=t.height??6,r=size*(t.radius??.32),top=local([0,h,0]);
       for(let j=1;j<=9;j++)this.strip(p,top,r*j*.4,k,a*glow*.44/j);
       this.light.tube(p,top,r*.34,white,a*.88,8);
       this.glow(p,r*7,k,a*glow);
     }
   }
 }
 class Player extends Geometry{
   constructor(canvas){
     super();
     this.view=new Renderer(canvas);
     this.solid=new Mesh();this.alpha=new Mesh();this.light=new Mesh();
     this.setStage('altar');
   }
   setStage(name){
     if(this.style===name)return;
     this.style=name;
     const stage=makeStage(name);
     if(this.floor){
       this.floor.reset();this.floor.data=stage.m.data;this.floor.n=stage.m.n;
     }else this.floor=stage.m;
     this.lamps=stage.lights;
   }
   billboard(p,r,tint,alpha,kind,angle=0,x=0,y=0,z=0){
     const at=add(p,add(mul(this.cam.dir,z),add(mul(this.cam.r,x),mul(this.cam.up,y))));
     const right=mul(add(mul(this.cam.r,cos(angle)),mul(this.cam.up,sin(angle))),r);
     const top=mul(add(mul(this.cam.up,cos(angle)),mul(this.cam.r,-sin(angle))),r);
     this.light.sprite(at,right,top,tint,alpha,kind);
   }
   strip(p,q,w,k,a){
     const side=norm(cross(norm(sub(q,p)),this.cam.dir));
     this.light.ribbon(p,q,mul(side,w),k,a);
   }
   distort(p,r,strength){
     const q=this.cam.project(p);
     if(q[2]>0)this.warp=[q[0],1-q[1],r/(2*q[2]*this.cam.slope),strength];
   }
   draw(scene,tick,opts={}){
     const state=VFXStudio.sample(scene,tick,opts);
     this.setStage(opts.stage||'altar');
     const camera=opts.camera||scene.camera;
     const env={sky:'#060b1e',horizon:this.style==='grid'?'#1c2130':this.style==='empty'?'#0d0e19':'#14343f',
       near:camera.distance+1.7,far:camera.distance+19,bloom:opts.bloom??.38,stars:.59,time:tick/20,vignette:.33};
     this.cam=this.view.begin(camera,env);
     this.alpha.reset();this.solid.reset();this.light.reset();
     this.warp=[0,0,0,0];
     for(const l of this.lamps)this.glow(l.p,l.r,l.k,l.a);
     for(const b of state.tracks)this.renderTrack(scene.tracks.find(t=>t.id===b.id),b,state);
     this.view.draw(this.floor);this.view.draw(this.solid);this.view.draw(this.alpha,1);this.view.draw(this.light,2);
     const metrics=this.view.end(this.warp);
     return {state,metrics};
   }
 }
 root.VFXGeometry=Geometry;root.VFXPlayer=Player;
})(globalThis);
