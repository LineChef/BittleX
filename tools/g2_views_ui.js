/* Moving between the first screen (the Bridge, tools/g2_bridge_ui.js) and the views, and reading a view's data (inserted into tools/g2_review.py's page at start-up). An answer that arrives for a view
   that was left, or for an older read of the same view, is dropped: it must never be drawn under another view's name. */
(function(){
const MEMORY=["facts","exchanges","observations"],DIALOGS=["sync","trash"];          // the three names of the one Memory page; what opens over a view
const AREAS=[["Goals",["goals"]],["Recognition",["recognition","label","wlabel"]],["Memory",MEMORY]];
let seq=0,loaded=null,shown=false;
const viewSeq=()=>seq;
const loadedIs=name=>loaded===name;
const areaOf=name=>AREAS.find(a=>a[1].includes(name))||["",[name]];
const nameOf=name=>(TABS.find(t=>t[0]===name)||[name,name])[1];

// links and --tab names of the views that Recognition replaced
const OLD={pictures:["recognition"],looks:["recognition"],walls:["recognition","walls"],calibration:["recognition","calibration"],rooms:["recognition","rooms"]};
const OWN={recognition:"recogView",label:"labelView",wlabel:"wallView",facts:"memoryView",exchanges:"memoryView",observations:"memoryView"};        // these read their own data
async function load(){
 if(tab==="bridge")return window.bridge.show();
 window.bridge.leave();
 if(Object.hasOwn(OWN,tab))return window[OWN[tab]].show();
 const want=tab,mine=++seq,stale=()=>mine!==seq||tab!==want;          // Goals
 const list=$("#list");list.replaceChildren(el("p","muted","Loading…"));
 try{const got=await api("/api/goals");if(stale())return;data=got;loaded=want}
 catch(e){if(stale())return;loaded=null;list.replaceChildren(el("p","bad","Goals could not be read: "+e.message));return}
 render();clearTimeout(window.ct);window.ct=setTimeout(window.refreshHeader,300)}

// opts: {goal, all} (a goal, or all its attempts) {folder, as} (an object) {room} {at} (a part of Recognition)
function show(name,opts){opts=opts||{};
 if(DIALOGS.includes(name)){const first=shown?null:show("bridge");window.syncView[name]();
  // a step in the history of its own, so that Back closes it and stays on the view below
  if(route(location.hash).name!==name)history.pushState({dialog:name},"","#"+name);return first||Promise.resolve()}
 shown=true;
 const before=tab;
 for(const d of document.querySelectorAll("dialog[open]"))d.close();
 const within=name==="goals"&&before==="goals"&&loaded==="goals";      // from one goal view to another: the data read for this area is still the same
 window.justOpened=name==="goals";          // the goal views draw their charts in once, when opened, and not when redrawn
 tab=name;seq++;if(!within){loaded=null;data=[]}
 window.goalRoute={goal:name==="goals"&&opts.goal||null,all:name==="goals"&&!!opts.all};
 window.recogOpts=name==="recognition"?opts:null;
 const home=name==="bridge";
 window.memoryOpts=MEMORY.includes(name)?opts:null;
 $("#view").classList[name==="goals"||MEMORY.includes(name)?"add":"remove"]("goalarea");          // Goals and Memory are drawn like the Bridge
 $("#view").classList[Object.hasOwn(OWN,name)?"add":"remove"]("labarea");  // and so are Recognition and the labeling screens
 $("#bridge").hidden=!home;$("#view").hidden=home;
 if(!within)$("#list").replaceChildren();
 if(name!==before){const box=$(home?"#bridge":"#view");box.classList.remove("enter");void box.offsetWidth;box.classList.add("enter");          // a view fades and scales in when it opens
  if(home)window.bridge.returned()}
 window.drawHead();window.scrollTo(0,0);
 if(!home)refreshHeader();
 if(within){render();return Promise.resolve()}
 return load()}

// "#goals", "#goals/<goal>", "#goals/<goal>/attempts", "#recognition/<part>"
const inside=(name,opts)=>name==="goals"&&opts&&opts.goal?"/"+opts.goal+(opts.all?"/attempts":""):name==="recognition"&&opts&&opts.at?"/"+opts.at:"";
function route(hash){const [name,part,more]=String(hash||"").replace("#","").split("/");
 if(Object.hasOwn(OLD,name))return{name:OLD[name][0],opts:{at:OLD[name][1]||null}};
 if(!TABS.some(t=>t[0]===name))return{name:"bridge",opts:{}};
 return{name,opts:name==="goals"?{goal:part||null,all:more==="attempts"}:name==="recognition"?{at:part||null}:{}}}
const fromHash=()=>route(location.hash);
function go(name,opts){if(DIALOGS.includes(name))return show(name);
 const want=name==="bridge"?"":name+inside(name,opts);if((location.hash||"").replace("#","")!==want)history.pushState(null,"",want?"#"+want:location.pathname);return show(name,opts)}
function fromAddress(){const {name,opts}=fromHash(),r=window.goalRoute||{};if(DIALOGS.includes(name))return void show(name);
 const open=[...document.querySelectorAll("dialog[open]")];if(open.some(d=>["Sync","Trash"].includes(d.getAttribute("aria-label"))))for(const d of open.reverse())d.close();if(name!==tab||(name==="goals"&&(opts.goal!==r.goal||opts.all!==r.all)))show(name,opts)}

const typing=()=>/^(INPUT|TEXTAREA|SELECT)$/.test((document.activeElement||{}).tagName||"");
function keys(e){
 if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="k"){e.preventDefault();window.bridge.search();return}
 if(document.querySelector("dialog[open]"))return;
 if(tab==="label"&&window.labelView.key(e)){e.preventDefault();return}
 if(tab==="wlabel"&&window.wallView.key(e)){e.preventDefault();return}
 if(e.key==="Escape"){
  if(typing()){document.activeElement.blur()}
  else if(tab==="goals"&&window.goalArea&&window.goalArea.back()){}          // all attempts -> the goal
  else if(tab!=="bridge"){go("bridge")}
  else return;
  e.preventDefault();return}
 if(typing()||e.metaKey||e.ctrlKey||e.altKey)return;
 if((tab==="bridge"||tab==="goals")&&/^[1-9]$/.test(e.key)){const id=window.bridge.goalIds()[+e.key-1];if(id){window.bridge.from("g-"+id);go("goals",{goal:id})}}}

// a dialog that is closed leaves its address: back over its own step, or, when the page was opened at it, in place
function closedDialog(){if(!DIALOGS.includes(route(location.hash).name))return;
 if(history.state&&history.state.dialog)history.back();else history.replaceState(null,"",tab==="bridge"?location.pathname:"#"+tab)}

// ---- while an undo is on its way, keys wait for it, then act in the order pressed
function keyGate(){let wait=null;
 return{until(done){wait=done;done.then(()=>{if(wait===done)wait=null});return done},
  held(run){if(!wait)return false;wait.then(run);return true}}}
function hideToast(){const t=document.querySelector("#toast");if(t)t.style.display="none"}

function startViews(){
 window.addEventListener("hashchange",fromAddress);window.addEventListener("popstate",fromAddress);
 document.addEventListener("keydown",keys);
 document.addEventListener("visibilitychange",()=>{if(!document.hidden&&tab==="bridge")window.bridge.show()});
 const start=fromHash();show(start.name,start.opts)}

Object.assign(window,{load,show,go,startViews,viewSeq,loadedIs,areaOf,closedDialog,keyGate,hideToast});
})();
