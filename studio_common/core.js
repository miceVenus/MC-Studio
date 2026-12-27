/* Shared numeric conventions. No DOM, eval or runtime packages. */
(function (root) {
  "use strict";
  const clamp = (v,a=0,b=1) => Math.max(a,Math.min(b,v));
  const lerp = (a,b,t) => a+(b-a)*t;
  const smooth = t => (t=clamp(t),t*t*(3-2*t));
  const mix = (a,b,t) => [lerp(a[0],b[0],t),lerp(a[1],b[1],t),lerp(a[2],b[2],t)];
  const mul = (v,n) => [v[0]*n,v[1]*n,v[2]*n];
  const add = (a,b) => [a[0]+b[0],a[1]+b[1],a[2]+b[2]];
  const sub = (a,b) => [a[0]-b[0],a[1]-b[1],a[2]-b[2]];
  const cross = (a,b) => [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
  const dot = (a,b) => a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
  const norm = a => mul(a,1/(Math.hypot(...a)||1));
  const rad = a => a*Math.PI/180;
  const color = s => Array.isArray(s) ? s : [1,3,5].map(i=>parseInt(s.slice(i,i+2),16)/255);
  const hex = c => '#'+c.map(v=>Math.round(255*clamp(v)).toString(16).padStart(2,'0')).join('');
  function hash(s) {
    let val=2166136261;
    for (const c of String(s)) val=Math.imul(val^c.charCodeAt(0),16777619);
    return val>>>0;
  }
  function random(seed) {
    let n=seed|0;
    return function() {
      n=(n+0x6D2B79F5)|0;
      let t=Math.imul(n^(n>>>15),1|n);
      t=(t+Math.imul(t^(t>>>7),61|t))^t;
      return ((t^(t>>>14))>>>0)/4294967296;
    };
  }
  function requireField(ok,path,reason) {
    if (!ok) {
      const e=new Error(path+' · '+reason);
      e.path=path;
      throw e;
    }
  }
  const obj=x=>x!==null&&typeof x==='object'&&!Array.isArray(x);
  const check={
    ok:requireField,
    object(o,keys,path) {
      requireField(obj(o),path,'需要一个对象');
      const known=keys.split(' ');
      for (const k of Object.keys(o)) requireField(known.includes(k),path+'.'+k,'未知字段');
    },
    number(v,path,min=-1e6,max=1e6,integer=false) {
      requireField(Number.isFinite(v)&&v>=min&&v<=max&&(!integer||Number.isSafeInteger(v)),path,
        '需要 '+min+' 到 '+max+' 之间的'+(integer?'整数':'数值'));
    },
    vec(v,path,min=-1e6,max=1e6,n=3,integer=false) {
      requireField(Array.isArray(v)&&v.length===n,path,'需要 '+n+' 个分量');
      v.forEach((x,i)=>this.number(x,path+'['+i+']',min,max,integer));
    },
    color(c,path) { requireField(typeof c==='string'&&/^#[0-9a-f]{6}$/i.test(c),path,'需要 #RRGGBB 颜色'); },
    choice(v,values,path) { requireField(values.includes(v),path,'可选值 '+values.join(' / ')); },
    id(v,path) { requireField(typeof v==='string'&&/^[a-z][a-z0-9_.-]{0,63}$/.test(v),path,'无效标识符'); },
    text(v,path,max=80) { requireField(typeof v==='string'&&v.trim()&&v.length<=max,path,'需要 1–'+max+' 个字符'); },
    seed(v,path='seed') {
      requireField(Number.isSafeInteger(v) || (typeof v==='string'&&/^-?(0|[1-9]\d{0,18})$/.test(v)),path,'请使用整数或十进制种子字符串');
      requireField(BigInt(v)>=-(1n<<63n)&&BigInt(v)<(1n<<63n),path,'种子超出有符号 64 位范围');
    },
    resource(v,path='id') {
      requireField(typeof v==='string'&&/^[a-z][a-z0-9_.-]*:[a-z0-9_-]+([/.][a-z0-9_-]+)*$/.test(v)&&v.length<=120,path,'需要 namespace:path 形式的资源名');
    },
    camera(v,path='camera') {
      this.object(v,'target yaw pitch distance fov',path);
      this.vec(v.target,path+'.target',-3.1e7,3.1e7);
      this.number(v.yaw,path+'.yaw',-3600,3600);
      this.number(v.pitch,path+'.pitch',-89,89);
      this.number(v.distance,path+'.distance',.1,1e7);
      this.number(v.fov,path+'.fov',8,125);
    }
  };
  function basis(cam,aspect) {
    const a=rad(cam.yaw),p=rad(cam.pitch),r=[Math.cos(a),0,-Math.sin(a)];
    const dir=[-Math.sin(a)*Math.cos(p),-Math.sin(p),-Math.cos(a)*Math.cos(p)];
    const up=cross(r,dir),eye=sub(cam.target,mul(dir,cam.distance));
    const slope=Math.tan(rad(cam.fov)*.5);
    return {r,up,eye,dir,slope,project(point) {
      const v=sub(point,eye),z=dot(v,dir);
      return [.5+.5*dot(v,r)/(slope*z*aspect),.5-.5*dot(v,up)/(slope*z),z];
    }};
  }
  const api={TAU:Math.PI*2,clamp,lerp,smooth,mix,mul,add,sub,cross,dot,norm,rad,color,hex,hash,random,check,basis,obj};
  if (typeof module!=='undefined') module.exports=api;
  else root.StudioCore=api;
})(globalThis);
