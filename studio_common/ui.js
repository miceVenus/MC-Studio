(function(root){
  "use strict";
  const $=sel=>document.querySelector(sel),$$=sel=>Array.from(document.querySelectorAll(sel));
  const paths={
    play:'M6 4 20 12 6 20Z',pause:'M7 5v14M17 5v14',prev:'M5 5v14M19 5 8 12l11 7z',next:'M19 5v14M5 5l11 7-11 7z',
    camera:'M3 6h4l2-3h6l2 3h4v14H3ZM16 13a4 4 0 1 0-8 0 4 4 0 0 0 8 0',
    cross:'M5 5 19 19M19 5 5 19',plus:'M12 4v16M4 12h16',minus:'M4 12h16',
    undo:'M9 5 3 11l6 6M3 11h11q7 0 7 8',redo:'M15 5l6 6-6 6M21 11H10q-7 0-7 8',
    eye:'M2 12Q12-3 22 12 12 27 2 12ZM15 12a3 3 0 1 0-6 0 3 3 0 0 0 6 0',
    off:'M3 3 21 21M5 6Q3 8 2 12q6 9 14 6M9 5q7-3 13 7l-3 4',
    copy:'M9 8h11v13H9ZM15 5V3H4v13h2',
    trash:'M3 6h18M9 5V3h6v2M6 6l1 15h10l1-15M10 10v7M14 10v7',
    upload:'M12 16V3m-5 5 5-5 5 5M4 14v6h16v-6',download:'M12 2v13m-5-5 5 5 5-5M4 14v6h16v-6',
    folder:'M2 6V4h7l3 3h10v12H2ZM2 10h20',expand:'M4 9V4h5M15 4h5v5M4 15v5h5M15 20h5v-5',
    center:'M5 9V5h4m6 0h4v4M5 15v4h4m6 0h4v-4M15.5 12a3.5 3.5 0 1 0-7 0 3.5 3.5 0 0 0 7 0',
    rewind:'M5 9a8 8 0 1 1 0 7M4 4v6h6',loop:'M4 10V8q0-3 3-3h12l-3-3M20 14v2q0 3-3 3H5l3 3M16 8l3-3M8 16l-3 3',
    box:'m12 2 9 5v10l-9 5-9-5V7ZM3 7l9 5 9-5M12 12v10',help:'M22 12a10 10 0 1 0-20 0 10 10 0 1 0 20 0M9 9c0-5 7-4 6 0-.5 2-3 2-3 5m0 3h.1',
    grid:'M3 3h18v18H3ZM9 3v18M15 3v18M3 9h18M3 15h18',layers:'m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5',
    fx:'M12 2q0 10 10 10-10 0-10 10 0-10-10-10 10 0 10-10M19 2v5m-2.5-2.5h5M5 17v5m-2.5-2.5h5',
    dice:'M4 3h16l1 1v16l-1 1H4l-1-1V4ZM8 8h.5m7 0h.5m-4 4h.5M8 16h.5m7 0h.5',
    path:'M3 18q0-17 8-6t10-7M5 19a2 2 0 1 0-4 0 2 2 0 1 0 4 0M23 5a2 2 0 1 0-4 0 2 2 0 1 0 4 0',
    target:'M21 12a9 9 0 1 0-18 0 9 9 0 1 0 18 0M12 1v6m0 10v6M1 12h6m10 0h6M12 12h.1'
  };
  const icon=name=>`<svg aria-hidden="true" class="glyph" viewBox="0 0 24 24" fill="${name==='play'?'currentColor':'none'}" stroke="currentColor" stroke-width="${name==='pause'?3.4:1.75}" stroke-linejoin="round" stroke-linecap="round"><path d="${paths[name]||''}"/></svg>`;
  const esc=x=>String(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;').replaceAll("'","&#39;");
  const options=(pairs,val)=>Object.entries(pairs).map(([v,l])=>`<option value="${esc(v)}" ${String(val)===v?'selected':''}>${esc(l)}</option>`).join('');
  const toggle=(el,yes)=>el.setAttribute('aria-pressed',String(!!yes));
  function download(name,data,type='application/json'){
    const a=document.createElement('a');
    const url=typeof data==='string'&&data.startsWith('data:')?data:
      URL.createObjectURL(new Blob([typeof data==='string'?data:JSON.stringify(data,null,2)],{type}));
    a.href=url;a.download=name;a.click();
    if(url.startsWith('blob:'))setTimeout(()=>URL.revokeObjectURL(url),5000);
  }
  let timer;
  function note(message,bad=false){
    const t=$('#toast');if(!t)return;
    clearTimeout(timer);t.textContent=message;t.hidden=false;t.classList.toggle('bad',bad);
    t.onclick=()=>t.hidden=true;timer=setTimeout(()=>t.hidden=true,bad?8500:2000);
  }
  function history(limit=30){
    let undo=[],redo=[];
    const clone=structuredClone;
    function sync(){$('#undo').disabled=!undo.length;$('#redo').disabled=!redo.length;}
    sync();
    return {save(doc){undo.push(clone(doc));if(undo.length>limit)undo.shift();redo=[];sync();},
      go(doc,fwd=false){const from=fwd?redo:undo,to=fwd?undo:redo;
        if(!from.length)return null;
        to.push(clone(doc));const v=from.pop();sync();return v;
      },clear(){undo=[];redo=[];sync();}};
  }
  async function read(file,maxMB=16){
    if(!file||file.size>maxMB*1048576)throw Error('文件过大，最多 '+maxMB+' MB');
    return JSON.parse((await file.text()).replace(/^\uFEFF/,''));
  }
  const editable=e=>e.target.closest('input, select, textarea, [contenteditable=true]');
  function keys(onKey){
    document.addEventListener('keydown',e=>{
      if(editable(e)||$('dialog[open]'))return;
      if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='z'){
        e.preventDefault();$(e.shiftKey?'#redo':'#undo').click();return;
      }
      if(!e.altKey&&!e.ctrlKey&&!e.metaKey)onKey(e);
    });
  }
  function slider(name,label,v,min,max,step){
    const attrs=`min="${min}" max="${max}" step="${step}" value="${v}" aria-label="${esc(label)}" data-prop="${name}"`;
    return `<label class="slider"><span>${esc(label)}</span><input type="range" ${attrs}><input type="number" ${attrs}></label>`;
  }
  function mount(){
    for(const node of $$('[data-icon]')){
      node.insertAdjacentHTML('afterbegin',icon(node.dataset.icon));
      if(node.title&&!node.textContent.trim())node.setAttribute('aria-label',node.title);
    }
    for(const b of $$('[data-open]'))b.onclick=()=>$(b.dataset.open).showModal();
    for(const b of $$('[data-close]'))b.onclick=()=>b.closest('dialog').close();
    const expand=$('#expand');
    if(expand)expand.onclick=async()=>{
      try{if(document.fullscreenElement)await document.exitFullscreen();else await $('.viewport').requestFullscreen();}
      catch(err){note(err.message,true);}
    };
    window.addEventListener('error',e=>{$('#fatal').textContent=e.message||'无法显示预览';});
  }
  root.UI={$, $$,icon,esc,options,toggle,download,note,history,read,keys,slider,mount};
})(globalThis);
