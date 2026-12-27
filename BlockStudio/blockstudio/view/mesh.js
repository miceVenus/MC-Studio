"use strict";
const data = JSON.parse(document.getElementById("scene").textContent);
const [sx, sy, sz] = data.size, plane = sx * sz, volume = plane * sy;
const directions = [[1,0,0],[-1,0,0],[0,1,0],[0,-1,0],[0,0,1],[0,0,-1]];
const add = (a,b) => a.map((v,i)=>v+b[i]);
const sub = (a,b) => a.map((v,i)=>v-b[i]);
const mul = (a,k) => a.map(v=>v*k);
const dot = (a,b) => a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
const cross = (a,b) => [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]];
const norm = a => mul(a, 1/(Math.hypot(...a)||1));
const clamp = (v,a,b) => Math.min(b,Math.max(a,v));
const rgb = hex => [1,3,5].map(i=>parseInt(hex.slice(i,i+2),16)/255);
const indexOf = (x,y,z) => (y*sz+z)*sx+x;
const xyz = i => [i%sx,Math.floor(i/plane),Math.floor(i/sx)%sz];
const inside = (x,y,z) => x>=0 && x<sx && y>=0 && y<sy && z>=0 && z<sz;
const materials = [null, ...data.palette];
// Even a very wide scene may consist of just two distant objects.
const dense=volume<=4194304;
const grid = dense ? new Uint32Array(volume) : Object.create(null);
const owner = dense ? new Uint16Array(volume) : Object.create(null);
for (let i=0; i<data.runs.length; i+=4) {
  const start = data.runs[i], end = start + data.runs[i+1];
  if(dense){
    grid.fill(data.runs[i+2]+1, start, end);
    owner.fill(data.runs[i+3], start, end);
  }else for(let j=start;j<end;j++){
    grid[j]=data.runs[i+2]+1; owner[j]=data.runs[i+3];
  }
}
let cap = sy - 1, focusGroup = "";
let crop=[0,0,0,sx-1,sy-1,sz-1];
function inCrop(x,y,z){
  return x>=crop[0]&&y>=crop[1]&&z>=crop[2]&&x<=crop[3]&&y<=crop[4]&&z<=crop[5]&&y<=cap;
}
function* visible(){
  for(let r=0;r<data.runs.length;r+=4){
    const start=data.runs[r],end=start+data.runs[r+1];
    if(start>=(cap+1)*plane) break;
    if(focusGroup && !visibleGroups.has(data.runs[r+3]))continue;
    for(let i=start;i<end;i++) if(inCrop(...xyz(i))) yield i;
  }
}
const visibleGroups = new Set();
function selectGroup(name) {
  focusGroup = name;
  visibleGroups.clear();
  data.owners.forEach((v,i) => {if (!name || v === name || v.startsWith(name+"/")) visibleGroups.add(i);});
}
selectGroup("");
function at(x,y,z) {
  if (!inCrop(x,y,z)) return 0;
  const i = indexOf(x,y,z);
  return focusGroup && !visibleGroups.has(owner[i]) ? 0 : grid[i];
}
const blocked = (x,y,z) => !!materials[at(x,y,z)]?.full;
function field() {
  // Unit falloff at every face, through open cells. We keep this independent of the sun.
  const light = dense ? new Uint8Array(volume) : Object.create(null);
  const buckets = Array.from({length:16},()=>[]);
  for (const i of visible()) {
    const level = materials[grid[i]]?.light || 0;
    if(level && (!focusGroup || visibleGroups.has(owner[i]))) {
      light[i] = level; buckets[level].push(i);
    }
  }
  for (let level=15;level>1;level--) for (let i of buckets[level]) {
    if(light[i] !== level) continue;
    const [x,y,z] = xyz(i);
    for (const [dx,dy,dz] of directions) {
      const a=x+dx,b=y+dy,c=z+dz, j=indexOf(a,b,c);
      if (!inCrop(a,b,c) || light[j]>=level-1 || blocked(a,b,c)) continue;
      light[j] = level-1;
      buckets[level-1].push(j);
    }
  }
  return light;
}
function prep(mat) {
  mat.rgb = rgb(mat.color);
  mat.geometry = [];
  for (const [vs,uv,slot,cull,tint,alt] of mat.faces) {
    const vertices = [0,3,6,9].map(i=>vs.slice(i,i+3).map(x=>x/16));
    const n = norm(cross(sub(vertices[1],vertices[0]),sub(vertices[2],vertices[0])));
    if (dot(n,n)<.1) continue;
    const ink = alt ? rgb(alt) : slot===-1 || tint ? mat.rgb : [1,1,1];
    mat.geometry.push({vertices,n,uv,slot,cull,ink});
  }
}
data.palette.forEach(prep);

const STRIDE = 19;
class BufferBuilder {
  constructor() {
    this.array = new Float32Array(STRIDE*4096); this.size=0;
    this.ids=[]; this.normals=[];
  }
  record(index,n) {
    this.ids.push(index+1);
    const unit=x=>Math.round(clamp(x,-1,1)*511)+511;
    this.normals.push(unit(n[0])+(unit(n[1])<<10)+(unit(n[2])<<20));
  }
  push(x,y,z,n,u,v,ink,slot,ao,light,opacity,glow,style,noise,exposure) {
    if(this.size+STRIDE>this.array.length) {
      if(this.size>=4000000*STRIDE) throw Error("可见面过多，请分组或分层预览。");
      const bigger=new Float32Array(this.array.length*2);
      bigger.set(this.array);
      this.array=bigger;
    }
    const a=this.array; let i=this.size;
    a[i++]=x; a[i++]=y; a[i++]=z;
    a[i++]=n[0]; a[i++]=n[1]; a[i++]=n[2];
    a[i++]=u; a[i++]=v;
    a[i++]=ink[0]; a[i++]=ink[1]; a[i++]=ink[2];
    a[i++]=slot; a[i++]=ao; a[i++]=light; a[i++]=opacity;
    a[i++]=glow; a[i++]=style; a[i++]=noise;a[i++]=exposure;
    this.size=i;
  }
  finish() {return {vertices:this.array.subarray(0,this.size),ids:new Uint32Array(this.ids),
                    normals:new Uint32Array(this.normals)};}
}
function makeMesh() {
  const opaque = new BufferBuilder(), alpha = new BufferBuilder(), light = field();
  // Sparse column heights and nearby openings approximate indirect skylight.
  const roof=new Int16Array(plane);
  for(const i of visible())if(materials[grid[i]].full)roof[i%plane]=1+Math.floor(i/plane);
  const clear=(x,y,z)=>x<0||x>=sx||z<0||z>=sz||roof[z*sx+x]<=y?1:0;
  function exposure(x,y,z){
    if(clear(x,y,z))return 1;
    let sum=0;
    for(let d=1;d<=9;d*=3){
      sum+=clear(x+d,y,z)+clear(x-d,y,z)+clear(x,y,z+d)+clear(x,y,z-d);
    }
    return sum/13;
  }
  let count=0;
  const solid = (x,y,z) => Number(blocked(x,y,z));
  for (const i of visible()) {
    const id=grid[i];
    if(!id || (focusGroup && !visibleGroups.has(owner[i]))) continue;
    if(!materials[id].opacity)continue;
    ++count;
    const [x,y,z]=xyz(i), mat=materials[id], buf=mat.opacity<1 ? alpha : opaque;
    const variation=((Math.imul(x,73856093)^Math.imul(y,19349663)^Math.imul(z,83492791))>>>0)%239 / 239;
    const style=mat.water?2:mat.wood?1:mat.leaves?3:0;
    const stacked=mat.water && materials[at(x,y+1,z)]?.water;
    for(const f of mat.geometry) {
      // A lowered fluid surface has no cullface. It disappears under another water cell.
      if(stacked && f.n[1]>.999) continue;
      let front=light[i]||0, a=x,b=y,c=z;
      if(f.cull>=0) {
        const d=directions[f.cull];
        a+=d[0]; b+=d[1]; c+=d[2];
        const other=at(a,b,c);
        if(other && (materials[other].full || (other===id && mat.merge)
           || (mat.water && materials[other].water))) continue;
        if(inside(a,b,c)) front=Math.max(front,light[indexOf(a,b,c)]||0);
      }
      const sky=exposure(a,b,c);
      buf.record(i,f.n);
      for(let k=0;k<4;k++) {
        const v=f.vertices[k];
        let ao=1;
        if(f.cull>=0) {
          const ax=v[0]>.5?1:-1, ay=v[1]>.5?1:-1, az=v[2]>.5?1:-1;
          let s,t,u;
          if(f.cull<2) {s=solid(a,b+ay,c);t=solid(a,b,c+az);u=solid(a,b+ay,c+az);}
          else if(f.cull<4){s=solid(a+ax,b,c);t=solid(a,b,c+az);u=solid(a+ax,b,c+az);}
          else{s=solid(a+ax,b,c);t=solid(a,b+ay,c);u=solid(a+ax,b+ay,c);}
          ao=1-(s&&t?3:s+t+u)*.087;
        }
        buf.push(x+v[0],y+(stacked&&v[1]>0?1:v[1]),z+v[2],f.n,f.uv[k*2]/16,f.uv[k*2+1]/16,
                 f.ink,f.slot,ao,front/15,mat.opacity,mat.light/15,style,variation,sky);
      }
    }
  }
  return {opaque:opaque.finish(),alpha:alpha.finish(),count};
}
function textureAtlas(images) {
  const columns = Math.ceil(Math.sqrt(Math.max(1,images.length)));
  const unit = Math.min(columns>20?64:128,2**Math.ceil(Math.log2(Math.max(16,...images.map(img=>Math.min(img.width,img.height))))));
  const pad=unit/4, stride=unit+pad*2;
  const atlas = document.createElement("canvas");
  atlas.width=atlas.height=columns*stride;
  const ctx=atlas.getContext("2d");
  ctx.imageSmoothingEnabled=false;
  images.forEach((img,i)=>{
    const x=(i%columns)*stride+pad, y=Math.floor(i/columns)*stride+pad;
    // For animated vertical strips use the first frame.
    ctx.drawImage(img,0,0,img.width,Math.min(img.height,img.width),x,y,unit,unit);
    // Keep one full texel of duplicated border at the coarsest mip level.
    ctx.drawImage(atlas,x,y,1,unit,x-pad,y,pad,unit);
    ctx.drawImage(atlas,x+unit-1,y,1,unit,x+unit,y,pad,unit);
    ctx.drawImage(atlas,x-pad,y,stride,1,x-pad,y-pad,stride,pad);
    ctx.drawImage(atlas,x-pad,y+unit-1,stride,1,x-pad,y+unit,stride,pad);
  });
  return {atlas,columns,unit};
}
