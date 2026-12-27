/* Independent map surfaces can be exported without WebGL or Minecraft. */
(function(root){
 'use strict';
 const W=WorldStudio,C=StudioCore;
 const {clamp,mix,mul,color,hex,lerp}=C;
 const {round,floor,ceil,min,max}=Math;
 function viewWidth(canvas){return canvas.clientWidth||canvas.width;}
 function scale(canvas){
   const s=Math.min(1.75,devicePixelRatio||1);
   canvas.width=max(1,round(canvas.clientWidth*s));canvas.height=max(1,round(canvas.clientHeight*s));
 }
 function plot(m,view,key=view.primary){
   const {g}=m,n=g.size;
   const canvas=document.createElement('canvas');canvas.width=canvas.height=n;
   const ctx=canvas.getContext('2d'),pixels=ctx.createImageData(n,n);
   for(let i=0;i<n*n;i++){
     let c=W.paint(m,i,key==='natural'?'height':key);
     if(view.overlay)c=mix(c,W.paint(m,i,view.overlay),view.amount??.38);
     let shade=1;
     if(view.shade&&i>=n&&i%n){
       shade=clamp(.97+(m.heights[i-1]+m.heights[i-n]-2*m.heights[i])*.065/g.step,.64,1.22);
     }
     if(view.reach&&m.reach)c=m.reach[i]?mix(c,[.29,1,.8],.63):mul(c,.61);
     if(view.contours&&i>=n&&i%n&&[i-1,i-n].some(v=>floor(m.heights[i]/10)!==floor(m.heights[v]/10)))shade*=.67;
     pixels.data[i*4]=255*c[0]*shade;pixels.data[i*4+1]=255*c[1]*shade;pixels.data[i*4+2]=255*c[2]*shade;
     pixels.data[i*4+3]=255;
   }
   ctx.putImageData(pixels,0,0);
   return canvas;
 }
 function drawMap(canvas,m,v,raw=false){
   const c=canvas.getContext('2d'),w=canvas.width,h=canvas.height;
   c.fillStyle='#10151c';c.fillRect(0,0,w,h);
   const ratio=raw?1:w/viewWidth(canvas),margin=raw?0:min(54*ratio,w*.12,h*.12);
   const side=min(w-margin*2,h-margin*2)*v.zoom,left=(w-side)/2+v.pan[0]*ratio,top=(h-side)/2+v.pan[1]*ratio;
   c.imageSmoothingEnabled=false;
   const {g}=m,n=g.size,d=side/n;
   c.drawImage(plot(m,v),left,top,side,side);
   if(!raw){
     c.font=round(11*ratio)+'px Consolas,monospace';
     c.lineWidth=1;
     for(let i=0;i<=4;i++){
       const x=left+side*i/4,z=top+side*i/4,step=round(n*i/4)*g.step;
       c.strokeStyle='#dededb29';
       c.beginPath();c.moveTo(x,top);c.lineTo(x,top+side);c.moveTo(left,z);c.lineTo(left+side,z);c.stroke();
       c.textAlign='center';c.fillStyle='#b0bdc9';c.fillText(g.x0+step,x,top+side+17*ratio);
       c.textAlign='right';c.fillText(g.z0+step,left-8*ratio,z+4);
     }
     c.strokeStyle='#cfeaff4a';c.strokeRect(left,top,side,side);
   }
   function marker(index,label,k,radius){
     const a=left+(index%n+.5)*d,b=top+(floor(index/n)+.5)*d;
     const size=max(4*ratio,d*radius/g.step);
     c.lineWidth=2*ratio;c.strokeStyle='#111820';c.fillStyle=k;
     c.beginPath();c.moveTo(a,b-size);c.lineTo(a-size,b);c.lineTo(a,b+size);c.lineTo(a+size,b);c.closePath();c.fill();c.stroke();
     if(v.pins&&side>310){
       c.textAlign='left';c.font=round(11*ratio)+'px Consolas,monospace';
       c.lineWidth=3*ratio;c.strokeText(label,a+size+2,b+3);c.fillText(label,a+size+2,b+3);
     }
   }
   if(v.structures){
     for(const s of m.structures)marker(s.index,s.id,'#ffe098',s.radius);
     if(m.spawn>=0)marker(m.spawn,'spawn','#95ffe0',2.2);
   }
   if(v.focus!=null&&v.focus>=0){
     const a=left+(v.focus%n+.5)*d,b=top+(floor(v.focus/n)+.5)*d;
     c.beginPath();c.arc(a,b,max(6*ratio,d*.82),0,2*Math.PI);c.lineWidth=4*ratio;c.strokeStyle='#132436';c.stroke();c.lineWidth=2*ratio;c.strokeStyle='#fff';c.stroke();
   }
   return (x,y)=>{
     const u=floor((x*w-left)/d),z=floor((y*h-top)/d);
     if(u<0||u>=n||z<0||z>=n)return null;
     return {index:u+z*n};
   };
 }
 function drawSlice(canvas,m,v,raw=false){
   const {g}=m,n=g.size,w=canvas.width,h=canvas.height,c=canvas.getContext('2d');
   const sx=raw?1:w/viewWidth(canvas),margin=raw?0:min(57*sx,w*.108,h*.13);
   const width=w-2*margin,height=h-2*margin,d=width/n,unit=height/(g.maxY-g.minY),base=margin+height;
   const xz=v.axis==='x',index=x=>xz?x+n*v.slice:v.slice+x*n;
   c.fillStyle='#121920';c.fillRect(0,0,w,h);
   const grad=c.createLinearGradient(0,margin,0,base);
   grad.addColorStop(0,'#456078');grad.addColorStop(.56,'#1d3846');grad.addColorStop(1,'#101722');
   c.fillStyle=grad;c.fillRect(margin,margin,width,height);
   for(let u=0;u<n;u++){
     const i=index(u),r=g.columns[i];let lo=g.minY;
     for(let j=0;j<r.length;j+=2){
       const end=r[j]+1,k=r[j+1],type=m.materials[k];
       if(type>0||end<=m.heights[i]){
         let tint=type>0?m.materialColors[k]:color('#10161f');
         if(type===1&&W.short(g.blocks[k])==='water')tint=color(m.d.environment.water);
         if(v.overlay&&type>0)tint=mix(tint,W.paint(m,i,v.overlay),v.amount);
         c.fillStyle=hex(tint);
         c.fillRect(floor(margin+u*d),floor(base-(end-g.minY)*unit),ceil(d+.15),ceil((end-lo)*unit+.1));
       }
       lo=end;
     }
   }
   if(!raw){
     c.fillStyle='#c0cbd4';c.font=round(11*sx)+'px Consolas,monospace';c.textAlign='right';c.lineWidth=1;
     const step=max(1,ceil((g.maxY-g.minY)/8/8)*8);
     for(let y=ceil(g.minY/step)*step;y<=g.maxY;y+=step){
       const py=base-(y-g.minY)*unit;
       c.fillText(y,margin-8*sx,py+3);c.fillStyle='#c0cbd431';c.fillRect(margin,py,width,1);c.fillStyle='#c0cbd4';
     }
     c.textAlign='center';
     for(let i=0;i<=4;i++)c.fillText((xz?'X ':'Z ')+(round(i*n/4)*g.step+(xz?g.x0:g.z0)),margin+width*i/4,base+18*sx);
     const sea=base-(g.sea-g.minY)*unit;
     c.setLineDash([6*sx,4*sx]);c.beginPath();c.moveTo(margin,sea);c.lineTo(w-margin,sea);
     c.strokeStyle='#6bdaffbf';c.lineWidth=sx;c.stroke();c.setLineDash([]);
   }
   if(v.focus!=null&&v.focus>=0){
     const x=xz?v.focus%n:floor(v.focus/n);
     if(index(x)===v.focus){
       c.fillStyle='#ffe299';c.fillRect(margin+(x+.5)*d-1,margin,2,height);
     }
   }
   return (x,y)=>{
     const u=floor((x*w-margin)/d),b=floor((base-y*h)/unit)+g.minY;
     return u>=0&&u<n&&b>=g.minY&&b<g.maxY?{index:index(u),y:b}:null;
   };
 }
 function drawNoise(canvas,m,view,raw=false){
   const {g}=m,w=canvas.width,h=canvas.height,c=canvas.getContext('2d');
   const sx=raw?1:w/viewWidth(canvas),keys=Object.keys(g.noise),num=keys.length;
   const margin=raw?12:canvas.clientWidth?Math.min(60*sx,h*.18):26*sx,gap=12*sx,label=22*sx;
   const cols=max(1,min(max(1,num),round(Math.sqrt(num*w/h*.88))));
   const rows=max(1,ceil(num/cols)),side=min((w-(cols+1)*gap)/cols,(h-margin*2-(rows-1)*gap)/rows-label);
   c.fillStyle='#11161d';c.fillRect(0,0,w,h);
   if(!num){c.fillStyle='#abb9c7';c.textAlign='center';c.font='14px sans-serif';c.fillText('此样本未记录噪声图层',w/2,h/2);}
   const cells=[];if(side<1)return ()=>null;
   const x0=(w-cols*(side+gap)+gap)/2,y0=(h-rows*(side+label+gap)+gap)/2;
   c.imageSmoothingEnabled=true;
   for(const [i,key] of keys.entries()){
     const x=x0+i%cols*(side+gap),y=y0+floor(i/cols)*(side+label+gap);
     c.drawImage(plot(m,{},key),x,y,side,side);
     c.font='500 '+round(12*sx)+'px Segoe UI,Microsoft YaHei';c.fillStyle='#dce5ee';c.textAlign='left';
     c.fillText((W.layerNames[key]||key)+(m.layerY?.[key]!=null?'  ·  Y '+m.layerY[key]:''),x,y+side+15*sx,side*.94);
     if(side>155*sx&&W.layerNames[key]&&m.layerY?.[key]==null){
       c.fillStyle='#92a5b6';c.textAlign='right';c.font=round(11*sx)+'px Consolas,monospace';
       c.fillText(key,x+side,y+side+15*sx);
     }
     cells.push({key,x,y,side});
   }
   return (u,v)=>cells.find(c=>u*w>=c.x&&u*w<c.x+c.side&&v*h>=c.y&&v*h<c.y+c.side+label);
 }
 root.WorldMaps={scale,drawMap,drawSlice,drawNoise,plot};
})(globalThis);
