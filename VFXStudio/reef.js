/* Example socket palette. All six effects are ordinary vfx/1 assets.
   Their transforms, triggers and stop rules are supplied by a separate binding file. */
(function(root){
 'use strict';
 const camera={target:[0,.65,0],yaw:24,pitch:21,distance:7.8,fov:41};
 const tint=[[0,'#efffff'],[.25,'#60f5f7'],[.7,'#20acf2'],[1,'#9b60ff']];
 const gold=[[0,'#fffcd6'],[.43,'#ffc755'],[1,'#eb506b']];
 const fade=[[0,1],[.38,.96],[1,0]];
 const e=(name,label,duration,tracks)=>({format:'vfx/1',id:'web:reef/'+name,name:label,duration,seed:'771',camera,anchors:[],tracks});
 const catalog={
   gather:e('gather','潮汐 · 晶核回流',18,[
     {kind:'particles',id:'foam',name:'星沫向心',start:0,end:18,count:94,shape:'sphere',radius:2.18,height:1.65,
      stagger:5,life:13,color:[[0,'#764fde'],[.55,'#54dbff'],[1,'#ebfff0']],spin:.46,attract:1,noise:.17,
      alpha:[[0,.38],[.32,1],[.85,1],[1,0]],size:[[0,.034],[.63,.064],[1,.018]],glow:1.55,sprite:'diamond'},
     {kind:'ribbon',id:'spiral',name:'回涡弦',start:0,end:16,path:'orbit',plane:'xy',count:3,segments:14,radius:.82,turns:1.7,
      length:.16,color:tint,size:.037,glow:1.1,alpha:fade},
     {kind:'orb',id:'bead',name:'晶核脉冲',start:0,end:15,count:10,color:'#57fff8',size:[[0,.105],[.72,.27],[1,.15]],alpha:fade,glow:1.43}
   ]),
   charge:e('charge','潮汐 · 右钳蓄能',24,[
     {kind:'rune',id:'radial',name:'潮纹',start:0,end:24,count:7,plane:'xy',radius:.83,thickness:.022,spin:.79,
      size:[[0,.33],[.45,1],[1,.84]],alpha:[[0,.66],[.42,1],[1,.85]],color:tint,glow:1.05},
     {kind:'ribbon',id:'gyre',name:'绕钳双螺旋',start:0,end:24,count:2,plane:'xy',path:'helix',origin:[0,0,-.38],
      radius:.7,height:1.65,segments:18,turns:1.72,spin:.73,length:.42,color:'#65dcff',glow:1.26,size:.043},
     {kind:'particles',id:'arcs',name:'电弧碎点',start:0,end:24,shape:'ball',radius:.62,height:.6,count:48,spread:.03,
      sprite:'cross',attract:.76,velocity:[0,0,.041],life:14,stagger:11,glow:1.32,color:tint,size:.076}
   ]),
   warn:e('warn','潮汐 · 锁点信标',24,[
     {kind:'column',id:'guide',name:'锁点光针',start:0,end:24,radius:.054,height:.86,color:'#ffac41',glow:1.25,
      alpha:[[0,1],[.16,.67],[.35,1],[.5,.65],[.65,1],[1,.7]]},
     {kind:'particles',id:'sand',name:'预警浮尘',start:0,end:24,count:29,shape:'disk',radius:.27,height:.22,
      origin:[0,.08,0],velocity:[0,.048,0],life:13,stagger:11,glow:1.04,sprite:'square',color:gold,
      size:.041,alpha:[[0,.81],[.4,1],[1,0]]}
   ]),
   impact:e('impact','潮汐 · 碎晶冲击',15,[
     {kind:'ring',id:'crest',name:'浪峰',start:0,end:11,origin:[0,.085,0],radius:2.78,thickness:.067,warp:.023,
      count:43,size:[[0,.27],[.26,.68],[.7,.97],[1,1]],alpha:fade,color:tint,glow:1.64},
     {kind:'orb',id:'flare',name:'落点闪光',start:0,end:6,origin:[0,.42,0],count:19,spin:.31,
      size:[[0,.47],[.25,.7],[1,.08]],alpha:fade,color:gold,glow:2.17},
     {kind:'particles',id:'spray',name:'海蓝光屑',start:0,end:15,shape:'cone',radius:.5,height:.86,origin:[0,.11,0],
      velocity:[0,.19,0],spread:.31,drag:.13,gravity:-.019,life:14,stagger:.9,color:tint,sprite:'cross',
      alpha:fade,glow:1.54,size:[[0,.085],[.35,.106],[1,.013]],count:155},
     {kind:'particles',id:'shards',name:'金色裂片',start:0,end:12,shape:'disk',radius:.57,height:.35,
      origin:[0,.07,0],spread:.48,velocity:[0,.15,0],gravity:-.011,drag:.085,alpha:fade,life:12,
      color:gold,size:.064,sprite:'diamond',count:66,glow:1.33}
   ]),
   debris:e('debris','潮汐 · 钳尖飞晶',17,[
     {kind:'particles',id:'crystals',name:'脱离的碎晶',start:0,end:17,count:55,shape:'sphere',radius:.18,
      spread:.139,velocity:[0,.117,.143],gravity:-.023,drag:.037,spin:.6,life:17,sprite:'diamond',
      color:tint,alpha:[[0,1],[.65,.93],[1,0]],glow:1.13,size:[[0,.104],[.73,.062],[1,.022]]},
     {kind:'particles',id:'embers',name:'余烬',start:0,end:12,count:19,shape:'ball',radius:.12,spread:.22,
      noise:.073,velocity:[0,.09,.13],gravity:-.017,color:gold,alpha:fade,life:12,size:.042,sprite:'square'}
   ]),
   clear:e('clear','潮汐 · 退潮',5,[
     {kind:'particles',id:'mist',name:'退潮薄雾',start:0,end:5,count:26,shape:'ring',radius:1.76,
      origin:[0,.14,0],velocity:[0,.038,0],spin:.12,life:5,color:'#67d3ef',alpha:fade,size:.043,glow:.88}
   ])
 };
 const rules={
   gather:['crystal_core','follow','impact'],charge:['right_palm','follow','impact'],
   warn:['$aim','snapshot','impact'],impact:['impact_origin','snapshot','lifetime'],
   debris:['right_claw_tip','snapshot','lifetime'],clear:['$root','snapshot','lifetime']
 };
 // One selector per action and cue, shared across stages unless a stage override exists.
 function bindings(timeline){
   const list=[];
   for(const [clip,schedule] of Object.entries(timeline.clips)){
     for(const cue of schedule.events){
       if(cue.track!=='fx')continue;
       const key=cue.action.split('/').at(-1);
       const known=Object.hasOwn(rules,key)&&cue.action==='reef/'+key;
       const preset=known?key:'impact';
       const [preferred,mode,stop]=rules[preset];
       const socket=known&&(preferred.startsWith('$')||Object.hasOwn(timeline.sockets,preferred))?preferred:cue.socket??'$root';
       list.push({entity:timeline.entity,clip,cueId:cue.id,signal:cue.action,effect:catalog[preset].id,
         socket,mode,stop,offsetTicks:0});
     }
   }
   return list;
 }
 const api={catalog,bindings};
 if(typeof module!=='undefined')module.exports=api;else root.Reef=api;
})(globalThis);
