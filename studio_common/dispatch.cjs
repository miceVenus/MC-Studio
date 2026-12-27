'use strict';
// Strict data bridge. The same modules are used by the browser.
const fs=require('node:fs');
const C=require('./core.js');
function run(q){
  const effects=q.studio==='vfx';
  C.check.choice(q.studio,['vfx','world'],'studio');
  const E=effects?require('../VFXStudio/engine.js'):require('../WorldStudio/engine.js');
  const presets=effects?require('../VFXStudio/presets.js'):require('../WorldStudio/presets.js');
  const d=q.source,p=q.options||{};
  if(q.action==='init'){
    const key=p.preset??Object.keys(presets)[0];
    C.check.choice(key,Object.keys(presets),'preset');
    const result=structuredClone(presets[key]);
    if(p.seed!=null)result.seed=String(p.seed);
    if(p.id)result.id=p.id;
    E.validate(result);
    return result;
  }
  if(effects){
    const meta=E.validate(d);
    if(p.solo&&!d.tracks.some(t=>t.id===p.solo))throw Error('Unknown track '+p.solo);
    C.check.number(p.count??3,'count',0,128,true);
    switch(q.action){
      case 'validate':return meta;
      case 'bake':return require('../VFXStudio/clip.cjs')(d,p);
      case 'inspect':return E.inspect(d,p.tick??0,{count:3,...p});
      case 'frame':return E.sample(d,p.tick??0,p);
      case 'analyze':return E.analyze(d,p);
      case 'markers':return E.markers(d,p.after??-1,p.through??d.duration);
    }
  }else{
    if(q.action==='site')return require('../WorldStudio/site.js').survey(d);
    if(q.action==='structure'){
      const structure=require('./geometry.js').check(d);
      return {id:structure.bundle.id,revision:structure.bundle.revision};
    }
    const raw=d.format===E.gridFmt,review=d.format===E.reviewFmt;
    const meta=raw?E.validateGrid(d):review?E.validateReview(d):E.validate(d);
    if(q.action==='validate')return meta;
    if(q.action==='review'){
      C.check.ok(raw,'source','包含采样数据的 studio-grid/1 文件才可创建审阅工程');
      return E.makeReview(d,presets.ridge);
    }
    const grid=raw?d:review?d.grid:null;
    const doc=raw?E.makeReview(grid,presets.ridge).scene:review?d.scene:d;
    if(q.action==='survey'){
      if(grid)throw Error('A stored grid cannot be regenerated. Use a reference project or the vanilla probe.');
      return E.survey(doc,p);
    }
    const model=E.prepare(doc,grid);
    switch(q.action){
      case 'grid':return model.g;
      case 'inspect':{
        const pos=p.pos??[model.g.x0+Math.floor(model.g.size/2)*model.g.step,model.g.z0+Math.floor(model.g.size/2)*model.g.step];
        C.check.vec(pos,'pos',-3e7,3e7,2,true);
        return E.inspect(model,pos[0],pos[1],p.y);
      }
      case 'layers':return {source:model.g.source,layers:E.layers(model),samples:model.g.size**2};
      case 'analyze':return E.analyze(model);
    }
  }
  throw Error('Unsupported engine command '+q.action);
}
try{
  const q=JSON.parse(fs.readFileSync(0,'utf8'));
  const result=run(q);
  process.stdout.write(JSON.stringify({ok:true,result}));
}catch(e){
  process.stdout.write(JSON.stringify({ok:false,error:e.message,field:e.path,file:e.file,expected:e.expected,actual:e.actual,hint:e.hint}));
  process.exitCode=1;
}
