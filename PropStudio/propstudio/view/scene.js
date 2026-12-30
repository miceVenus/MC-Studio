/* Document projection. Source arrays stay in bind space, even while the cursor is on a key frame. */
"use strict";
const PropScene = (() => {
  const {add,sub,rad,clamp,lerp,smooth} = StudioCore;
  const faces = ["north","east","south","west","up","down"];
  const full = [0,0,0,16,16,16];
  const boot = JSON.parse(document.querySelector("#boot").textContent);
  const clone = x => structuredClone(x);
  const selector = props => Object.keys(props).sort().map(k=>k+"="+props[k]).join(",");
  const matches = (props,when) => Object.entries(when||{}).every(([k,v])=>String(v)===props[k]);
  const title = (spec,id) => spec.names?.zh_cn || spec.names?.en_us || id;
  const customFields = "model collision outline properties variants facing waterlogged mount components regions sockets bones clips tint bounce".split(" ");
  const formOf = d => d.template || (customFields.some(k=>Object.hasOwn(d,k))?"custom":"block");

  function domains(spec,form) {
    if(form!=="custom") return boot.native[form] || {};
    const c=spec.components||{}, result={};
    if(spec.facing??(spec.mount==="wall")) result.facing=["south","west","north","east"];
    if(spec.waterlogged) result.waterlogged=["false","true"];
    for(const [k,v] of Object.entries(spec.properties||{})) result[k]=v.map(String);
    if(c.switch) result[c.switch.property||"lit"]??=c.switch.initial?["true","false"]:["false","true"];
    if(c.consume) result.bites=Array.from({length:c.consume.servings+1},(_,i)=>String(i));
    for (const part of Object.values(c.motion?.parts || {main:c.motion})) {
      if(part?.collision) result[part.collision.property||"open"]??=["false","true"];
    }
    return result;
  }
  function entries(doc) {
    const all=[], seen=new Set();
    function insert(key,src,d,family=null,part=null) {
      const form=formOf(d);
      if(!key || seen.has(key)) throw Error("重复或空的方块 ID  "+key);
      if(form!=="custom" && !Object.hasOwn(boot.native, form)) throw Error("未知方块模板  "+form);
      seen.add(key);
      const familyName=family?title(doc.families[family],family)+boot.names[part]:key;
      const label=title(src,familyName);
      const props=domains(d,form);
      const count=Object.values(props).reduce((p,v)=>p*v.length,1);
      const level=d.components?.motion?"L2":(count>1||Object.keys(d.components||{}).length?"L1":"L0");
      all.push({key,src,d,form,family,part,level,count,props,label,custom:form==="custom"});
    }
    for(const [key,d] of Object.entries(doc.blocks||{})) insert(key,d,d);
    for(const [key,spec] of Object.entries(doc.families||{})) {
      const forms=Array.isArray(spec.forms)?Object.fromEntries(spec.forms.map(x=>[x,{}])):spec.forms;
      for(const [part,override] of Object.entries(forms)) {
        const texture=override.texture??forms[override.base]?.texture??spec.texture;
        const textures={...spec.textures,...override.textures};
        for(const k of [...faces,"side","top","bottom","end","lower","upper","item"]) {
          if(override[k]!==undefined) textures[k]=override[k];
        }
        insert(override.id||key+"_"+part,override,{...spec,...override,texture,textures,template:part},key,part);
      }
    }
    if(!all.length) throw Error("工程至少需要一个方块");
    return all;
  }

  function normalize(row,state={}) {
    return Object.fromEntries(Object.entries(row.props).map(([k,v])=>[k,v.includes(String(state[k]))?String(state[k]):v[0]]));
  }
  function rotation([x,y,z],angles) {
    const [rx,ry,rz]=angles.map(rad);
    const X=Math.cos(rx),x1=Math.sin(rx),Y=Math.cos(ry),y1=Math.sin(ry),Z=Math.cos(rz),z1=Math.sin(rz);
    const a=y*X-z*x1,b=y*x1+z*X,c=x*Y+b*y1;
    return [c*Z-a*z1,c*z1+a*Z,b*Y-x*y1];
  }
  function turn(p,angle) {
    let [x,y,z]=p;
    for(let i=0;i<(angle+4)%4;i++) [x,z]=[16-z,x];
    return [x,y,z];
  }
  function axisRotation(p,rot) {
    if(!rot?.angle) return p;
    const origin=rot.origin||[8,8,8], k="xyz".indexOf(rot.axis), a=[0,0,0];
    a[k]=rot.angle;
    let q=rotation(sub(p,origin),a);
    if(rot.rescale) q=q.map((v,i)=>i===k?v:v/Math.cos(rad(rot.angle)));
    return add(origin,q);
  }
  function sample(clip,name,tick) {
    const frames=clip?.tracks?.[name];
    if(!frames?.length) return [0,0,0,0,0,0];
    let idx=frames.findIndex(row=>row[0]>=tick);
    if(idx<=0) return (idx===0?frames[0]:frames.at(-1)).slice(1);
    const a=frames[idx-1], b=frames[idx];
    let t=clamp((tick-a[0])/(b[0]-a[0]));
    if(clip.curve!=="linear") t=smooth(t);
    return a.slice(1).map((n,k)=>lerp(n,b[k+1],t));
  }
  function boneTransforms(d,clip,tick) {
    const xf=new Map([[null,p=>p]]), path=new Set();
    function get(key) {
      if(!key) return xf.get(null);
      if(xf.has(key)) return xf.get(key);
      if(path.has(key)||path.size>=32) throw Error("骨骼父链异常  "+key);
      const def=d.bones?.[key];
      if(!def) throw Error("骨骼不存在  "+key);
      path.add(key);
      const parent=get(def.parent), p=def.pivot||[8,0,8], delta=sample(clip,key,tick);
      const shift=add(p,delta.slice(0,3)), angles=delta.slice(3);
      const fn=v=>parent(add(shift,rotation(sub(v,p),angles)));
      path.delete(key);
      xf.set(key,fn);
      return fn;
    }
    return get;
  }
  function defaultUV(b,side) {
    const [x,y,z,u,v,w]=b;
    const uv={
      up:[x,z,u,w],down:[x,16-w,u,16-z],
      north:[16-u,16-v,16-x,16-y],south:[x,16-v,u,16-y],
      west:[z,16-v,w,16-y],east:[16-w,16-v,16-z,16-y]
    }[side];
    for(let i=0;i<2;i++){
      const len=Math.min(16,uv[i+2]-uv[i]);
      uv[i]=clamp(uv[i],0,16-len);uv[i+2]=uv[i]+len;
    }
    return uv;
  }
  function resolved(row,state) {
    const d={...row.d,textures:{...row.d.textures}}, owners={};
    const rules=(row.d.variants||[]).map((v,i)=>({v,i})).filter(({v})=>matches(state,v.when));
    rules.sort((a,b)=>Object.keys(a.v.when).length-Object.keys(b.v.when).length);
    for(const {v,i} of rules) for(const [k,val] of Object.entries(v)) if(k!=="when") {
      d[k]=k==="textures"?{...d.textures,...val}:val;
      owners[k]=i;
    }
    return {d,owners};
  }
  function standard(row,d,state,outline) {
    const f=row.form;
    const cube=(box,texture="all",props={})=>({box,texture,...props});
    if(["block","bricks","pillar","slab","stairs"].includes(f)) {
      return outline.map(box=>{
        const slots={};
        for(const side of faces) {
          const axis={east:"x",west:"x",south:"z",north:"z",down:"y",up:"y"}[side];
          let k=side;
          if(f==="pillar") k=axis===state.axis?"end":"side";
          if(f==="slab"||f==="stairs") k=side==="up"?"top":side==="down"?"bottom":"side";
          slots[side]=d.textures[k]!==undefined?k:"all";
        }
        return cube(box,"all",{faces:slots});
      });
    }
    if(f==="door") return [cube(outline[0],state.half)];
    if(f==="plant") return [-45,45].map(angle=>cube([0,0,7.98,16,16,8.02],"all",{rotation:{angle,axis:"y"}}));
    if(f==="fence") {
      const result=[cube([6,0,6,10,16,10])];
      for(let dir=0;dir<4;dir++) if(state[faces[dir]]==="true") {
        for(const y of [6,12]) result.push(cube([7,y,0,9,y+3,6],"all",{turns:dir}));
      }
      return result;
    }
    if(f==="fence_gate") {
      const turns=faces.indexOf(state.facing), y=state.in_wall==="true"?-3:0;
      const result=[];
      for(const x of [0,14]) {
        result.push(cube([x,y+5,7,x+2,y+16,9],"all",{turns}));
        for(const h of [6,12]) {
          const a=x===0?2:8;
          result.push(cube(state.open==="true"?[x,y+h,9,x+2,y+h+3,15]:[a,y+h,7,a+6,y+h+3,9],"all",{turns}));
        }
      }
      return result;
    }
    return outline.map(box=>cube(box));
  }
  function scene(row,props,clipName,tick,reverse=false) {
    const state=normalize(row,props), motion=row.d.components?.motion;
    for (const part of Object.values(motion?.parts || {main:motion})) {
      if(part?.collision && part.clip===clipName)
        state[part.collision.property||"open"]=String((reverse?Math.ceil(tick):tick)>=part.collision.open_from);
    }
    const {d,owners}=resolved(row,state);
    const fixed=(d.model||[]).filter(c=>!c.bone).map(c=>c.box);
    const [collision,outline]=row.custom ? [d.collision??(d.model?fixed:[full]),d.outline??(d.model?fixed:[full])]
        :boot.registry[row.form][selector(state)];
    const model=row.custom ? (d.model||[{box:full}]):standard(row,d,state,outline);
    const angle=row.custom && state.facing ? faces.indexOf(state.facing)-2:0;
    const clip=d.clips?.[clipName], bone=boneTransforms(d,clip,tick);
    const transform=(def={})=>{
      const local=bone(def.bone);
      return p=>turn(local(axisRotation(p,def.rotation)),angle+(def.turns||0));
    };
    const objects=[];
    function object(group,index,source,box,def={},name=null) {
      if(!Array.isArray(box)||box.length!==6||!box.every(Number.isFinite)) throw Error("缺少盒子坐标  "+group+" "+index);
      objects.push({group,index,source,box,xf:transform(def),name:name??def.id??group+" "+(index+1),def});
    }
    model.forEach((c,i)=>object("model",i,c,c.box,c));
    collision.forEach((b,i)=>object("collision",i,b,b,{},"碰撞盒 "+(i+1)));
    outline.forEach((b,i)=>object("outline",i,b,b,{},"选框 "+(i+1)));
    for(const [name,r] of Object.entries(d.regions||{})) {
      if(matches(state,r.when)) object("regions",name,r,r.box,r,name);
    }
    for(const [name,r] of Object.entries(d.sockets||{})) {
      const p=r.pos;
      object("sockets",name,r,[...p.map(v=>v-.25),...p.map(v=>v+.25)],r,name);
    }
    return {row,state,d,owners,objects,angle,clip,transform};
  }
  return {boot,faces,full,clone,selector,title,entries,normalize,turn,sample,scene,defaultUV,axisRotation,rotation};
})();
