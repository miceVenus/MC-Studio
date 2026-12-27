// Same bounded instructions as molang.py. Only numeric operations are allowed.
const functions={
 'neg':a=>-a,'!':a=>!a,sin:a=>Math.sin(a*Math.PI/180),cos:a=>Math.cos(a*Math.PI/180),
 asin:a=>Math.asin(Math.max(-1,Math.min(1,a)))*180/Math.PI,
 acos:a=>Math.acos(Math.max(-1,Math.min(1,a)))*180/Math.PI,
 atan:a=>Math.atan(a)*180/Math.PI,atan2:(a,b)=>Math.atan2(a,b)*180/Math.PI,
 abs:Math.abs,sqrt:a=>Math.sqrt(Math.max(0,a)),floor:Math.floor,ceil:Math.ceil,round:Math.round,trunc:Math.trunc,
 '+':(a,b)=>a+b,'-':(a,b)=>a-b,'*':(a,b)=>a*b,'/':(a,b)=>b?a/b:0,'%':(a,b)=>b?a%b:0,
 '<':(a,b)=>a<b,'>':(a,b)=>a>b,'<=':(a,b)=>a<=b,'>=':(a,b)=>a>=b,
 '==':(a,b)=>a===b,'!=':(a,b)=>a!==b,'&&':(a,b)=>!!(a&&b),'||':(a,b)=>!!(a||b),
 min:(a,b)=>Math.min(a,b),max:(a,b)=>Math.max(a,b),pow:(a,b)=>Math.pow(a,b),
 '?':(a,b,c)=>a?b:c,lerp:(a,b,c)=>a+(b-a)*c,clamp:(a,b,c)=>Math.min(Math.max(a,b),c)
};
function runCode(code,q){
 const stack=[];
 for(const tok of code){
    if(tok.startsWith('#'))stack.push(Number(tok.slice(1)));
    else if(tok.startsWith('@'))stack.push(q[tok.slice(1)]??0);
    else {
       const op=functions[tok],v=Number(op(...stack.splice(-op.length)));
       stack.push(Number.isFinite(v)?v:0)
    }
 }
 return stack[0]
}
const inputs={};
function dynamicDelta(ds,key,time){
 if(!ds)return key;
 const speed=inputs.ground_speed??0;
 const q={health:20,max_health:20,is_on_ground:1,life_time:time/20,is_moving:+(speed>0),
    modified_distance_moved:speed*time/20,limb_swing:speed*time/5,limb_swing_amount:Math.min(1,speed/4),
    ...inputs,anim_time:time/20};
 if(key.length===6)key.push(1,1,1);
 for(const d of ds){
    const at=i=>{
       const w=d.weights[Math.min(i,d.weights.length-1)];
       let sum=0;
       for(let k=0;k<w.length;k+=2)sum+=w[k+1]*runCode(d.programs[w[k]],q);
       return sum
    };
    const i=Math.floor(time),axis=d.axis;
    let v=at(i);
    if(time!==i&&d.weights.length>1)v+=(at(i+1)-v)*(time-i);
    if(!Number.isFinite(v))v=axis>=6?1:0;
    key[axis]=axis>=6?Math.max(.0001,Math.min(32,v)):Math.max(-36000,Math.min(36000,v))*([2,4,5].includes(axis)?-1:1)
 }
 return key
}
function configureInputs(values={}){
 for(const k of Object.keys(inputs))delete inputs[k];
 for(const [k,v] of Object.entries(values))if(Number.isFinite(v))inputs[k]=v;
 cache.clear();dirty=true
}
function queryControls(){
 const panel=$('queryInputs');
 panel.hidden=!d.clips[clip].drivers;
 if(panel.hidden||panel.childElementCount)return;
 const title=document.createElement('h2');title.textContent='MoLang 输入';panel.append(title);
 for(const [key,name,min,max,step] of [['ground_speed','速度',0,15,.1],['head_y_rotation','左右',-180,180,1],['head_x_rotation','俯仰',-90,90,1],['yaw_speed','转向',-45,45,1]]){
    const line=document.createElement('label'),slider=document.createElement('input'),value=document.createElement('output');
    line.style.cssText='display:grid;grid-template-columns:40px 1fr 44px;gap:8px;margin-top:8px';
    slider.type='range';Object.assign(slider,{min,max,step,value:inputs[key]??0});
    value.textContent=slider.value;
    slider.oninput=()=>{value.textContent=slider.value;configureInputs({...inputs,[key]:+slider.value})};
    line.append(name,slider,value);panel.append(line)
 }
}
