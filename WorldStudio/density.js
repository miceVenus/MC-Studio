/* A data-only density graph. Expressions compile into closures over a fixed register
   array. XZ-only nodes run once per column. No expression strings are executed. */
(function(root){
  'use strict';
  const C=typeof module!=='undefined'?require('../studio_common/core.js'):root.StudioCore;
  const {check:V,clamp,smooth,lerp}=C;
  const unary={abs:Math.abs,neg:x=>-x,sin:Math.sin,cos:Math.cos,smooth,clamp:x=>clamp(x)};
  const binary={add:(a,b)=>a+b,sub:(a,b)=>a-b,mul:(a,b)=>a*b,min:Math.min,max:Math.max};
  const operations=[...Object.keys(unary),...Object.keys(binary),'noise','noise3','mix'];
  // Signed distance to the nearest end of this run, in sixteenths of a block.
  // This is a reference-model field; external terrain keeps its original noise.
  function densityAt(runs,y,index=0){
    while(index<runs.length&&runs[index]<y)index+=2;
    if(index>=runs.length)return 0;
    const block=runs[index+1],base=index?runs[index-2]:-17;
    return (block===0||block===7?-1:1)*Math.min(runs[index]-y+.5,y-base-.5)/16;
  }
  function compile(spec,raw,blocks,forbidden,noise2,width){
    if(spec===undefined)return null;
    V.object(spec,'minY maxY sampleY mode material knobs layers','volume');
    const {minY,maxY,sampleY,mode}=spec;
    V.number(minY,'volume.minY',-16,191,true);
    V.number(maxY,'volume.maxY',minY,191,true);
    V.number(sampleY,'volume.sampleY',minY,maxY,true);
    V.choice(mode,['add','carve','replace'],'volume.mode');
    V.choice(spec.material,blocks.filter(k=>k!=='air'&&k!=='water'),'volume.material');
    V.ok(C.obj(spec.knobs)&&Object.keys(spec.knobs).length<=24,'volume.knobs','最多 24 个自定义参数');
    V.ok(Array.isArray(spec.layers)&&spec.layers.length>=1&&spec.layers.length<=10,'volume.layers','需要 1–10 层组合噪声');
    const inputs=['x','z','sea','land','y',...raw];
    const symbols=new Map(inputs.map((k,i)=>[k,i]));
    const density=symbols.get('density');
    const dynamic=new Set([4,density]),values=new Float64Array(256),staticSteps=[],perY=[],slots=[],names=[];
    let usesDensity=false;
    let cursor=inputs.length,complexity=0,count=0,seed=0;
    const claim=(name,loc,index)=>{
      V.ok(typeof name==='string'&&/^[a-z][a-z0-9_]{0,31}$/.test(name),loc,'请使用 1–32 位小写字母、数字或下划线');
      V.ok(!symbols.has(name)&&!operations.includes(name)&&!forbidden.includes(name),loc,'标识符已被占用');
      symbols.set(name,index);
    };
    for(const [k,v] of Object.entries(spec.knobs)){
      V.number(v,'volume.knobs.'+k,-100000,100000);
      claim(k,'volume.knobs.'+k,cursor);values[cursor++]=v;
    }
    function node(expr,path,depth){
      V.ok(++count<=120&&depth<=12,path,'最多 120 个表达式节点，深度最多为 12');
      if(typeof expr==='string'){
        V.ok(symbols.has(expr),path,'未知的输入值或前向引用 '+expr);
        if(symbols.get(expr)===density)usesDensity=true;
        return symbols.get(expr);
      }
      if(typeof expr==='number'){
        V.number(expr,path,-1e6,1e6);
        values[cursor]=expr;return cursor++;
      }
      V.ok(Array.isArray(expr)&&expr.length>1,path,'表达式应为数值、引用或 [操作, 参数…]');
      const op=expr[0];V.choice(op,operations,path);
      const noise=op==='noise'||op==='noise3';
      const n=Object.hasOwn(unary,op)?1:(op==='mix'||op==='noise3')?3:2;
      V.ok(expr.length===n+1,path,'操作 '+op+' 需要 '+n+' 个参数');
      const out=cursor++;
      let step,changes=false;
      if(noise){
        const [,salt,scale,vertical]=expr;
        V.number(salt,path,0,2147483647,true);V.number(scale,path,1,1e6);
        if(op==='noise3')V.number(vertical,path,1,1e6);
        changes=op==='noise3';
        let last=Infinity,a=0,b=0;
        if(!changes){
          step=()=>noise2(seed+salt,values[0]/scale,values[1]/scale);
        }else{
          staticSteps.push(()=>{last=Infinity;});
          step=()=>{
            const t=values[4]/vertical,y=Math.floor(t);
            if(y!==last){
              const key=seed+salt+Math.imul(y,1692599);
              const x=values[0]/scale,z=values[1]/scale;
              a=last+1===y?b:noise2(key,x,z);
              b=noise2(key+1692599,x,z);last=y;
            }
            return lerp(a,b,smooth(t-y));
          };
        }
      }else{
        const args=expr.slice(1).map((arg,i)=>node(arg,path+'['+(i+1)+']',depth+1));
        const [a,b,c]=args;changes=args.some(i=>dynamic.has(i));
        if(op==='mix')step=()=>lerp(values[a],values[b],clamp(values[c]));
        else if(n===1)step=()=>unary[op](values[a]);
        else step=()=>binary[op](values[a],values[b]);
      }
      if(changes){dynamic.add(out);complexity+=noise?6:1;}
      (changes?perY:staticSteps).push(()=>{values[out]=clamp(step(),-1e8,1e8);});
      return out;
    }
    for(const [i,layer] of spec.layers.entries()){
      const loc='volume.layers['+i+']';
      V.object(layer,'id expr',loc);
      const slot=node(layer.expr,loc+'.expr',0);
      claim(layer.id,loc+'.id',slot);
      names.push(layer.id);slots.push(slot);
    }
    const cost=width**2*(maxY-minY+1)*(1+complexity);
    V.ok(cost<=95000000,'volume','采样预算不足，请缩小高度范围、每边列数或表达式复杂度');
    const last=slots.at(-1),material=blocks.indexOf(spec.material);
    function apply(column,s,x,z,sea){
      values[0]=x;values[1]=z;values[2]=sea;values[3]=column.land;
      // Base XZ fields must be set before evaluating the static graph. Copy only
      // its inputs so intermediate registers and user knobs stay intact.
      for(let j=0;j<raw.length;j++)values[5+j]=column.noise[j];
      seed=s;
      for(const step of staticSteps)step();
      const source=column.runs,runs=[];
      function span(y,k){
        if(k===runs.at(-1))runs[runs.length-2]=y;
        else runs.push(y,k);
      }
      let i=0;
      while(i<source.length&&source[i]<minY){
        span(source[i],source[i+1]);i+=2;
      }
      if(minY>-16&&runs.at(-2)!==minY-1)span(minY-1,source[i+1]);
      for(let y=minY;y<=maxY;y++){
        while(source[i]<y)i+=2;
        if(usesDensity)values[density]=densityAt(source,y,i);
        values[4]=y;for(const step of perY)step();
        if(y===sampleY)for(const slot of slots)column.noise.push(clamp(values[slot],-214748,214748));
        const k=source[i+1],solid=values[last]>0;
        if(mode==='replace')span(y,solid?material:0);
        else if(mode==='carve')span(y,solid&&k!==7?0:k);
        else span(y,solid&&(k===0||k===7)?material:k);
      }
      for(;i<source.length;i+=2)if(source[i]>maxY)span(source[i],source[i+1]);
      column.runs=runs;
    }
    return {apply,names,cost};
  }
  const api={compile,operations,densityAt};
  if(typeof module!=='undefined')module.exports=api;else root.StudioDensity=api;
})(globalThis);
