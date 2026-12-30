/* Controls shared by the component list, region picker and animation toolbar. */
"use strict";
const PropBehavior = (() => {
  const names = {
    seat:"座位",switch:"开关",consume:"分份食用",inventory:"储物",motion:"动作",
    take:"取物",insert:"放入物品",cycle:"循环状态",host:"宿主逻辑",projectile:"弹射物"
  };
  const fallback = (v,opts,key) => Object.hasOwn(opts,v)?v:key;
  const entries = (keys,empty) => ({
    ...(empty===undefined?{}:{"":empty}),...Object.fromEntries(keys.map(s=>[s,s]))
  });
  function parts(d) {
    const raw=d.components?.motion;
    return !raw?{}:raw.parts||{main:raw};
  }
  function choices(d) {
    const list={};
    for(const [name,v] of Object.entries(d.components||{})){
      if(name==="projectile"||(name==="switch"&&v.driven))continue;
      if(name==="inventory"&&v.mode==="slots"){
        list.take=names.take;list.insert=names.insert;continue;
      }
      if(name==="motion"&&!Object.values(parts(d)).some(p=>!p.trigger||p.trigger==="use"))continue;
      list[name]=names[name]||name;
    }
    return list;
  }
  function propertyOptions(d) {
    return Object.keys(d.properties||{}).filter(k=>!d.components?.switch||k!==(d.components.switch.property||"lit"));
  }
  function add(d,k) {
    d.components??={};
    const c=d.components;
    if(Object.hasOwn(c,k))throw Error("此组件已存在");
    if(k==="seat"){
      d.sockets??={};
      d.sockets.seat??={pos:[8,9,8]};
      c.seat={socket:"seat"};
    }else if(k==="switch"){
      if(c.cycle?.property==="lit")throw Error("lit 已用于循环状态");
      c.switch={property:"lit",signal:true};
      if(!d.properties?.lit){
        d.variants??=[];
        if(!d.variants.some(v=>Object.hasOwn(v.when,"lit")))d.variants.push({when:{lit:true},light:14});
      }
    }else if(k==="cycle"){
      let p=propertyOptions(d)[0];
      if(!p){
        d.properties??={};
        p=c.switch?.property==="stage"?"step":"stage";
        d.properties[p]=["first","second"];
      }
      c.cycle={property:p};
    }else if(k==="consume"){
      if(d.properties?.bites)throw Error("bites 已用于自定义状态");
      c.consume={servings:4,nutrition:2,saturation:.2};
    }else if(k==="inventory")c.inventory={rows:3};
    else if(k==="host")c.host={};
    else if(k==="projectile")c.projectile={action:"break",drop:false};
    else throw Error("请选择组件");
  }
  function remove(d,k) {
    const c=d.components;
    const list=parts(d);
    const discard=new Set([k]);
    if(k==="inventory"){
      discard.add("take");discard.add("insert");
      for(const p of Object.values(list)){delete p.slot;delete p.display}
    }
    if(k==="seat"&&c.seat.exit_motion&&list[c.seat.exit_motion])list[c.seat.exit_motion].trigger="host";
    if(k==="projectile")for(const p of Object.values(list))if(p.trigger==="projectile")p.trigger="host";
    if(k==="motion"){
      discard.add("take");discard.add("insert");
      if(c.inventory){delete c.inventory.requires;c.inventory.mode="menu"}
      if(c.seat)delete c.seat.exit_motion;
      for(const v of [...(d.model||[]),...Object.values(d.regions||{}),...Object.values(d.sockets||{})])delete v.bone;
      delete d.bones;delete d.clips;
    }
    if(k==="switch"||k==="consume"){
      const property=k==="switch"?(c.switch.property||"lit"):"bites";
      const match=a=>Object.hasOwn(a?.when||{},property);
      if(d.variants?.some(match)||Object.values(d.regions||{}).some(match)){
        d.properties??={};
        d.properties[property]??=k==="consume"?Array.from({length:c.consume.servings+1},(_,i)=>String(i))
          :c.switch.initial?["true","false"]:["false","true"];
      }
    }
    if(c.projectile?.action===k)delete c.projectile;
    for(const [id,v] of Object.entries(d.regions||{}))if(discard.has(v.action))delete d.regions[id];
    delete c[k];
  }

  function inspector(row,ui) {
    const {panel,note,act,control,select,input,check,number,edit,escape}=ui;
    if(!row.custom)return panel("模板行为",note("游戏管理原版模板的放置和交互。要为当前外形添加自定义行为，可以先复制一份静态模型。")+
        act("convert","复制当前形态","copy","sub"));
    const d=row.src,c=d.components||{}, motion=parts(d), ids=Object.keys(motion);
    const links=Object.values(d.regions||{}), actions=Object.keys(choices(d));
    const absent=actions.filter(a=>a!=="insert"&&!links.some(r=>r.action===a));
    const optional=(o,k,value)=>{if(value==="")delete o[k];else o[k]=value};
    const write=(o,k)=>v=>edit(()=>optional(o,k,v));
    function text(label,o,k,placeholder=""){
      return control(label,input(o[k]||"",write(o,k),`placeholder="${escape(placeholder)}" aria-label="${escape(label)}"`));
    }
    function flag(label,o,k,defaultValue=false){
      return control(label,check(o[k]??defaultValue,write(o,k)));
    }
    function quantity(label,o,k,defaultValue,min,max,unit=false){
      return control(label,number(o[k]??defaultValue,v=>edit(()=>{
        if(unit&&!Number.isInteger(v))throw Error("这里需要整数");
        o[k]=v;
      }),`min="${min}" max="${max}" aria-label="${escape(label)}"`));
    }
    const choose=(label,o,k,opts,defaultValue)=>control(label,
      select(opts,o[k]??defaultValue,write(o,k),`aria-label="${escape(label)}"`));
    let output=panel("行为组件",`<div class="row"><span class="attr">${row.level}</span><small>${Object.keys(c).length} 个组件 · ${links.length} 个交互区</small></div>`+
      (absent.length&&(actions.length>1||links.length)?
       note("请为以下行为分配交互区　"+absent.map(k=>names[k]).join("、"),"warn"):
       !links.length&&actions.length===1?note("点击选框即可触发"+names[actions[0]]+"。"):
       !Object.keys(c).length?note("可从座位、开关和容器开始。切到动画模式可以绑定活动件。"):"")+
      `<div class="row">${act("components","添加组件","plus","sub")}${act("zones","交互区","regions","sub")}</div>`);
    for(const [id,o] of Object.entries(c)){
      let body="";
      if(id==="seat"){
        const available=Object.keys(d.sockets||{}).filter(k=>!d.sockets[k].bone);
        body=choose("挂点",o,"socket",entries(available),"seat")+
          control("离座动作",select(entries(ids,"无"),o.exit_motion||"",v=>edit(()=>{
            if(o.exit_motion&&motion[o.exit_motion])motion[o.exit_motion].trigger="host";
            optional(o,"exit_motion",v);
            if(v){motion[v].trigger="exit";motion[v].mode="pulse"}
          })))+act("sockets","编辑座位位置","sockets","sub")+note("只在有乘客时创建座位实体。");
      }else if(id==="consume"){
        body=quantity("份数",o,"servings",4,1,32,true)+quantity("饥饿值",o,"nutrition",2,0,20,true)+
          quantity("饱和系数",o,"saturation",.2,0,5)+flag("饱食可用",o,"always")+flag("吃完移除",o,"remove_empty")+
          note("用 bites 切换预览，按状态编辑剩余食物的模型与碰撞。");
      }else if(id==="inventory"){
        const slots=o.mode==="slots";
        body=control("访问方式",select({menu:"容器界面",slots:"抽屉槽位"},o.mode||"menu",v=>edit(()=>{
          if(v==="slots"){
            if(!ids.length)throw Error("先创建可以开合的动作");
            delete o.requires;
            if(!Object.values(motion).some(p=>p.slot!==undefined))motion[ids[0]].slot=0;
          }else{
            for(const p of Object.values(motion)){delete p.slot;delete p.display}
          }
          o.mode=v;
        })))+quantity("行数",o,"rows",1,1,6,true);
        body+=slots?note("在动作组件中选择槽位。交互区可分别设置取物和放入。"):
          text("标题",o,"title","默认方块名")+(ids.length?choose("开启条件",o,"requires",entries(ids,"直接打开"),""):"");
        body+=text("战利品表",o,"loot","namespace:chests/id")+note("库存保存在服务端。生存模式摆放的家具不会生成奖励。");
      }else if(id==="cycle"){
        body=choose("状态属性",o,"property",entries(propertyOptions(d)),o.property)+
             note("每次交互前进一个状态，末尾回到第一项。");
      }else if(id==="switch"){
        const prop=o.property||"lit", explicit=d.properties?.[prop];
        const value=explicit?String(explicit[0])==="true":!!o.initial;
        body=control("开关属性",`<code>${escape(prop)}</code>`)+control("初始开启",check(value,v=>edit(()=>{
          o.initial=v;
          if(explicit)d.properties[prop]=v?["true","false"]:["false","true"];
        })))+control("红石",select({none:"无",signal:"输出信号",driven:"由信号控制"},o.driven?"driven":o.signal?"signal":"none",v=>edit(()=>{
          o.signal=v==="signal";o.driven=v==="driven";
        })))+text("开启音效",o,"on_sound","minecraft:block.lever.click")+text("关闭音效",o,"off_sound","minecraft:block.lever.click");
      }else if(id==="projectile"){
        const opts={break:"击碎"};
        for(const k of ["switch","cycle","motion","host"])if(c[k])opts[k]=names[k];
        body=control("命中响应",select(opts,o.action||"break",v=>edit(()=>{
          o.action=v;
          if(v==="motion")o.part=ids[0];else delete o.part;
        })))+(o.action==="motion"?choose("目标部件",o,"part",entries(ids),"main"):
             (o.action||"break")==="break"?flag("掉落方块",o,"drop"):"");
      }else if(id==="host"){
        body=note("交互转发到宿主 Java 的 PropActions.Hooks.handle。通过区域名区分用途。");
      }
      else if(id==="motion"){
        for(const [name,p] of Object.entries(motion)){
          body+=`<div class="row"><h3 class="clip">${escape(name)}</h3><span class="attr clip">${escape(p.clip)}</span></div>`;
          const trigger=p.trigger||"use";
          body+=control("触发",select({use:"右键交互",exit:"起身",projectile:"弹射物",host:"宿主调用"},trigger,v=>edit(()=>{
            if(c.seat?.exit_motion===name)delete c.seat.exit_motion;
            if(c.projectile?.part===name&&v!=="projectile")delete c.projectile;
            if(v==="exit"){
              if(!c.seat)throw Error("需要先添加座位组件");
              if(c.seat.exit_motion&&c.seat.exit_motion!==name)throw Error("其他部件已使用离座动作");
              c.seat.exit_motion=name;p.mode="pulse";
            }
            if(v==="projectile"){
              if(c.projectile&&c.projectile.part!==name)throw Error("已有命中响应，请先修改弹射物组件");
              c.projectile={action:"motion",part:name};
            }
            p.trigger=v;
          })));
          if(trigger!=="exit")body+=choose("模式",p,"mode",{toggle:"开合",pulse:"动作后复位"},"toggle");
          body+=flag("空间检查",p,"check_space",true)+choose("游戏事件",p,"event",{container:"容器开合",block:"方块开合",none:"无"},p.mode==="pulse"||trigger==="exit"?"block":"container");
          if(c.inventory?.mode==="slots"){
            const slots={"":"无"};
            for(let n=0;n<(c.inventory.rows||1)*9;n++)slots[n]="槽位 "+n;
            body+=control("储物槽",select(slots,p.slot??"",v=>edit(()=>{
              if(v===""){delete p.slot;delete p.display}
              else{
                if(Object.values(motion).some(other=>other!==p&&other.slot===+v))throw Error("这个槽位正在使用");
                p.slot=+v;
              }
            })));
            if(p.slot!==undefined){
              const sockets=Object.keys(d.sockets||{}).filter(k=>d.sockets[k].bone);
              body+=choose("展示挂点",p,"display",entries(sockets,"隐藏"),"");
            }
          }
          body+=act("motion_"+name,"编辑动画","animation","sub");
        }
        body+=note("固定外壳参与区块烘焙。活动件闲置时合批绘制，不执行逐件 Tick。");
      }
      output+=panel(names[id]||id,body,
        `<span class="attr">${escape(id)}</span>`+act("detach_"+id,"","trash","icon danger","移除组件"));
    }
    return output;
  }
  return {names,choices,entries,parts,add,remove,inspector,propertyOptions};
})();
