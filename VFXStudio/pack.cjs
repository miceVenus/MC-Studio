'use strict';
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const I=require('./interface.js'),Reef=require('./reef.js'),bake=require('./clip.cjs');
const hash=data=>crypto.createHash('sha256').update(data).digest('hex');
const json=value=>Buffer.from(JSON.stringify(value,null,2)+'\n');
const write=(dir,name,blob)=>{const f=path.join(dir,name);fs.mkdirSync(path.dirname(f),{recursive:true});fs.writeFileSync(f,blob,{flag:'wx'});};
const dependency=(id,revision,file,raw)=>({id,revision,path:file,sha256:hash(raw)});
async function build(input,source,folder,substeps=3){
  const bytes=fs.readFileSync(input),pkg=await I.read(bytes);
  // Preserve the published v1 example's resource ID for existing consumers.
  const bundleId=pkg.entity==='entitystudio:crystal_crab'?'web:reef/crystal_crab':pkg.entity+'/vfx';
  const edit=source?JSON.parse(fs.readFileSync(source,'utf8')):null;
  if(edit&&edit.format!=='web-vfx-session/1')throw Error('Use a web-vfx-session/1 editorial file');
  const assets=edit?.effects??Reef.catalog,bindings=edit?.bindings??I.bindings(pkg.timeline);
  if(!bindings.length)throw Error('No fx cues found in the selected timeline.');
  I.validateBindings(pkg,bindings,assets);
  const session={format:'web-vfx-session/1',entity:pkg.entity,revision:pkg.revision,interfaceSha256:pkg.digest,bindings,effects:assets};
  if(edit&&(edit.entity!==pkg.entity||edit.revision!==pkg.revision||edit.interfaceSha256!==pkg.digest)){
    throw Error('Editorial input differs from interface.zip. Re-open and review the new exchange input before publishing.');
  }
  if(pkg.warnings.length)throw Error('Missing contact samples: '+pkg.warnings.join(', '));
  if(bindings.some(b=>b.offsetTicks<0))throw Error('Negative offsets are available in offline previews only. Use a preceding signal to schedule a live effect.');
  const staged=new Map(),files=[],clips=[],ids=new Set();
  const deps=[dependency(pkg.entity,pkg.revision,'interface.zip',bytes)];
  staged.set('interface.zip',bytes);staged.set('editor.json',json(session));
  for(const [key,effect] of Object.entries(assets)){
    if(!/^[a-z][a-z_0-9]{0,47}$/.test(key)||ids.has(effect.id))throw Error('Invalid or duplicate effect: '+key);
    ids.add(effect.id);
    const sourcePath='effects/'+key+'.vfx.json',clipPath='clips/'+key+'.vfxclip';
    const raw=json(effect),rev=hash(raw);
    const compiled=bake(effect,{substeps});
    const clip=Buffer.from(compiled.data,'base64');
    staged.set(sourcePath,raw);staged.set(clipPath,clip);
    deps.push(dependency(effect.id,rev,sourcePath,raw));
    clips.push(dependency(effect.id,rev,clipPath,clip));
    files.push({id:effect.id,revision:rev,substeps,ticks:effect.duration,frames:compiled.frames,peak:compiled.peak,bytes:clip.length});
  }
  const revision=hash(json({entityRevision:pkg.revision,bindings,dependencies:[...deps,...clips]}));
  const common={id:bundleId,revision,entity:pkg.entity,entityRevision:pkg.revision,bindings};
  staged.set('bindings.json',json({format:'web-vfx-bindings/1',...common,dependencies:[...deps,...clips]}));
  staged.set('runtime.json',json({format:'web-vfx-bindings/1',...common,dependencies:clips}));
  const result={format:'web-vfx-build/1',id:bundleId,revision,files,interface:deps[0],rows:bindings.length};
  staged.set('build.json',json(result));
  if(fs.existsSync(folder))throw Error('Select a fresh output directory: '+folder);
  const target=path.resolve(folder);fs.mkdirSync(path.dirname(target),{recursive:true});
  const temp=fs.mkdtempSync(path.join(path.dirname(target),'.vfx-'));
  for(const [name,raw] of staged)write(temp,name,raw);
  fs.renameSync(temp,target);
  return result;
}
if(require.main===module){
  const [file,folder,source,steps]=process.argv.slice(2);
  if(!file||!folder)throw Error('node VFXStudio/pack.cjs interface.zip new-directory [editor.json] [substeps]');
  build(file,source,folder,steps==null?3:Number(steps))
   .then(r=>console.log(JSON.stringify(r))).catch(e=>{console.error(e.message);process.exitCode=2;});
}
module.exports={build};
