(function(root){
  const ridge={
    format:'world/1',id:'lab:valley',name:'松岭 · 河谷样地',seed:'771',
    bounds:{center:[0,0],size:144,step:2},spawn:[32,24],siting:'fit',
    terrain:{base:52,sea:45,relief:61,scale:171,erosion:.46,river:11,caves:.62,islands:0,trees:.65},
    structures:[{id:'watch',name:'山口哨塔',tries:160,count:4,radius:4,height:15},
                {id:'shrine',name:'石台',tries:140,count:3,radius:6,height:6}],
    checks:{maxStep:1,headroom:2,minSupport:.68,maxBurial:.24,connect:true},
    environment:{
      sky:'#4684b8',fog:'#d3e2dd',water:'#387c91',near:225,far:515,brightness:1,
      stars:.38,time:9,cloudHeight:21,clouds:.46,celestial:true,weather:'clear',particles:'pollen'
    },
    camera:{target:[0,63,0],pitch:22,yaw:29,distance:287,fov:43}
  };
  const sky=structuredClone(ridge);
  Object.assign(sky,{id:'lab:sky_shelf',name:'浮石海 · 断层样地',seed:'2049'});
  Object.assign(sky.terrain,{base:26,sea:42,scale:123,erosion:.63,relief:37,islands:.74,trees:.44});
  Object.assign(sky.environment,{sky:'#232755',fog:'#ffc6c6',water:'#5482b1',time:17.1,brightness:1.64,clouds:.24,particles:'stars'});
  Object.assign(sky.camera,{target:[0,71,0],pitch:18,yaw:-18,distance:330});
  const caves=structuredClone(ridge);
  Object.assign(caves,{id:'lab:geode',name:'晶层 · 地下样地',seed:'31415'});
  Object.assign(caves.terrain,{base:79,sea:66,scale:110,relief:33,caves:1,islands:.19});
  Object.assign(caves.camera,{target:[0,40,0],pitch:14,yaw:12,distance:276});
  caves.view={cut:.52};
  Object.assign(caves.environment,{sky:'#25254b',fog:'#786096',water:'#28568e',time:22,brightness:2.1,stars:1,particles:'stars'});
  const arches=structuredClone(ridge);
  Object.assign(arches,{id:'lab:cloud_reefs',name:'云礁 · 密度函数',seed:'4289',structures:[],
    bounds:{size:112,center:[0,0],step:2}});
  Object.assign(arches.terrain,{base:43,sea:46,relief:26,trees:.35});
  Object.assign(arches.environment,{sky:'#454986',fog:'#f5abb0',water:'#608ca1',time:16,brightness:1.15,stars:.7,clouds:.26,particles:'stars'});
  Object.assign(arches.camera,{target:[0,77,0],pitch:16,yaw:-25,distance:248,fov:39});
  arches.volume={
    minY:78,maxY:140,sampleY:109,mode:'add',material:'amethyst',
    knobs:{altitude:106,threshold:.16,slope:.047},
    layers:[
      {id:'shoals',expr:['noise3',51,44,21]},
      {id:'belt',expr:['mul','slope',['abs',['sub','y',['add','altitude',['mul','ridge',13]]]]]},
      {id:'reef',expr:['sub',['sub','shoals','belt'],'threshold']}
    ]
  };
  const presets={ridge,sky,caves,arches};
  if(typeof module!=='undefined')module.exports=presets;else root.WorldPresets=presets;
})(globalThis);
