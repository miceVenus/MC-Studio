/* Authoring fixtures. Distances are blocks. Directions use a right-handed, Y-up frame. */
(function(root){
  const camera={target:[0,2.05,0],distance:13.7,yaw:26,pitch:16,fov:34};
  const garden={
    format:'vfx/1',id:'garden:king_awakening',name:'植物王 · 黑莲初绽',seed:'771',duration:70,
    camera,anchors:[],tracks:[
      {id:'spores',name:'孢子汇聚',kind:'particles',start:0,end:20,count:340,
       shape:'disk',radius:5.8,height:.35,origin:[0,.12,0],target:[0,1.5,0],attract:1,
       spin:1.3,noise:.32,stagger:4,life:16,size:[[0,.028],[.36,.055],[1,.015]],
       alpha:[[0,0],[.12,1],[.84,.98],[1,0]],color:[[0,'#438f87'],[.65,'#80ffb0'],[1,'#fffba2']],glow:1.45,sprite:'cross'},
      {id:'vines',name:'螺旋藤蔓',kind:'ribbon',start:10,end:30,tail:26,count:5,
       path:'helix',origin:[0,.06,0],height:4.85,radius:1.76,turns:.97,spin:.08,segments:44,
       size:.114,alpha:1,glow:.55,leaves:true,color:[[0,'#257770'],[.44,'#47d894'],[1,'#baff91']]},
      {id:'pistil',name:'黄金花蕊',kind:'orb',start:25,end:40,tail:17,count:70,
       origin:[0,3.02,0],size:[[0,.04],[.64,.64],[1,.96]],spin:.38,
       color:[[0,'#ff9329'],[1,'#ffd64e']],alpha:1,glow:1.27},
      {id:'petals',name:'夜色花瓣',kind:'petals',start:35,end:45,tail:20,count:12,
       origin:[0,1.07,0],radius:3.1,height:2.99,spin:.086,size:1,
       color:[[0,'#090d22'],[1,'#24113e']],edge:'#eb94ff',glow:.61,alpha:1},
      {id:'shock',name:'绽放冲击波',kind:'ring',start:45,end:56,count:116,
       origin:[0,.18,0],radius:7.7,thickness:.14,warp:.019,
       color:[[0,'#fff8b9'],[.35,'#ffce55'],[1,'#fa8131']],glow:1.41,
       alpha:[[0,.96],[.62,1],[1,0]],size:[[0,.16],[1,1]]},
      {id:'pollen',name:'花粉飘落',kind:'particles',start:45,end:70,count:420,
       shape:'ball',origin:[0,3.62,0],radius:2.96,height:1.85,
       velocity:[0,.04,0],spread:.17,gravity:-.018,drag:.09,noise:.49,stagger:5,life:20,
       sprite:'diamond',color:[[0,'#fffad3'],[.4,'#ffce55'],[1,'#f58e36']],glow:1.22,
       size:[[0,.044],[.54,.066],[1,.018]],alpha:[[0,.82],[.07,1],[.85,.98],[1,0]]},
      {id:'ready',name:'进入战斗',kind:'event',start:70,end:70,event:'combat_ready'}
    ]
  };
  const sword={
    format:'vfx/1',id:'lab:lunar_blade',name:'弧光 · 刃轨测试',seed:'249',duration:48,
    camera:{...camera,target:[0,1.8,0],yaw:-23,distance:11},
    anchors:[{id:'blade',position:[0,1,0],keys:[[0,[-3.6,.3,-1.8]],[9,[-2,1.6,-1]],[21,[.9,2.3,0]],[32,[3.1,1.6,-1]],[48,[4.2,0,-2]]]}],
    tracks:[
      {id:'runes',name:'蓄力术式',kind:'rune',start:0,end:45,radius:3.34,spin:.32,thickness:.037,
       origin:[0,.09,0],color:'#64ebff',glow:1,size:[[0,.13],[.36,1],[.98,1.12],[1,1.14]],alpha:[[0,0],[.2,1],[.78,.89],[1,0]]},
      {id:'blade',name:'月刃斩击',kind:'ribbon',start:6,end:38,path:'bezier',origin:[0,1,0],
       points:[[-4,-.48,-1.9],[-2,2.97,2.6],[2,3.2,2],[4,-.54,-1.9]],color:'#75b3ff',size:.16,segments:80,
       length:.57,count:3,radius:.09,glow:1.42,tail:4},
      {id:'sparks',name:'刀尖碎星',kind:'particles',start:0,end:48,count:250,bind:'blade',space:'world',
       shape:'sphere',radius:.12,spread:.06,life:13,stagger:35,gravity:-.004,glow:1.34,
       color:[[0,'#fffcff'],[.7,'#9b70fb'],[1,'#6dcefa']],sprite:'cross',size:.055},
      {id:'beam',name:'落点光柱',kind:'column',start:19,end:33,origin:[0,0,0],height:8,radius:.32,glow:1.65,
       color:'#98dfff',alpha:[[0,0],[.21,1],[1,0]]}
    ]
  };
  const portal={
    format:'vfx/1',id:'lab:rift',name:'星门 · 虚空潮汐',seed:'90210',duration:120,
    camera:{...camera,yaw:-16,pitch:10,target:[0,2.55,0]},anchors:[],
    tracks:[
      {id:'ring',name:'双层门环',kind:'rune',plane:'xy',start:0,end:120,origin:[0,2.72,0],radius:2.5,
       thickness:.049,glow:1.13,color:'#ffa949',spin:.48,size:[[0,0],[.15,1],[.87,1],[1,0]]},
      {id:'singularity',name:'向心星尘',kind:'particles',start:0,end:120,origin:[0,2.72,0],
       shape:'ring',radius:2.5,plane:'xy',target:[0,2.72,0],attract:1,spin:1.1,noise:.12,stagger:87,life:33,count:1620,
       color:[[0,'#ffbf76'],[.39,'#c461ff'],[1,'#5dcaff']],size:.036,glow:1.14,sprite:'dot'},
      {id:'iris',name:'门心',kind:'orb',start:0,end:120,count:92,origin:[0,2.72,0],glow:.67,
       size:[[0,.06],[.15,.68],[.72,.48],[.89,.85],[1,0]],color:'#65e5ff',spin:1.5},
    ]
  };
  const presets={garden,sword,portal};
  if(typeof module!=='undefined')module.exports=presets;else root.VFXPresets=presets;
})(globalThis);
