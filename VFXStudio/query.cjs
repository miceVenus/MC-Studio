'use strict';
// Reads private, validated paths from the CLI adapter. No in-game access.
const fs = require('node:fs');
const C = require('../studio_common/core.js');
const I = require('./interface.js');
const Reef = require('./reef.js');
const {build} = require('./pack.cjs');

async function inspect({source, editor, options: p}) {
  const pkg = await I.read(fs.readFileSync(source), {entity:p.entity, revision:p.revision});
  const saved = editor ? JSON.parse(fs.readFileSync(editor,'utf8')) : null;
  if (saved && (saved.format!=='web-vfx-session/1' || saved.entity!==pkg.entity ||
      saved.revision!==pkg.revision || saved.interfaceSha256!==pkg.digest)) {
    throw Error('editor.json · interfaceSha256 · 与本次交换包不符，请在编辑器中重载并核对绑定');
  }
  const clips = Object.values(pkg.sequences).map(({clip,stage,length,poseLength,events,hit}) =>
    ({clip,stage,length,poseLength,hit,fx:events.filter(e=>e.track==='fx').length}));
  const result = {entity:pkg.entity,revision:pkg.revision,interfaceSha256:pkg.digest,
    aliases:pkg.aliases,clips,warnings:pkg.warnings};
  const assets=saved?.effects??Reef.catalog, bindings=saved?.bindings??I.bindings(pkg.timeline);
  if (saved || bindings.length) {
    I.validateBindings(pkg,bindings,assets);
    result.bindingCount=bindings.length;
  }
  if (!p.clip && Object.keys(p).some(k=>['stage','tick','feet','yaw','aim'].includes(k))) {
    throw Error('options.clip · 查询姿态时需要动作名');
  }
  if (!p.clip) return result;
  const stage=p.stage??1, seq=pkg.sequences[p.clip+'.'+stage];
  if (!seq) throw Error('timeline.json · clip / stage · 未找到 '+p.clip+'.'+stage);
  const tick=p.tick??seq.hit??0, feet=p.feet??[0,0,0], yaw=p.yaw??0;
  C.check.number(tick,'tick',0,seq.length);
  C.check.vec(feet,'feet',-3.1e7,3.1e7);
  C.check.number(yaw,'yaw',-3600,3600);
  if(p.aim) C.check.vec(p.aim,'aim',-3.1e7,3.1e7);
  const transform=(alias,t)=>{
    const anchor=I.toWorld(I.poseAt(seq,alias,t),feet,yaw);
    if (alias==='es_aim' && p.aim) anchor.position=p.aim;
    return anchor;
  };
  result.sample={clip:p.clip,stage,tick,feet,yaw,space:'world',aimSource:p.aim?'provided':'offline example',
    sockets:Object.fromEntries(Object.values(pkg.aliases).map(alias=>[alias,transform(alias,tick)]))};
  result.events=seq.events;
  result.contact=seq.contact??null; // contact.path remains in entity space
  if(result.contact?.region?.path){
    result.contactWorld=result.contact.region.path.map(position=>
      I.toWorld({position,basis:[]},feet,yaw).position);
  }
  if(result.bindingCount){
    const {events}=I.resolve(pkg,bindings,assets,p.clip,stage);
    result.schedule=events.map(({binding,cue,alias,start,end,tick:t,sourceTick})=>{
      const at=tick>=start && tick<end;
      const sampleTime=binding.mode==='follow'&&at?tick:t;
      return {cueId:cue.id,signal:cue.action,effect:binding.effect,tick:t,sourceTick,alias,
        mode:binding.mode,offsetTicks:binding.offsetTicks,stop:binding.stop,start,end,active:at,
        position:transform(alias,sampleTime).position,sampledAt:sampleTime};
    });
  }
  return result;
}

async function main(q){
  if(q.action==='link')return inspect(q);
  if(q.action==='pack')return build(q.source,q.editor,q.output,q.options.substeps);
  throw Error('Unsupported action');
}
main(JSON.parse(fs.readFileSync(0,'utf8')))
  .then(result=>process.stdout.write(JSON.stringify({ok:true,result})))
  .catch(e=>{
    process.stdout.write(JSON.stringify({ok:false,error:e.message,file:e.file,field:e.path,
      expected:e.expected,actual:e.actual,hint:e.hint}));
    process.exitCode=1;
  });
