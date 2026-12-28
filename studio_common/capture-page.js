'use strict';
// Both Playwright drivers use the same capture, pixel probe and image comparison code.
window.studioCaptureFrame = options => {
  const api = window.StudioCapture;
  if (!api) throw Error(document.getElementById('fatal')?.textContent || 'Viewer unavailable');
  return options.pixel ? api.probe(options) : api.capture(options);
};

window.studioCaptureMetrics = async ({a,b}) => {
  async function image(src){
    const img=new Image();img.src=src;await img.decode();return img;
  }
  const left=await image(a),right=b?await image(b):null;
  const w=left.width,h=left.height,N=w*h;
  const c=document.createElement('canvas');c.width=w;c.height=h;
  const g=c.getContext('2d',{willReadFrequently:true});g.drawImage(left,0,0);
  const px=g.getImageData(0,0,w,h).data;
  let high=0,lit=0,luma=0;
  for(let i=0;i<px.length;i+=4){
    const v=.2126*px[i]+.7152*px[i+1]+.0722*px[i+2];
    luma+=v;if(v>=240)high++;if(v>=72)lit++;
  }
  const info={width:w,height:h,luma:luma/(N*255),brightFraction:high/N,litFraction:lit/N};
  if(right){
    if(w!==right.width||h!==right.height)throw Error('Image dimensions differ');
    g.drawImage(right,0,0);
    const bpx=g.getImageData(0,0,w,h).data;
    const heat=g.createImageData(w,h);let changed=0,sum=0;
    let x0=w,y0=h,x1=-1,y1=-1;
    for(let i=0;i<bpx.length;i+=4){
      const d=Math.max(...[0,1,2].map(k=>Math.abs(px[i+k]-bpx[i+k])));
      if(d>4){
        const x=i/4%w,y=Math.floor(i/4/w);x0=Math.min(x0,x);y0=Math.min(y0,y);x1=Math.max(x1,x);y1=Math.max(y1,y);changed++;
      }
      sum+=d;
      heat.data.set([14+2*d,18+d,22+d*.24,255],i);
    }
    g.putImageData(heat,0,0);
    const strip=document.createElement('canvas');strip.width=w*3;strip.height=h+37;
    const ctx=strip.getContext('2d');ctx.fillStyle='#15181e';ctx.fillRect(0,0,strip.width,strip.height);
    ctx.font='bold 15px Segoe UI, Microsoft YaHei';ctx.fillStyle='#dce9ee';
    [left,right,c].forEach((img,i)=>{ctx.drawImage(img,w*i,0);ctx.fillText(['A   修改前','B   修改后','差异 · '+(100*changed/N).toFixed(2)+'%'][i],w*i+13,h+24);});
    info.change={threshold:4,changedPixels:changed,fraction:changed/N,meanMaxChannelError:sum/N,box:changed?[x0,y0,x1,y1]:null};
    info.png=strip.toDataURL('image/png');
  }
  return info;
};
