/* EntityStudio v1 reader. Both the standalone browser and the offline packer run
   the same integrity, units, timing and attachment checks. */
(function(root){
 'use strict';
 const node=typeof module!=='undefined';
 const C=node?require('../studio_common/core.js'):root.StudioCore;
 const Reef=node?require('./reef.js'):root.Reef;
 const V=node?require('./engine.js'):root.VFXStudio;
 const decode=bytes=>new TextDecoder('utf-8',{fatal:true}).decode(bytes);
 const sha=async bytes=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),n=>n.toString(16).padStart(2,'0')).join('');
 const show=v=>JSON.stringify(v??null).slice(0,160);
 function requireValue(ok,file,path,expected,actual,hint='请从 EntityStudio 重新导出带逐刻姿态的完整接口包'){
   if(ok)return;
   const error=new Error(file+' · '+path+' · 期望 '+show(expected)+'，实际 '+show(actual)+'。'+hint);
   Object.assign(error,{file,path,expected,actual,hint});throw error;
 }
 function match(a,b,file,path,hint){requireValue(a===b,file,path,b,a,hint);}
 function sanePath(path){
   return typeof path==='string'&&path.length<=200&&/^[a-zA-Z0-9_./-]+$/.test(path)&&path.split('/').every(s=>s&&s!=='.'&&s!=='..');
 }
 async function unpack(bytes){
   const file='interface.zip';
   const ok=(test,p,x)=>requireValue(test,file,p,'完整的 ZIP 存档',x);
   ok(bytes.length>=22&&bytes.length<=32*1024*1024,'bytes',bytes.length);
   const data=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
   const u16=i=>data.getUint16(i,true),u32=i=>data.getUint32(i,true);
   let end=bytes.length-22;
   while(end>=0&&end>=bytes.length-65557&&u32(end)!==0x06054b50)end--;
   ok(end>=0&&end>=bytes.length-65557&&u32(end)===0x06054b50&&end+22+u16(end+20)===bytes.length,'directory',end);
   const count=u16(end+10);let offset=u32(end+16),total=0;
   ok(count>0&&count<=512&&u16(end+4)===0&&u16(end+6)===0&&offset+u32(end+12)===end,'directory.count',count);
   const files=new Map();
   for(let i=0;i<count;i++){
     ok(offset+46<=end&&u32(offset)===0x02014b50,'member',i);
     const method=u16(offset+10),packed=u32(offset+20),size=u32(offset+24),local=u32(offset+42);
     const len=u16(offset+28),name=decode(bytes.subarray(offset+46,offset+46+len));
     total+=size;
     ok(sanePath(name)&&!files.has(name),'path',name);
     ok(size<=24*1024*1024&&total<=64*1024*1024&&!(u16(offset+8)&1)&&[0,8].includes(method),name,size);
     ok(local+30<end&&u32(local)===0x04034b50&&u16(local+8)===method&&u16(local+26)===len,name,local);
     const start=local+30+len+u16(local+28);
     ok(start+packed<=u32(end+16)&&decode(bytes.subarray(local+30,local+30+len))===name,name,start);
     const block=bytes.subarray(start,start+packed);
     let raw;
     if(method===0)raw=block;
     else try{
       if(node)raw=require('node:zlib').inflateRawSync(block,{maxOutputLength:Math.max(1,size)});
       else{
         const reader=new Blob([block]).stream().pipeThrough(new DecompressionStream('deflate-raw')).getReader();
         raw=new Uint8Array(size);let at=0;
         for(;;){
           const {value,done}=await reader.read();
           if(done)break;
           if(at+value.length>size){await reader.cancel();throw Error('size');}
           raw.set(value,at);at+=value.length;
         }
         ok(at===size,name,at);
       }
     }catch(err){ok(false,name,'解压失败 '+err.message);}
     ok(raw.length===size,name,raw.length);
     files.set(name,raw);
     offset+=46+len+u16(offset+30)+u16(offset+32);
   }
   ok(offset===end,'directory.end',offset);
   return files;
 }
 function parse(bytes,file,path='$'){
   requireValue(!!bytes,file,path,'存在的文件',null);
   try{return JSON.parse(decode(bytes));}
   catch(err){requireValue(false,file,path,'UTF-8 JSON',err.message);}
 }
 const canonical=name=>name==='$root'?'root':name==='$aim'?'es_aim':name;
 const vector=x=>Array.isArray(x)&&x.length===3&&x.every(n=>Number.isFinite(n)&&Math.abs(n)<=31000000);
 function mapAnchor(anchor,file,path){
   const position=anchor.pos??(vector(anchor.modelPx)?C.mul(anchor.modelPx,1/16):null);
   requireValue(vector(position),file,path+'.pos','XYZ 格',position);
   const basis=anchor.axes;
   requireValue(Array.isArray(basis)&&basis.length===3&&basis.every(vector)&&
     Math.abs(C.dot(C.cross(basis[0],basis[1]),basis[2]))>1e-10,file,path+'.axes','右、上、前',basis);
   return {position,basis};
 }
 function toWorld(anchor,feet,yaw){
   const a=C.rad(yaw),c=Math.cos(a),s=Math.sin(a);
   const turn=p=>[p[0]*c-p[2]*s,p[1],p[0]*s+p[2]*c];
   return {position:C.add(feet,turn(anchor.position)),basis:anchor.basis.map(turn)};
 }
 function poseAt(sequence,name,time){
   const t=C.clamp(time,0,sequence.length),i=Math.floor(t),f=t-i;
   const a=sequence.poses[i][name];if(f===0)return a;
   const b=sequence.poses[i+1][name];
   const right=C.norm(C.mix(a.basis[0],b.basis[0],f));
   const forward=C.norm(C.cross(right,C.mix(a.basis[1],b.basis[1],f)));
   return {position:C.mix(a.position,b.position,f),basis:[right,C.cross(forward,right),forward]};
 }
 async function read(bytes,options={}){
   const files=await unpack(bytes);
   const hashes=parse(files.get('hashes.json'),'hashes.json');
   const payloads=Array.from(files.keys()).filter(p=>p!=='hashes.json').sort();
   match(JSON.stringify(Object.keys(hashes).sort()),JSON.stringify(payloads),'hashes.json','members');
   for(const name of payloads){
     const hash=await sha(files.get(name));
     match(hash,hashes[name],name,'sha256','文件已改动，请重新生成交换包及依赖摘要');
   }
   const main='timeline.json',timeline=parse(files.get(main),main);
   match(timeline.format,'entitystudio.timeline/1',main,'format');
   const {entity,revision,units}=timeline;
   requireValue(/^[a-z][a-z0-9_.-]*:[a-z0-9_./-]+$/.test(entity),main,'entity','namespace:path',entity);
   requireValue(/^[a-f0-9]{64}$/.test(revision),main,'revision','SHA-256',revision);
   if(options.entity)match(entity,options.entity,main,'entity');
   if(options.revision)match(revision,options.revision,main,'revision');
   for(const [key,v] of Object.entries({clock:'tick',ticksPerSecond:20,pixelsPerBlock:16,forward:'+Z',up:'+Y',anchor:'feet',rotationOrder:'Rz*Ry*Rx'})){
     match(units?.[key],v,main,'units.'+key);
   }
   const meta=(name,format)=>{
     const doc=parse(files.get(name),name);
     match(doc.format,format,name,'format');
     match(doc.entity??doc.id,entity,name,'entity');
     match(doc.revision,revision,name,'revision');return doc;
   };
   const rig=meta('rig.json','entitystudio.rig/1');
   requireValue(Array.isArray(rig.bones)&&rig.bones.length>0&&C.obj(rig.clips),'rig.json','bones','非空骨架与动作集',rig.bones?.length);
   const boneNames=new Set();
   for(const [i,bone] of rig.bones.entries()){
     requireValue(typeof bone?.name==='string'&&!boneNames.has(bone.name)&&(!bone.parent||boneNames.has(bone.parent))&&
       vector(bone.pivot)&&vector(bone.rotate),'rig.json','bones['+i+']','父骨骼在前的有效变换',bone);
     boneNames.add(bone.name);
   }
   for(const key of ['sockets','clips','volumes'])requireValue(C.obj(timeline[key]),main,key,'对象',timeline[key]);
   for(const [id,s] of Object.entries(timeline.sockets)){
     requireValue(boneNames.has(s?.bone),main,'sockets.'+id+'.bone','骨架内骨骼',s?.bone);
   }
   meta('signals.json','entitystudio.signals/1');
   meta('examples.json','entitystudio.cues/1');
   const contacts=files.has('contacts.json')?meta('contacts.json','entitystudio.contacts/1'):null;
   if(contacts){
     match(contacts.units,'block','contacts.json','units');
     match(contacts.space,'entity','contacts.json','space');
     for(const [i,dep] of contacts.dependencies.entries()){
       match(dep.id,entity,'contacts.json','dependencies['+i+'].id');
       match(dep.revision,revision,'contacts.json','dependencies['+i+'].revision');
       requireValue(Object.hasOwn(hashes,dep.path),'contacts.json','dependencies['+i+'].path','包内成员',dep.path);
       match(hashes[dep.path],dep.sha256,'contacts.json','dependencies['+i+'].sha256');
     }
   }
   const aliases=Object.create(null),used=new Set(options.reserved??[]);
   for(const name of ['$root','$aim',...Object.keys(timeline.sockets)]){
     const alias=canonical(name);
     requireValue(/^[a-z][a-z0-9_.-]{0,63}$/.test(alias)&&!used.has(alias),main,'sockets.'+name,'唯一的本地锚点',alias,'请重命名冲突挂点，保留 root 和 es_aim');
     used.add(alias);aliases[name]=alias;
   }
   const hasSocket=(value,path)=>requireValue(Object.hasOwn(aliases,value),main,path,'已声明挂点',value,'请修复挂点引用并重新烘焙');
   for(const [id,v] of Object.entries(timeline.volumes))hasSocket(v.socket,'volumes.'+id+'.socket');
   const schedules=[...Object.values(timeline.clips),...(timeline.stage2?[timeline.stage2]:[])],sequences=Object.create(null),warnings=[];
   for(const item of schedules){
     const {clip,stage,length,events}=item,key=clip+'.'+stage;
     requireValue(typeof clip==='string'&&clip.length&&Number.isSafeInteger(stage)&&stage>=1,main,'clip.stage','动作名与正整数阶段',key);
     const prefix=stage===1?'clips.'+clip:'stage2';
     requireValue(!sequences[key]&&Number.isSafeInteger(length)&&length>0&&length<=72000,main,prefix+'.length','1–72000',length);
     match(rig.clips[clip]?.length,item.poseLength,'rig.json','clips.'+clip+'.length');
     requireValue(C.obj(rig.clips[clip]?.tracks),'rig.json','clips.'+clip+'.tracks','骨骼轨道',rig.clips[clip]?.tracks);
     for(const [bone,frames] of Object.entries(rig.clips[clip].tracks)){
       requireValue(boneNames.has(bone)&&Array.isArray(frames)&&frames.every(f=>Array.isArray(f)&&
         [7,10].includes(f.length)&&f.every(Number.isFinite)),'rig.json','clips.'+clip+'.tracks.'+bone,'有效姿态帧',frames);
     }
     requireValue(Array.isArray(events),main,prefix+'.events','事件列表',events);
     let previous=-1;const seen=new Set();
     for(const [i,cue] of events.entries()){
       const p=prefix+'.events['+i+']';
       requireValue(!seen.has(cue.id)&&typeof cue.id==='string',main,p+'.id','动作内唯一',cue.id);seen.add(cue.id);
       requireValue(Number.isInteger(cue.tick)&&cue.tick>=0&&cue.tick>=previous&&cue.tick<=length,main,p+'.tick','0..length 并按时间排序',cue.tick);
       previous=cue.tick;
       if(cue.track==='fx')requireValue(typeof cue.action==='string'&&cue.action.length>0,main,p+'.action','非空信号',cue.action);
       if(cue.socket)hasSocket(cue.socket,p+'.socket');
       if(cue.volume)requireValue(Object.hasOwn(timeline.volumes,cue.volume),main,p+'.volume','已定义的判定体',cue.volume);
     }
     const file='poses/'+key+'.jsonl';
     requireValue(files.has(file),file,'poses','逐刻姿态包',null);
     const rows=decode(files.get(file)).trimEnd().split(/\r?\n/);
     match(rows.length,length+1,file,'frames');
     const poseTicks=[];
     const poses=rows.map((line,i)=>{
       let value;
       try{value=JSON.parse(line);}catch(err){requireValue(false,file,'['+i+']','JSON',err.message);}
       match(value.tick,i,file,'['+i+'].tick');
       requireValue(Number.isFinite(value.poseTick),file,'['+i+'].poseTick','原动画刻',value.poseTick);
       poseTicks.push(value.poseTick);
       const result=Object.create(null);
       for(const [name,alias] of Object.entries(aliases)){
         const p='['+i+'].sockets.'+name,a=value.sockets?.[name];
         requireValue(C.obj(a),file,p,'挂点变换',a);
         result[alias]=mapAnchor(a,file,p);
       }
       return result;
     });
     const contact=contacts?.contacts.find(c=>c.clip===clip&&c.stage===stage);
     if(item.hit!=null&&contact){
       const damage=events.find(e=>e.track==='combat'&&e.action==='damage');
       const warning=events.find(e=>e.track==='combat'&&e.action==='warning');
       match(contact.tick,damage?.tick,'contacts.json',key+'.tick');
       match(contact.sourceTick,damage?.sourceTick??damage?.tick,'contacts.json',key+'.sourceTick');
       match(contact.warningTick,warning?.tick,'contacts.json',key+'.warningTick');
       match(contact.volume,damage?.volume??null,'contacts.json',key+'.volume');
       if(contact.region?.kind==='sweep'){
         const def=timeline.volumes[contact.volume],region=contact.region;
         match(region.socket,def.socket,'contacts.json',key+'.region.socket');
         requireValue(Math.abs(region.radius-def.radius/16)<1e-6,'contacts.json',key+'.region.radius',def.radius/16,region.radius);
         const count=Math.ceil(Math.min(def.history,contact.sourceTick-(def.start??0))*def.samples)+1;
         requireValue(Array.isArray(region.path)&&region.path.length===count&&region.path.every(vector),'contacts.json',key+'.region.path',count,region.path?.length);
       }
     }else if(item.hit!=null)warnings.push(key+' 缺少命中采样，预览仅示意锁点');
     sequences[key]={...item,poses,poseTicks,contact};
   }
   return {timeline,rig,aliases,sequences,entity,revision,warnings,digest:await sha(bytes)};
 }
 function resolve(pkg,rows,assets,clip,stage){
   const seq=pkg.sequences[clip+'.'+stage],file='bindings.json';
   requireValue(!!seq,'timeline.json',clip+'.'+stage,'有效动作与阶段',stage);
   const events=[];
   for(const cue of seq.events){
     if(cue.track!=='fx')continue;
     const matching=rows.filter(b=>b.entity===pkg.entity&&b.clip===clip&&b.cueId===cue.id);
     const override=matching.filter(b=>b.stage===stage);
     const list=override.length?override:matching.filter(b=>b.stage==null);
     requireValue(list.length===1,file,clip+'.'+cue.id,'唯一有效绑定',list.length,'按实体、动作、cueId 和阶段检查绑定');
     const binding=list[0],p='bindings['+rows.indexOf(binding)+']';
     match(binding.signal,cue.action,file,p+'.signal');
     requireValue(Object.hasOwn(pkg.aliases,binding.socket),file,p+'.socket','已声明挂点',binding.socket,'修正绑定表中的插槽名');
     requireValue(['snapshot','follow'].includes(binding.mode),file,p+'.mode','snapshot 或 follow',binding.mode);
     requireValue(['impact','lifetime','clear'].includes(binding.stop),file,p+'.stop','impact / lifetime / clear',binding.stop);
     requireValue(Number.isInteger(binding.offsetTicks)&&Math.abs(binding.offsetTicks)<=200,file,p+'.offsetTicks','整数 ±200',binding.offsetTicks);
     const effect=Object.values(assets).find(a=>a.id===binding.effect);
     requireValue(!!effect,file,p+'.effect','已加载资源',binding.effect,'补齐特效资源');
     V.validate(effect);
     const start=cue.tick+binding.offsetTicks;
     const clear=seq.events.find(e=>e.track==='fx'&&e.action==='reef/clear')?.tick??seq.length;
     const last=binding.stop==='impact'?seq.hit:(binding.stop==='clear'||binding.mode==='follow')&&cue.tick<clear?clear:Infinity;
     requireValue(start+effect.duration>0&&start<(last??Infinity),file,p+'.offsetTicks',
       '有效区间与 '+clip+'.'+stage+' 的播放窗口相交',binding.offsetTicks,'请调整偏移或停止策略');
     events.push({binding,cue,alias:pkg.aliases[binding.socket],start,end:Math.min(start+effect.duration,last??Infinity),
                  tick:cue.tick,sourceTick:cue.sourceTick??cue.tick,effect});
   }
   return {events,seq};
 }
 function validateBindings(pkg,rows,assets){
   requireValue(Array.isArray(rows)&&rows.length>0,'bindings.json','bindings','非空列表',rows?.length);
   requireValue(C.obj(assets),'editor.json','effects','vfx/1 资源表',assets);
   const ids=new Set(),selectors=new Set();
   for(const [key,d] of Object.entries(assets)){
     requireValue(/^[a-z][a-z_0-9]{0,47}$/.test(key)&&!ids.has(d?.id),'editor.json','effects.'+key,'唯一资源',d?.id);
     V.validate(d);ids.add(d.id);
   }
   for(const [i,b] of rows.entries()){
     const selector=JSON.stringify([b?.entity,b?.clip,b?.cueId,b?.stage]);
     requireValue(C.obj(b)&&!selectors.has(selector),'bindings.json','bindings['+i+']','唯一绑定',selector);
     selectors.add(selector);
     const match=Object.values(pkg.sequences).some(s=>s.clip===b.clip&&(!Object.hasOwn(b,'stage')||s.stage===b.stage)&&
         s.events.some(c=>c.id===b.cueId&&c.track==='fx'&&c.action===b.signal));
     requireValue(b.entity===pkg.entity&&match,'bindings.json','bindings['+i+']','存在的实体、动作与特效信号',b.cueId);
   }
   for(const {clip,stage} of Object.values(pkg.sequences))resolve(pkg,rows,assets,clip,stage);
 }
 const api={read,unpack,resolve,validateBindings,canonical,mapAnchor,toWorld,poseAt,sha,bindings:Reef.bindings};
 if(node)module.exports=api;else root.StudioInterface=api;
})(globalThis);
