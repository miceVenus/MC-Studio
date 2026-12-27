(function(root){
  'use strict';
  const C=root.StudioCore,I=root.StudioInterface;
  const {TAU,rad,color,clamp,lerp,smooth,mix,mul,norm,dot,add,sub,cross}=C;
  const {cos,sin,min,max}=Math;
  const identity={position:[0,0,0],basis:[[1,0,0],[0,1,0],[0,0,1]]};
  function vector(transform,p){
    const [r,u,f]=transform.basis;
    return add(add(mul(r,p[0]),mul(u,p[1])),mul(f,p[2]));
  }
  function point(transform,p){
    return add(transform.position,vector(transform,mul(p,1/16)));
  }
  function keyframe(clip,bone,time){
    const keys=clip.tracks[bone],values=[0,0,0,0,0,0,1,1,1];
    if(!keys?.length)return values;
    if(clip.loop)time%=clip.length;
    let i=0;
    while(i<keys.length-1&&keys[i+1][0]<=time)i++;
    const a=keys[i],b=keys[i+1]??a,u=clamp((time-a[0])/(b[0]-a[0]||1));
    for(let j=1;j<a.length;j++)values[j-1]=lerp(a[j],b[j],clip.curve==='linear'?u:smooth(u));
    return values;
  }
  function rigAt(rig,clip,tick){
    const poses=new Map();
    for(const b of rig.bones){
      const parent=poses.get(b.parent)??identity;
      const f=keyframe(rig.clips[clip],b.name,tick);
      const [x,y,z]=add(b.rotate,f.slice(3,6)).map(rad);
      const a=sin(x),h=sin(y),c=sin(z),u=cos(x),v=cos(y),w=cos(z);
      const axes=[[v*w,v*c,-h],[w*h*a-c*u,c*h*a+w*u,v*a],[w*h*u+c*a,c*h*u-w*a,v*u]];
      poses.set(b.name,{position:point(parent,add(b.pivot,f)),
        basis:axes.map((axis,i)=>mul(vector(parent,axis),f[6+i]))});
    }
    return poses;
  }
  const faces=[[0,1,3,2],[4,6,7,5],[0,4,5,1],[2,3,7,6],[0,2,6,4],[1,5,7,3]];
  function surface(mesh,pose,b,palette){
    const paint=palette[b.material],rgb=color(paint.color);
    const vertices=[];
    for(let i=0;i<8;i++){
      const v=b.center.map((value,j)=>value+((i>>j&1)-.5)*b.size[j]);
      vertices.push(point(pose,v));
    }
    const normals=[mul(pose.basis[2],-1),pose.basis[2],mul(pose.basis[1],-1),pose.basis[1],mul(pose.basis[0],-1),pose.basis[0]];
    for(let j=0;j<6;j++){
      const n=norm(normals[j]);
      const light=clamp(.66+dot(n,[-.29,.42,.28])+.6*paint.glow,.31,1.46);
      const [a,c,d,e]=faces[j];
      mesh.quad(vertices[a],vertices[c],vertices[d],vertices[e],mul(rgb,light));
    }
  }
  function circle(mesh,center,r,thick,shade,a,plane=0){
    let prev;
    for(let i=0;i<=44;i++){
      const theta=i*TAU/44;
      const p=add(center,plane===0?[cos(theta)*r,0,sin(theta)*r]:[cos(theta)*r,sin(theta)*r,0]);
      if(prev)mesh.tube(prev,p,thick,shade,a,4);
      prev=p;
    }
  }
  function projectedDistance(path,x,z){
    let low=Infinity;
    for(let i=1;i<path.length;i++){
      const a=path[i-1],b=path[i],dx=b[0]-a[0],dz=b[2]-a[2];
      const t=clamp(((x-a[0])*dx+(z-a[2])*dz)/(dx*dx+dz*dz||1));
      low=min(low,Math.hypot(a[0]+t*dx-x,a[2]+t*dz-z));
    }
    return low;
  }
  function footprint(contact){
    const mesh=new StudioView.Mesh();
    if(!contact)return mesh;
    const path=contact.region?.path??[contact.aim,contact.aim];
    const radius=contact.region?.radius??contact.radius;
    if(!(radius>0)||!path?.length)return mesh;
    const x0=min(...path.map(p=>p[0]))-radius,z0=min(...path.map(p=>p[2]))-radius;
    const x1=max(...path.map(p=>p[0]))+radius,z1=max(...path.map(p=>p[2]))+radius;
    const h=max(x1-x0,z1-z0)/92;
    const k=color('#ff8841'),edge=color('#ffd479');
    for(let x=x0;x<x1;x+=h)for(let z=z0;z<z1;z+=h){
      const d=projectedDistance(path,x+.5*h,z+.5*h);
      if(d>radius)continue;
      const outline=radius-d<h*1.45;
      mesh.quad([x,.008,z],[x+h,.008,z],[x+h,.008,z+h],[x,.008,z+h],outline?edge:k,outline?.98:.25);
    }
    return mesh;
  }
  class SocketPlayer extends VFXPlayer{
    constructor(canvas){super(canvas);this.setStage('grid');}
    character(pkg,seq,tick,model,markers){
      const t=clamp(tick,0,seq.length),i=Math.floor(t);
      const actual=lerp(seq.poseTicks[i],seq.poseTicks[i+1]??seq.poseTicks[i],t-i);
      const poses=rigAt(pkg.rig,seq.clip,actual);
      for(const bone of pkg.rig.bones){
        const pose=poses.get(bone.name);
        if(model&&model.revision===pkg.revision){
          for(const b of model.parts[bone.name]??[])surface(this.solid,pose,b,model.palette);
        }else{
          const p=poses.get(bone.parent)?.position??[0,0,0];
          this.solid.tube(p,pose.position,.032,color('#539fbb'),1,6);
          this.fleck(pose.position,.082,color('#90eaca'),1,1,4);
        }
      }
      if(markers)for(const value of Object.keys(pkg.aliases)){
        const b=I.poseAt(seq,pkg.aliases[value],tick);
        this.fleck(b.position,.048,color('#a4fff2'),.92,1.2,4);
      }
      return actual;
    }
    drawLink(pkg,program,scene,tick,s){
      const {seq,events}=program;
      this.cam=this.view.begin(s.camera,{sky:'#070d17',horizon:'#173747',near:16,far:31,bloom:.31,stars:.33,time:tick/20,vignette:.22});
      this.alpha.reset();this.solid.reset();this.light.reset();this.warp=[0,0,0,0];
      const poseTick=this.character(pkg,seq,tick,s.character?scene:null,s.pins);
      const selected=events.find(e=>e.cue.id===s.cue);
      const anchor=e=>I.poseAt(seq,e.alias,e.binding.mode==='follow'?tick:e.tick);
      const snap=selected?anchor(selected):null;
      const contact=seq.contact;
      const showing=s.danger&&contact&&tick>=contact.warningTick&&tick<contact.tick;
      if(showing&&this.current!==contact){
        this.current=contact;
        this.footprint=footprint(contact);
      }
      if(showing&&contact.region?.path){
        const r=contact.region;
        for(let i=0;i<r.path.length;i++){
          const p=r.path[i];
          if(i){
            const q=r.path[i-1];
            this.light.tube([p[0],.03,p[2]],[q[0],.03,q[2]],.024,color('#ffeab3'),.94,5);
            if(s.volume)this.light.tube(p,q,.014,color('#ffb159'),.83,4);
          }
          if(s.volume&&i%5===0){
            for(const plane of [0,1])circle(this.light,p,r.radius,.008,color('#ffb855'),.57,plane);
          }
        }
      }
      let count=0;
      const live=[];
      for(const row of events){
        if(tick<row.start||tick>=row.end||s.solo&&row!==selected)continue;
        const state=VFXStudio.sample(row.effect,tick-row.start,{anchors:{root:anchor(row)}});
        for(const track of state.tracks)this.renderTrack(row.effect.tracks.find(item=>item.id===track.id),track,state);
        count+=state.particles;live.push(row.cue.id);
      }
      if(snap&&s.axes){
        for(let i=0;i<3;i++){
          const tip=add(snap.position,mul(snap.basis[i],.68)),k=color(['#ff6565','#78ed9a','#5696ff'][i]);
          this.light.tube(snap.position,tip,.015,k,1,5);
          this.fleck(tip,.039,k,1,.3,2);
        }
      }
      this.view.draw(this.floor);this.view.draw(this.solid);
      if(showing)this.view.draw(this.footprint,1);
      this.view.draw(this.alpha,1);this.view.draw(this.light,2);
      const metrics=this.view.end(this.warp);
      return {metrics,live,particleCount:count,poseTick,anchor:snap,projected:snap?this.cam.project(snap.position):null,
              contact:showing?contact:null};
    }
  }
  root.SocketPlayer=SocketPlayer;
  root.SocketGeometry={rigAt,projectedDistance};
})(globalThis);
