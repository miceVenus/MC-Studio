/* Local orthographic viewport. The same projected quads drive rasterization and picking. */
const PropView = (() => {
  const {add,sub,mul,cross,dot,norm,rad,color,hex,clamp} = StudioCore;
  const {faces,boot,full,defaultUV} = PropScene;
  const corners = {
    south:[6,4,5,7],north:[3,1,0,2],east:[7,5,1,3],west:[2,0,4,6],
    up:[2,6,7,3],down:[4,0,1,5]
  };
  const axes=["x","y","z"], hues=["#fa8987","#69dfb8","#74b2f9"];
  const huesByGroup={model:"#ffc478",collision:"#6de7c9",outline:"#83bcff",regions:"#ff9679",sockets:"#d7a0ff"};
  const edges=[[0,1],[2,3],[4,5],[6,7],[0,2],[1,3],[4,6],[5,7],[0,4],[1,5],[2,6],[3,7]];
  const mid=b=>[0,1,2].map(k=>(b[k]+b[k+3])/2);
  const gridPoints=(box,xf=p=>p)=>Array.from({length:8},(_,i)=>xf([0,1,2].map(k=>box[k+((i>>k)&1)*3])));
  const isFront=([a,b,c])=>(b[0]-a[0])*(c[1]-a[1])-(c[0]-a[0])*(b[1]-a[1])<-.001;
  function hitTriangle(x,y,a,b,c) {
    const d=(b[1]-c[1])*(a[0]-c[0])+(c[0]-b[0])*(a[1]-c[1]);
    if(Math.abs(d)<1e-7) return null;
    const u=((b[1]-c[1])*(x-c[0])+(c[0]-b[0])*(y-c[1]))/d;
    const v=((c[1]-a[1])*(x-c[0])+(a[0]-c[0])*(y-c[1]))/d;
    if(u<-.0001||v<-.0001||u+v>1.0001) return null;
    return a[2]*u+b[2]*v+c[2]*(1-u-v);
  }
  function faceQuads(points,project) {
    return Object.entries(corners).map(([side,ids])=>{
      const world=ids.map(i=>points[i]), pixels=world.map(project);
      const normal=norm(cross(sub(world[1],world[0]),sub(world[2],world[0])));
      return {side,pixels,normal,front:isFront(pixels),z:pixels.reduce((s,v)=>s+v[2],0)/4};
    });
  }
  function polygon(ctx,pixels,close=true) {
    ctx.beginPath();
    pixels.forEach((v,i)=>ctx[i?"lineTo":"moveTo"](v[0],v[1]));
    if(close) ctx.closePath();
  }
  function segment(ctx,a,b,ink,width=1) {
    ctx.lineWidth=width;ctx.strokeStyle=ink;
    polygon(ctx,[a,b],false);ctx.stroke();
  }

  function materialManager(redraw) {
    const cache=new Map(), pending=new Set();
    let doc,compiled,original;
    function configure(project,assets) {
      doc=project;compiled=assets;original=structuredClone(project.textures||{});
    }
    function link(raw) {
      const ref=typeof raw==="string" && Object.hasOwn(doc.textures||{},raw);
      const value=ref?doc.textures[raw]:raw;
      const same=ref&&JSON.stringify(value)===JSON.stringify(original[raw]);
      const id=same?compiled.aliases[raw]:compiled.inputs[JSON.stringify(value)];
      let src=compiled.images[id]||compiled.images[value];
      if(!src && ref && JSON.stringify(value)===JSON.stringify(boot.library[raw])) {
        src=boot.libraryImages[boot.source.namespace+":block/"+raw];
      }
      if(typeof value==="string" && value.startsWith("data:image/png;base64,")) src=value;
      return {src,value,id};
    }
    function get(raw) {
      const {src,value}=link(raw);
      const stamp=src||JSON.stringify(value)||"?";
      if(cache.has(stamp)) return cache.get(stamp);
      const tile=document.createElement("canvas");
      tile.width=tile.height=16;
      const g=tile.getContext("2d",{willReadFrequently:true});
      const ink=value?.color||(/^#[\da-f]{6}$/i.test(value)?value:"#a2a7b1");
      g.fillStyle=ink;g.fillRect(0,0,16,16);
      if(!src && !value?.color && !String(value).startsWith("#")) {
        g.fillStyle="#64707f";g.fillRect(0,0,8,8);g.fillRect(8,8,8,8);
      }
      tile.generation=0;
      cache.set(stamp,tile);
      if(src) {
        const img=new Image();
        const task=new Promise(resolve=>{
          img.onload=()=>{
            tile.width=img.naturalWidth; tile.height=img.naturalHeight;
            g.drawImage(img,0,0); tile.generation++; resolve();
          };
          img.onerror=resolve;
          img.src=src;
        });
        pending.add(task);task.then(()=>{pending.delete(task);redraw()});
      }
      return tile;
    }
    return {get,link,configure,ready:async()=>{while(pending.size) await Promise.all([...pending])}};
  }

  function rasterizer(canvas) {
    const gl=canvas.getContext("webgl2",{antialias:true,alpha:true,preserveDrawingBuffer:true});
    if(!gl) return software(canvas);
    const program=gl.createProgram();
    for(const [type,source] of [
      [gl.VERTEX_SHADER,`#version 300 es
        layout(location=0) in vec3 point;
        layout(location=1) in vec2 uv;
        layout(location=2) in vec4 color;
        out vec2 coord; out vec4 tint;
        void main(){gl_Position=vec4(point,1.0); coord=uv; tint=color;}`],
      [gl.FRAGMENT_SHADER,`#version 300 es
        precision highp float;
        uniform sampler2D tex;
        in vec2 coord; in vec4 tint;
        out vec4 pixel;
        void main(){vec4 c=texture(tex,coord)*tint;if(c.a<.03)discard;pixel=vec4(c.rgb*c.a,c.a);}`],
    ]) {
      const shader=gl.createShader(type);gl.shaderSource(shader,source);gl.compileShader(shader);
      if(!gl.getShaderParameter(shader,gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(shader));
      gl.attachShader(program,shader);gl.deleteShader(shader);
    }
    gl.linkProgram(program);
    if(!gl.getProgramParameter(program,gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program));
    gl.useProgram(program);
    const buffer=gl.createBuffer(), textures=new Map();
    gl.bindBuffer(gl.ARRAY_BUFFER,buffer);
    for(const [i,n,offset] of [[0,3,0],[1,2,12],[2,4,20]]) {
      gl.enableVertexAttribArray(i);gl.vertexAttribPointer(i,n,gl.FLOAT,false,36,offset);
    }
    function bind(tile) {
      let ref=textures.get(tile);
      if(!ref) {ref={id:gl.createTexture(),generation:-1};textures.set(tile,ref)}
      gl.bindTexture(gl.TEXTURE_2D,ref.id);
      if(ref.generation===tile.generation) return;
      gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.NEAREST);
      gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.NEAREST);
      gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);
      gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,tile);
      ref.generation=tile.generation;
    }
    return function draw(width,height,polys,transparent) {
      gl.viewport(0,0,canvas.width,canvas.height);
      gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
      gl.enable(gl.DEPTH_TEST);gl.depthFunc(gl.LEQUAL);
      gl.enable(gl.BLEND);gl.blendFunc(gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
      const groups=new Map(), visible=new Set();
      if(transparent) polys.sort((a,b)=>a.z-b.z);
      for(const p of polys) {
        const key=transparent?p:p.tile;
        if(!groups.has(key)) groups.set(key,[]);
        const data=groups.get(key);
        for(const i of [0,1,2,0,2,3]) {
          const [x,y,z]=p.pixels[i], uv=p.uv[i];
          data.push(2*x/width-1,1-2*y/height,-z/256,uv[0]/16,uv[1]/16,...p.ink,p.alpha);
        }
      }
      for(const [key,data] of groups) {
        const tile=transparent?key.tile:key;
        visible.add(tile);bind(tile);
        gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(data),gl.STREAM_DRAW);
        gl.drawArrays(gl.TRIANGLES,0,data.length/9);
      }
      for(const [tile,ref] of textures) if(!visible.has(tile)) {
        gl.deleteTexture(ref.id);textures.delete(tile);
      }
    };
  }
  function software(canvas) {
    // A 2D fallback for machines without WebGL. Each face maps affinely in this camera.
    const ctx=canvas.getContext("2d");
    return (w,h,polys)=>{
      ctx.setTransform(canvas.width/w,0,0,canvas.height/h,0,0);ctx.clearRect(0,0,w,h);ctx.imageSmoothingEnabled=false;
      for(const p of polys.sort((a,b)=>a.z-b.z)) {
        const q=p.uv.map(([u,v])=>[u/16,v/16]), [a,b,,c]=p.pixels;
        const u=q[3][0]-q[0][0],v=q[3][1]-q[0][1],r=q[1][0]-q[0][0],s=q[1][1]-q[0][1];
        const det=u*s-v*r;
        if(!det) continue;
        const m=i=>((c[i]-a[i])*s-(b[i]-a[i])*v)/det;
        const n=i=>((b[i]-a[i])*u-(c[i]-a[i])*r)/det;
        ctx.save(); polygon(ctx,p.pixels);ctx.clip();ctx.globalAlpha=p.alpha;
        ctx.transform(m(0),m(1),n(0),n(1),a[0],a[1]);
        ctx.drawImage(p.tile,-q[0][0],-q[0][1],1,1);
        ctx.fillStyle="rgba(0,0,0,"+clamp(1-p.ink[1])+")";ctx.fillRect(-q[0][0],-q[0][1],1,1);
        ctx.restore();
      }
    };
  }

  function create(container, hooks) {
    const mesh=container.querySelector("#mesh"), top=container.querySelector("#overlay");
    const grid=container.querySelector("#grid"), ctx=top.getContext("2d"), back=grid.getContext("2d");
    let render=rasterizer(mesh), w=1,h=1,ratio=1,scale=1,yaw=-32,pitch=24,zoom=1,pan=[0,0],target=[8,8,8];
    let project=()=>[0,0,0], right, up, frame=null, picked=[], handles=[], drag=null, hover=null;
    const materials=materialManager(()=>{hooks.textures?.();request()});
    mesh.addEventListener("webglcontextlost",e=>e.preventDefault());
    mesh.addEventListener("webglcontextrestored",()=>{render=rasterizer(mesh); request()});
    function request() { if(frame===null) frame=requestAnimationFrame(draw) }
    new ResizeObserver(request).observe(container);
    function size() {
      w=container.clientWidth;h=container.clientHeight;
      if(!w || !h) return false;
      ratio=Math.min(2,devicePixelRatio||1);
      for(const canvas of [mesh,top,grid]) {
        const x=Math.round(w*ratio), y=Math.round(h*ratio);
        if(canvas.width!==x) canvas.width=x;
        if(canvas.height!==y) canvas.height=y;
      }
      for(const c of [ctx,back]) c.setTransform(ratio,0,0,ratio,0,0);
      const a=rad(yaw), b=rad(pitch);
      const eye=[Math.sin(a)*Math.cos(b),Math.sin(b),Math.cos(a)*Math.cos(b)];
      right=[Math.cos(a),0,-Math.sin(a)];up=cross(eye,right);
      scale=Math.max(2,Math.min(w/34,h/34))*zoom;
      project=point=>{
        const v=sub(point,target);
        return [w/2+pan[0]+dot(v,right)*scale,h*.5+pan[1]-dot(v,up)*scale,dot(v,eye)];
      };
      return true;
    }
    function plane(showGrid,model) {
      back.clearRect(0,0,w,h);
      if(showGrid && Math.abs(pitch)>.5) {
        const step=scale<6?8:scale<14?4:2;
        const extent=Math.min(160,Math.ceil((w+h)/scale/16)*16);
        const line=(a,b,strong)=>{
          const u=project(a),v=project(b);
          const pen=back.createLinearGradient(...u.slice(0,2),...v.slice(0,2));
          const alpha=strong?"36":"15";
          pen.addColorStop(0,"#9fb9ca00");pen.addColorStop(.5,"#9fb9ca"+alpha);pen.addColorStop(1,"#9fb9ca00");
          segment(back,u,v,pen);
        };
        for(let k=-extent;k<=extent;k+=step){
          line([k,0,-extent],[k,0,extent],k%16===0);
          line([-extent,0,k],[extent,0,k],k%16===0);
        }
        back.save();polygon(back,[[0,0,0],[0,0,16],[16,0,16],[16,0,0]].map(project));
        back.fillStyle="#75eac908";back.fill();back.lineWidth=1.3;back.strokeStyle="#9fb5c977";back.stroke();back.restore();
      } else if(showGrid) {
        const dx=2*scale;
        for(let i=-60;i<60;i++) {
          const x=w*.5+pan[0]+dx*i,y=h*.5+pan[1]+dx*i;
          segment(back,[x,0],[x,h],i%8?"#9fb9ca11":"#9fb9ca33");
          segment(back,[0,y],[w,y],i%8?"#9fb9ca11":"#9fb9ca33");
        }
      }
      if(pitch>1 && model) {
        const center=project([8,0,8]);
        back.save();back.translate(center[0],center[1]);back.scale(1,Math.max(.04,Math.sin(rad(pitch))));
        const gradient=back.createRadialGradient(0,0,0,0,0,scale*13);
        gradient.addColorStop(0,"#04070bc7");gradient.addColorStop(.67,"#060a104f");gradient.addColorStop(1,"#04070b00");
        back.fillStyle=gradient;back.fillRect(-scale*14,-scale*14,scale*28,scale*28);back.restore();
      }
    }
    function compass() {
      const x=64,y=h-106;
      if(w<320||h<300) return;
      ctx.save();
      const o=project(target);
      for(let i=0;i<3;i++){
        const p=project(target.map((v,j)=>v+(i===j?1:0)));
        const a=x+31*(p[0]-o[0])/scale,b=y+31*(p[1]-o[1])/scale;
        if(Math.hypot(a-x,b-y)<7)continue;
        segment(ctx,[x,y],[a,b],hues[i]+"d0",1.5);ctx.fillStyle=hues[i];
        ctx.beginPath();ctx.arc(a,b,3,0,2*Math.PI);ctx.fill();
        ctx.font="bold 11px Consolas,monospace";ctx.textAlign="center";ctx.textBaseline="middle";
        ctx.fillText(axes[i].toUpperCase(),a+(a-x)*.42,b+(b-y)*.46);
      }
      ctx.restore();
    }
    function pushFaces(obj, qs, scene, polys, alpha) {
      const cube=obj.def, textures={all:scene.d.texture,...scene.d.textures};
      for(const q of qs) {
        const spec=cube.faces?.[q.side];
        if(!q.front||spec===false) continue;
        const slot=typeof spec==="string"?spec:spec?.texture||cube.texture||"all";
        const tile=materials.get(textures[slot]??textures.all);
        const [u,v,a,b]=spec?.uv||cube.uv||defaultUV(obj.box,q.side);
        const uvs=[[u,v],[u,b],[a,b],[a,v]], offset=(spec?.rotation||0)/90;
        const uv=uvs.map((_,i)=>uvs[(i+offset)%4]);
        const n=q.normal, base=cube.shade===false?1:clamp(.76+.25*n[1]+.15*n[2]-.06*n[0],.36,1.15);
        const light=base+(1.14-base)*(cube.glow||0)/15;
        const ink=color(cube.tint||scene.d.tint||"#ffffff").map(v=>v*light);
        polys.push({...q,uv,tile,ink,alpha});
      }
    }
    function wire(points,qs,ink,opacity,selected) {
      ctx.save();ctx.lineJoin="round";
      for(const q of qs) if(q.front) {
        polygon(ctx,q.pixels);ctx.globalAlpha=opacity;ctx.fillStyle=ink;ctx.fill();
      }
      ctx.globalAlpha=selected?.92:.57;
      const faceEdges=new Set();
      for(const q of qs) if(q.front) {
        const ids=corners[q.side];
        for(let i=0;i<4;i++) faceEdges.add([ids[i],ids[(i+1)%4]].sort().join(","));
      }
      for(const [a,b] of edges) {
        const front=faceEdges.has(a+","+b);
        ctx.setLineDash(front?[]:[4,4]);ctx.globalAlpha=front?(selected?1:.68):.35;
        segment(ctx,points[a],points[b],ink,selected?1.8:1.2);
      }
      ctx.restore();
    }
    function drawHandles(obj,ink) {
      const center=mid(obj.box), isSocket=obj.group==="sockets";
      for(let k=0;k<(isSocket?3:6);k++) {
        const axis=k%3, p=[...center], unit=[...center];
        unit[axis]+=1;
        const pos=project(obj.xf(center)), delta=sub(project(obj.xf(unit)),pos);
        const length=Math.hypot(...delta.slice(0,2));
        if(length<scale*.14)continue;
        p[axis]=isSocket?center[axis]+38/length:obj.box[k];
        let [x,y,z]=project(obj.xf(p));
        const dir=k<3?-1:1;
        const gap=isSocket?0:Math.max(10,18-length*(obj.box[k%3+3]-obj.box[k%3])/2);
        if(!isSocket) {x+=dir*delta[0]*gap/length;y+=dir*delta[1]*gap/length}
        const points=isSocket?[pos,[x,y]]:[project(obj.xf(p)),[x,y]];
        segment(ctx,...points,hues[axis],1.4);
        handles.push({x,y,z,axis,k,delta,mode:isSocket?"move":"resize",obj});
      }
      handles.sort((a,b)=>a.z-b.z);
      for(const handle of handles) {
        const {x,y,axis,k}=handle;
        ctx.save();ctx.translate(x,y);ctx.beginPath();
        ctx.arc(0,0,hover===k?6.7:5.25,0,Math.PI*2);ctx.fillStyle=hues[axis];ctx.fill();
        ctx.lineWidth=1.6;ctx.strokeStyle="#17202a";ctx.stroke();
        if(!isSocket) {
          ctx.fillStyle="#15222a";ctx.fillRect(-2.5,-.7,5,1.4);if(k>=3)ctx.fillRect(-.7,-2.5,1.4,5);
        }
        ctx.restore();
      }
      if(!isSocket) {
        const [x,y,z]=project(obj.xf(center));
        ctx.save();ctx.translate(x,y);ctx.rotate(Math.PI/4);
        ctx.fillStyle=ink;ctx.strokeStyle="#142226";ctx.lineWidth=1.8;
        ctx.fillRect(-4,-4,8,8);ctx.strokeRect(-4,-4,8,8);ctx.restore();
        handles.push({x,y,z,k:6,mode:"translate",obj});
      }
    }

    function draw() {
      frame=null;
      if(!size()) return;
      const view=hooks.view(), {scene,mode,layers,index,grid:showGrid,capture}=view;
      picked=[];handles=[];
      ctx.clearRect(0,0,w,h);plane(showGrid,layers.model);
      const polys=[], markings=[];
      let selected;
      for(const obj of scene.objects) {
        if(!layers[obj.group]) continue;
        const points=gridPoints(obj.box,obj.xf), qs=faceQuads(points,project);
        const active=!capture&&obj.group===mode&&obj.index===index;
        if(obj.group===mode) for(const q of qs) if(q.front) picked.push({...q,obj});
        if(obj.group==="model") {
          pushFaces(obj,qs,scene,polys,1);
          if(mode==="model"&&!capture&&hover===obj) wire(points.map(project),qs,"#b8ccdb",.05,false);
        } else if(!active) {
          markings.push({obj,points,qs});
        }
        if(active) selected={obj,points,qs};
      }
      render(w,h,polys,scene.d.layer==="translucent");
      for(const {obj,points,qs} of markings) {
        const ink=huesByGroup[obj.group];
        wire(points.map(project),qs,ink,obj.group==="sockets"?.65:.08,false);
      }
      if(selected) {
        const {obj,points,qs}=selected, ink=huesByGroup[obj.group];
        wire(points.map(project),qs,ink,mode==="model"?.035:.13,true);
        if(scene.row.custom&&!view.playing) drawHandles(obj,ink);
      }
      if(!capture) compass();
      if(drag?.handle) {
        const tool=drag.handle, changed=tool.mode==="resize"?"尺寸":"移动";
        const text=changed+"   "+(tool.mode==="resize"?axes[tool.axis].toUpperCase()+"  ":"")+drag.label;
        ctx.font="12px Consolas,monospace";
        const tw=ctx.measureText(text).width;
        ctx.fillStyle="#10171fe6";ctx.fillRect((w-tw)/2-9,h-95,tw+18,27);ctx.fillStyle="#fff";
        ctx.fillText(text,(w-tw)/2,h-78);
      }
    }
    function hit(x,y) {
      const handle=handles.slice().reverse().find(p=>Math.hypot(p.x-x,p.y-y)<=9);
      if(handle) return {handle};
      let best=-Infinity, found=null;
      for(const q of picked) {
        const [a,b,c,d]=q.pixels;
        const z=hitTriangle(x,y,a,b,c)??hitTriangle(x,y,a,d,c);
        if(z!==null&&z>best) {best=z;found=q}
      }
      return {face:found};
    }
    function coords(e) {
      const b=top.getBoundingClientRect();
      return [e.clientX-b.left,e.clientY-b.top];
    }
    top.addEventListener("contextmenu",e=>e.preventDefault());
    top.addEventListener("pointerdown",e=>{
      if(drag) return;
      const [x,y]=coords(e), selection=hit(x,y);
      const move=e.button>0||e.shiftKey;
      const handle=move?null:selection.handle;
      drag={x,y,yaw,pitch,pan:[...pan],handle,face:selection.face,move,label:"0",moved:false};
      if(handle) {
        drag.initial=handle.obj.box.slice();
        drag.local=[0,1,2].map(k=>{
          const v=[0,0,0];v[k]=1;
          return sub(project(handle.obj.xf(v)),project(handle.obj.xf([0,0,0])));
        });
        hooks.start();
      }
      top.setPointerCapture(e.pointerId); top.focus({preventScroll:true});
      top.style.cursor=move?"move":"grabbing";
    });
    top.addEventListener("pointermove",e=>{
      const [x,y]=coords(e);
      if(!drag) {
        const result=hit(x,y), previous=hover;
        hover=result.handle?.k??result.face?.obj??null;
        top.style.cursor=result.handle?"move":result.face?"pointer":"grab";
        if(previous!==hover) request();
        return;
      }
      const dx=x-drag.x,dy=y-drag.y;
      if(!drag.moved&&dx*dx+dy*dy<5) return;
      drag.moved=true;
      const hh=drag.handle;
      if(hh) {
        const {axis,k,delta,mode}=hh;
        const step=e.altKey?.0625:hooks.view().snap;
        const snap=value=>Math.round(value/step)*step;
        const next=drag.initial.slice();
        if(mode==="translate") {
          const shift=drag.local.map(v=>snap((v[0]*dx+v[1]*dy)/(scale*scale)));
          for(let i=0;i<3;i++){
            const amount=clamp(shift[i],-16-next[i],32-next[i+3]);
            next[i]+=amount;next[i+3]+=amount;
          }
          drag.label=shift.join("  ");
        } else {
          const n=snap((dx*delta[0]+dy*delta[1])/(delta[0]*delta[0]+delta[1]*delta[1]));
          if(mode==="move"){
            const offset=clamp(n,-16.25-next[axis],32.25-next[axis+3]);
            next[axis]+=offset;next[axis+3]+=offset;
            drag.label=String(mid(next)[axis]);
          } else {
            const margin=Math.min(step,.125);
            next[k]=k<3?clamp(next[k]+n,-16,next[k+3]-margin):clamp(next[k]+n,next[k-3]+margin,32);
            drag.label=String(+next[k].toFixed(4));
          }
        }
        hooks.change(next.map(n=>+n.toFixed(5)));
      } else if(drag.move) {
        pan=[drag.pan[0]+dx,drag.pan[1]+dy];
      } else {
        yaw=drag.yaw-dx*.42;pitch=clamp(drag.pitch+dy*.4,-89,89);
        hooks.angle?.("orbit");
      }
      request();
    });
    function end(e,cancel=false) {
      if(!drag) return;
      const current=drag;drag=null;hover=null;
      if(current.handle) hooks.commit(cancel);
      else if(!cancel && !current.move && !current.moved && current.face) hooks.pick(current.face.obj,current.face.side);
      if(top.hasPointerCapture(e.pointerId)) top.releasePointerCapture(e.pointerId);
      top.style.cursor="grab";request();
    }
    top.addEventListener("pointerup",e=>end(e));
    top.addEventListener("pointercancel",e=>end(e,true));
    top.addEventListener("lostpointercapture",e=>end(e,true));
    top.addEventListener("pointerleave",()=>{hover=null;request()});
    top.addEventListener("wheel",e=>{
      e.preventDefault();
      const [x,y]=coords(e), previous=zoom;
      zoom=clamp(zoom*Math.exp(-e.deltaY*.0015),.28,7);
      const rx=x-w/2-pan[0],ry=y-h/2-pan[1];
      pan=[pan[0]+rx*(1-zoom/previous),pan[1]+ry*(1-zoom/previous)];
      request();
    },{passive:false});
    function camera(name="orbit") {
      const scene=hooks.view().scene;
      const values=scene.objects.filter(o=>o.group==="model").flatMap(o=>gridPoints(o.box,o.xf));
      const ranges=[0,1,2].map(k=>{
        const coords=values.map(v=>v[k]);
        return coords.length?[Math.min(...coords),Math.max(...coords)]:[0,16];
      });
      target=ranges.map(([a,b])=>(a+b)/2);
      const max=Math.max(...ranges.map(([a,b])=>b-a),12);
      zoom=clamp(18.5/max,.26,1.45);
      pan=[0,0];
      [yaw,pitch]=({orbit:[-32,24],front:[0,0],side:[90,0],top:[0,90]})[name]||[-32,24];
      request();
    }
    function capture() {
      draw();
      const canvas=document.createElement("canvas");
      canvas.width=top.width;canvas.height=top.height;
      const c=canvas.getContext("2d");
      c.fillStyle="#1c242c";c.fillRect(0,0,canvas.width,canvas.height);
      for(const source of [grid,mesh,top]) c.drawImage(source,0,0);
      return canvas.toDataURL("image/png");
    }
    return {request,draw,materials,camera,capture,project:p=>project(p),handles:()=>handles.map(({x,y,k})=>({x,y,k})),busy:()=>!!drag};
  }

  function thumbnail(canvas,scene,materials) {
    const w=canvas.width,h=canvas.height,c=canvas.getContext("2d");
    c.clearRect(0,0,w,h);c.imageSmoothingEnabled=false;
    const view=p=>[w/2+(p[0]-8)*w*.036+(p[2]-8)*w*.024,h*.5-(p[1]-8)*h*.042+(p[2]-8)*h*.018-(p[0]-8)*h*.012,p[2]*.75+p[1]*.45-p[0]*.5];
    let list=[];
    const textures={all:scene.d.texture,...scene.d.textures};
    for(const obj of scene.objects) if(obj.group==="model") {
      const tile=materials.get(textures[obj.def.texture]??textures.all);
      for(const face of faceQuads(gridPoints(obj.box,obj.xf),view)){
        if(face.front)list.push({...face,tile});
      }
    }
    for(const f of list.sort((a,b)=>a.z-b.z)) {
      c.save();polygon(c,f.pixels);c.clip();
      const [a,b,,d]=f.pixels;
      c.transform(d[0]-a[0],d[1]-a[1],b[0]-a[0],b[1]-a[1],a[0],a[1]);
      c.drawImage(f.tile,0,0,1,1);
      c.fillStyle=f.side==="up"?"#ffffff20":f.side==="south"?"#0001":"#0005";c.fillRect(0,0,1,1);
      c.restore();
    }
  }
  return {create,thumbnail,mid,huesByGroup};
})();
