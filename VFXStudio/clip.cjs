'use strict';
const zlib=require('node:zlib');
globalThis.StudioCore=require('../studio_common/core.js');
globalThis.VFXStudio=require('./engine.js');
require('../studio_common/view.js');
require('./renderer.js');

// No renderer, DOM, game paths or executable asset expressions enter the clip.
const MAX_BYTES=64*1024*1024;
class Writer {
  constructor(){this.buf=Buffer.alloc(65536);this.size=0;}
  reserve(n){
    const end=this.size+n;
    if(end>MAX_BYTES)throw Error('Clip exceeds 64 MiB. Shorten the effect, use fewer substeps, or split the shot.');
    if(end<=this.buf.length)return;
    const next=Buffer.alloc(Math.min(MAX_BYTES,this.buf.length*2));this.buf.copy(next);this.buf=next;
  }
  int(v){this.reserve(4);this.buf.writeInt32BE(v,this.size);this.size+=4;}
  byte(v){this.reserve(1);this.buf[this.size++]=v;}
  string(s){
    const b=Buffer.from(s,'ascii');this.reserve(2+b.length);
    this.buf.writeUInt16BE(b.length,this.size);this.size+=2;b.copy(this.buf,this.size);this.size+=b.length;
  }
  floatArray(values){
    this.reserve(values.length*4);
    for(const x of values){
      if(!Number.isFinite(Math.fround(x)))throw Error('Non-finite geometry in clip');
      this.buf.writeFloatBE(x,this.size);this.size+=4;
    }
  }
}
class Surface {
  constructor(rec,mode){this.rec=rec;this.mode=mode;}
  tri(p,q,r,c,a=1){this.rec.emit(this.mode,0,c,a,[...p,...q,...r]);}
  quad(p,q,r,s,c,a=1){this.rec.emit(this.mode,1,c,a,[...p,...q,...r,...s]);}
  box(x,y,z,w,h,d,c,a=1){this.rec.emit(this.mode,2,c,a,[x,y,z,w,h,d]);}
  tube(p,q,r,c,a=1,sides=5,taper=1){this.rec.emit(this.mode,3,c,a,[...p,...q,r,sides,taper]);}
}
class Recorder extends VFXGeometry {
  constructor(out){
    super();this.out=out;this.solid=new Surface(this,0);this.alpha=new Surface(this,1);this.light=new Surface(this,2);
  }
  emit(mode,code,tint,alpha,values){
    if(alpha<=0)return;
    this.out.byte(this.track);this.out.byte(mode);this.out.byte(code);
    this.out.floatArray([...tint,alpha,...values]);this.n++;
  }
  billboard(p,r,tint,a,kind,angle=0,x=0,y=0,z=0){this.emit(2,4,tint,a,[...p,r,kind,angle,x,y,z]);}
  strip(p,q,width,k,a){this.emit(2,5,k,a,[...p,...q,width]);}
  distort(p,r,amount){this.emit(2,6,[1,1,1],amount,[...p,r]);}
}
module.exports=function bake(scene,{substeps=1}={}){
  VFXStudio.validate(scene);
  StudioCore.check.number(substeps,'substeps',1,8,true);
  const frames=1+scene.duration*substeps;
  if(frames>20001)throw Error('Bake at most 20,001 samples per clip');
  const out=new Writer(),rec=new Recorder(out);
  const markers=VFXStudio.markers(scene,-1,scene.duration);
  out.int(0x56465831);out.string(scene.id);out.int(scene.duration);out.byte(substeps);
  out.byte(scene.tracks.length);
  for(const t of scene.tracks){out.string(t.id);out.string(t.kind);out.string(t.bind??'root');}
  out.int(markers.length);
  for(const m of markers){out.int(m.tick);out.string(m.id);out.string(m.event);}
  out.int(frames);
  let peak=0,total=0;
  for(let i=0;i<frames;i++){
    const state=VFXStudio.sample(scene,i/substeps);
    rec.n=0;
    const countAt=out.size;out.int(0);
    for(const item of state.tracks){
      rec.track=scene.tracks.findIndex(t=>t.id===item.id);
      rec.renderTrack(scene.tracks[rec.track],item,state);
    }
    out.buf.writeInt32BE(rec.n,countAt);peak=Math.max(peak,rec.n);total+=rec.n;
  }
  const packed=zlib.gzipSync(out.buf.subarray(0,out.size),{level:6});
  return {id:scene.id,format:'VFX1',ticks:scene.duration,substeps,frames,markers,total,peak,
          rawBytes:out.size,bytes:packed.length,data:packed.toString('base64')};
};
