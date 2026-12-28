/* The Recognition area (inserted into tools/g2_review.py's page at start-up): objects, rooms, walls and calibration, the object dialog with one picture enlarged, and the labeled pictures that are not in
   training. The server does every change and every count (tools/g2_recognition.py, g2_labeling.py, g2_walls.py). Opening changes nothing. An answer for a screen or dialog that was left is not drawn.
   All text goes in as text. */
(function(){
const PAGE_SIZE=24,WALL_PAGE=15;
let D=null,view=-1,seq=0,parts=null,query="",room="",walls=null,wallSeq=0;
const h=(...a)=>window.dom.h(...a),kbd=t=>window.dom.kbd(t),plural=(...a)=>window.dom.plural(...a),day=d=>window.dom.day(d),clock=t=>window.labelParts.clock(t);
const alive=()=>tab==="recognition"&&window.viewSeq()===view;
const enc=p=>p.split("/").map(encodeURIComponent).join("/")+"?t="+TOKEN;
const src=p=>"/img/"+enc(p);
const stamp=t=>t&&t.length>=16?day(t)+", "+clock(t):"No date";
const cap=t=>t.charAt(0).toUpperCase()+t.slice(1);
const has=(o,k)=>Object.hasOwn(o,k);

// ---- picking: a run from the anchor, and where the cursor goes when pictures leave a list
function run(ids,a,b){const x=ids.indexOf(a),y=ids.indexOf(b);if(x<0||y<0)return[b];return ids.slice(Math.min(x,y),Math.max(x,y)+1)}
function nextAfter(before,cur,now){
 if(now.includes(cur))return cur;
 const i=Math.max(0,before.indexOf(cur));
 for(const id of before.slice(i+1))if(now.includes(id))return id;
 for(const id of before.slice(0,i).reverse())if(now.includes(id))return id;
 return now[0]||null}

// ---- a dialog: Esc closes the top one, and the focus goes back to what opened it
function modal(title,cls,onclose){
 const was=document.activeElement,key=was&&was.dataset?was.dataset.key:null;
 const d=h("dialog",{"aria-label":title,class:cls||null});
 d.addEventListener("close",()=>{d.remove();if(onclose&&onclose()===false)return;
  let to=was&&was.isConnected&&was!==document.body?was:null;
  if(!to&&key)to=[...document.querySelectorAll("[data-key]")].find(x=>x.dataset.key===key);
  if(to)to.focus({preventScroll:true})});
 document.body.appendChild(d);d.showModal();queueMicrotask(()=>window.placeToast&&window.placeToast());return d}          // the message goes under what the dialog holds, not behind it
function ask(title,text,okText,ok){
 const d=modal(title);
 const cancel=h("button",{autofocus:true,onclick:()=>d.close()},"Cancel");
 d.append(h("h3",{},title),h("p",{},text),h("div",{class:"dlgfoot"},cancel,h("button",{class:"danger",onclick:()=>{d.close();ok()}},okText)));cancel.focus()}
function textDialog(title,label,value,okText,ok){
 const d=modal(title),input=h("input",{"aria-label":label,maxlength:"40",value,autofocus:true});
 const use=()=>{const v=input.value.trim().toLowerCase().replace(/\s+/g," ");d.close();if(v)ok(v)};
 input.addEventListener("keydown",e=>{if(e.key==="Enter"){e.preventDefault();e.stopPropagation();use()}});
 d.append(h("h3",{},title),h("label",{},label),input,h("div",{class:"dlgfoot"},h("button",{onclick:()=>d.close()},"Cancel"),h("button",{class:"primary",onclick:use},okText)));
 input.focus();input.select()}

const tagTookOut="Undone. With that tag back G2’s camera sees a person, so the picture was taken out of training.";

// ---- training copies a delete could not remove: shown here, and removed only when asked
function openStrays(){
 const d=modal("Deleted pictures still in training","wide"),body=h("div",{class:"col"});
 const remove=rows=>ask("Remove from training?",rows.length===1?"The training copy is erased for good. If the picture is not in the Trash, this may be the last copy on this Mac.":"The training copies are erased for good. If the pictures are not in the Trash, these may be the last copies on this Mac.","Remove",
   async()=>{try{const got=await api("/api/recognition/remove-copies",{ids:rows.map(r=>r.id)});toast("Removed "+got.count+" from the training data. What G2 already learned is not unlearned.")}catch(e){toast(failed(e))}await changed();paint()});
 const paint=()=>{const rows=Array.isArray(D.strays)?D.strays:[];if(!rows.length)return d.close();
  body.replaceChildren(h("p",{},"You deleted these, but the copies G2 trains from could not be removed."),
   ...rows.map(r=>h("div",{class:"b-row between"},r.picture?h("img",{src:"/pimg/"+enc(r.id+".jpg"),alt:r.name+" training copy",style:"width:96px;border-radius:4px"}):null,h("span",{class:"grow"},h("b",{},r.name)," · "+r.file+" · "+r.why),
     h("button",{class:"danger",onclick:()=>remove([r])},"Remove…"))),
   h("div",{class:"dlgfoot"},rows.length>1?h("button",{class:"danger",onclick:()=>remove(rows)},"Remove all "+rows.length+"…"):null,h("button",{autofocus:true,onclick:()=>d.close()},"Close")))};
 d.append(h("h3",{},"Deleted pictures still in training"),body);paint()}

// ---- after any change: the page behind and the header read the new numbers
function changed(){window.refreshHeader();if(tab==="recognition")return reload()}

// ---- the page
async function show(){
 view=window.viewSeq();D=null;parts=null;walls=null;
 const opts=window.recogOpts||{};room=opts.room||"";query="";
 $("#list").replaceChildren(h("p",{class:"muted"},"Loading…"));
 await reload();if(!alive()||!D)return;
 if(!opts.folder)growBars();                              // not when a dialog is about to cover them
 if(opts.folder)openObject(opts.folder,opts.as);
 if(opts.at==="walls"){await openWalls();if(alive())jump(parts.walls)}
 else if(opts.at==="calibration")jump(parts.cal);
 else if(opts.at==="rooms")jump(parts.roomsPanel)}
// the bars grow when the screen is opened, never on its redraws; numbers, names and tracks are there from the start
function growBars(){const m=window.motion;if(!m)return;
 $("#list").querySelectorAll(".labeledbar .f,.tile .f").forEach((n,i)=>m.play(n,[{width:"0%"},{width:n.style.width}],{duration:400,delay:Math.min(i,7)*40,easing:"ease-out",fill:"backwards"}))}
function jump(el){if(!el)return;el.scrollIntoView({block:"start"});const b=el.querySelector("button,input");if(b)b.focus({preventScroll:true})}
async function reload(){
 const mine=++seq;let got;
 try{got=await api("/api/recognition")}catch(e){if(alive()&&mine===seq){if(!D)$("#list").replaceChildren(h("p",{class:"bad",role:"alert"},"Recognition could not be read. "+e.message),h("button",{class:"btn",onclick:()=>show()},"Try again"));else toast("Could not read the new numbers: "+e.message)}return}
 if(mine!==seq||!alive())return;
 D=got;draw();
 if(walls)await readWalls()}
const bad=(what,part)=>h("p",{class:"bad",role:"alert"},what+" could not be read. "+cap(part.error)+".");

const panel=(title,...kids)=>h("section",{class:"panel col","aria-label":title},h("h2",{},title),...kids);

function build(){
 const search=h("input",{type:"search","aria-label":"Find an object",placeholder:"Find an object",value:query,class:"find"});
 search.addEventListener("input",()=>{query=search.value;drawTiles()});
 parts={top:h("div",{class:"goalgrid"}),quiet:h("div",{class:"quiet"}),tilesTitle:h("h2",{}),tiles:h("div",{class:"tiles"}),roomLine:h("div",{class:"roomline small"}),
  rooms:h("div",{class:"cards"}),wallLine:h("div",{}),browse:h("div",{class:"col"}),cal:h("div",{class:"col tight"}),search};
 parts.roomsPanel=panel("Rooms",parts.rooms);
 parts.walls=panel("Walls and calibration",parts.wallLine,parts.browse,parts.cal);
 $("#list").replaceChildren(h("div",{class:"lab recog"},h("h1",{class:"areatitle t-recognition"},window.areaIcon?window.areaIcon("recognition"):null,"Recognition"),parts.top,
  h("section",{class:"panel col","aria-label":"Objects"},h("div",{class:"b-row between"},parts.tilesTitle,search),parts.roomLine,parts.tiles,parts.quiet),
  parts.roomsPanel,parts.walls))}
function draw(){
 if(!alive()||!D)return;
 if(!parts||!parts.top.isConnected)build();
 const had=document.activeElement&&$("#list").contains(document.activeElement)?document.activeElement.dataset.key:null;
 const p=D.pictures,w=D.walls;
 drawTop(p,w);drawTiles();drawRooms();drawWallLine();drawCalibration();
 if(had){const b=[...$("#list").querySelectorAll("[data-key]")].find(x=>x.dataset.key===had);if(b)b.focus({preventScroll:true})}}
function drawTop(p,w){
 const wallRow=w.error?bad("Wall pictures",w):h("div",{class:"queuecard muted"},h("span",{class:"count"},w.to_label),h("span",{class:"grow"},"wall pictures to label, lower priority"),h("button",{"data-key":"wlabel",onclick:()=>go("wlabel")},"Open"));
 if(p.error){parts.top.replaceChildren(panel("New pictures",bad("Pictures",p),wallRow));return}
 const total=p.labeled+p.to_label,share=total?Math.round(100*p.labeled/total):0,first=p.objects[0];
 parts.top.replaceChildren(
  panel("New pictures",h("div",{class:"queuecard"},h("span",{class:"big"},p.to_label),
     h("span",{class:"grow"},(p.to_label?"to label in "+plural(p.outings,"outing"):"to label")+(p.named_waiting?" · "+p.named_waiting+" named, not confirmed":"")+(p.set_aside?" · "+p.set_aside+" set aside":"")),
     h("button",{class:"primary","data-key":"label",onclick:()=>go("label")},p.to_label?"Start labeling":"Open")),wallRow),
  panel("What G2 knows",h("div",{},h("span",{class:"big"},p.objects.length)," object names · ",h("b",{},p.labeled)," pictures labeled"),
    h("div",{class:"hbar labeledbar"},h("span",{},"Labeled"),h("span",{class:"t","aria-hidden":"true"},h("span",{class:"f",style:"width:"+share+"%"})),h("b",{},share+"%")),
    first&&first.n>p.labeled*0.4?h("div",{class:"small"},"Uneven: "+first.name+" is "+first.n+" of the "+p.labeled+" labeled pictures."):null));
 parts.quiet.replaceChildren(
  p.not_in_training||p.taken_out?h("button",{class:"link","data-key":"untrained",onclick:openUntrained},[p.not_in_training?p.not_in_training+" labeled, not in training":"",p.taken_out?p.taken_out+" you took out"+(p.not_in_training?"":" of training"):""].filter(Boolean).join(" · ")):h("span",{class:"muted small"},"Every labeled picture is in training."),
  p.storage?h("span",{class:"warnline small"},"Pictures use "+p.storage.mb+" of "+p.storage.budget_mb+" MB"):"",
  Array.isArray(D.strays)&&D.strays.length?h("button",{class:"link warnline","data-key":"strays",onclick:openStrays},D.strays.length+(D.strays.length===1?" deleted picture is":" deleted pictures are")+" still in training"):"",
  D.filter?h("p",{class:"warnline small",role:"alert"},D.filter):"")}
const roomNow=()=>D.rooms.error?null:D.rooms.find(r=>r.name===room)||null;
function drawTiles(){
 const p=D.pictures,r=roomNow();
 parts.tilesTitle.textContent=r?"Objects in the "+r.name:"Objects";
 parts.roomLine.replaceChildren();
 parts.roomLine.append(h("span",{class:"muted"},"Each number is the labeled pictures listed here. Training may use more or fewer. "));
 if(p.error){parts.tiles.replaceChildren();return}
 if(r){
  const bits=[r.floor?r.floor+" floor":null,plural(r.sessions,"exploration"),plural(r.goal_sessions,"ball session"),plural(r.stops,"survey stop")].filter(Boolean);
  parts.roomLine.append(h("span",{},bits.join(" · ")+(r.saw.length?". G2 has seen here: "+r.saw.map(([k,v])=>k+" "+v).join(", "):"")+". "),
   h("button",{"data-key":"rename",onclick:()=>renameRoom(r)},"Rename room"),h("button",{class:"link","data-key":"allrooms",onclick:()=>{room="";drawTiles();drawRooms();parts.search.focus()}},"Show all rooms"))}
 let all=p.objects.map(o=>({...o,n:r?(has(r.objects,o.folder)?r.objects[o.folder]:0):o.n})).filter(o=>o.n);
 all.sort((a,b)=>b.n-a.n||a.name.localeCompare(b.name));
 const max=Math.max(1,...all.map(o=>o.n)),q=query.trim().toLowerCase(),list=all.filter(o=>o.name.toLowerCase().includes(q));
 parts.tiles.replaceChildren(...list.map(o=>h("button",{class:"tile","data-key":"o-"+o.folder,onclick:()=>openObject(o.folder,o.name,r?r.name:"")},
   h("span",{class:"r"},h("span",{},o.name),h("b",{},o.n)),h("span",{class:"t","aria-hidden":"true"},h("span",{class:"f",style:"width:"+Math.max(2,100*o.n/max)+"%"})))),
  ...(list.length?[]:[h("p",{class:"muted"},q?"No object matches.":r?"No labeled pictures are tagged with this room.":"No named pictures yet.")]))}
function drawRooms(){
 if(D.rooms.error){parts.rooms.replaceChildren(h("p",{class:"bad",role:"alert"},cap(D.rooms.error)+"."));return}
 const had=parts.rooms.contains(document.activeElement)?document.activeElement.dataset.key:null;
 parts.rooms.replaceChildren(...D.rooms.map(r=>h("button",{class:"col room","data-key":"room-"+r.name,"aria-pressed":String(room===r.name),onclick:()=>{room=room===r.name?"":r.name;drawTiles();drawRooms()}},
   h("b",{},r.name),h("span",{class:"muted small"},plural(r.pictures,"labeled picture")),
   h("span",{class:"small"},r.falls||r.bumps?[r.falls?"⚠ "+plural(r.falls,"fall"):"",r.bumps?"⚠ "+plural(r.bumps,"bump"):""].filter(Boolean).join(" · "):"No falls or bumps"))),
  ...(D.rooms.length?[]:[h("p",{class:"muted"},"No rooms yet. A room is set for each outing when you label.")]));
 if(had){const b=[...parts.rooms.children].find(x=>x.dataset.key===had);if(b)b.focus({preventScroll:true})}}
function renameRoom(r){
 textDialog("Rename room","Rename for all "+plural(r.tagged,"picture")+" tagged “"+r.name+"”",r.name,"Rename",async name=>{
  if(name===r.name)return;
  try{const got=await api("/api/recognition/rename-room",{old:r.name,new:name});room=got.room;
   toast("Renamed to “"+got.room+"” on "+plural(got.count,"picture")+". G2’s own record of falls and bumps keeps the old name.",async()=>{await api("/api/label/undo",{action:got.action});room=r.name;await changed();return"Undone."});
   await changed()}catch(e){toast(failed(e))}})}

// ---- walls and calibration
function drawWallLine(){
 const w=D.walls;
 if(w.error){parts.wallLine.replaceChildren(bad("Wall pictures",w));return}
 parts.wallLine.replaceChildren(h("div",{class:"b-row between"},
  h("span",{},w.roam+" wall pictures from roams · "+w.to_label+" to label · confirmed here: "+w.hand+" by hand, "+plural(w.accepted,"accepted guess","accepted guesses")),
  h("div",{class:"b-row"},h("button",{"data-key":"wlabel2",onclick:()=>go("wlabel")},"Label them"),
   h("button",{"data-key":"browse","aria-expanded":String(!!walls),onclick:()=>{if(walls){walls=null;wallSeq++;parts.browse.replaceChildren();drawWallLine();parts.wallLine.querySelector("[data-key=browse]").focus()}else openWalls()}},walls?"Close walls":"Browse walls"))))}
function drawCalibration(){
 const c=D.calibration;
 if(c.error){parts.cal.replaceChildren(bad("Calibration pictures",c));return}
 parts.cal.replaceChildren(h("div",{class:"muted small"},"Calibration, read-only: "+c.pictures+" pictures in "+plural(c.sets,"set")),
  h("div",{class:"callines"},c.objects.map(o=>h("button",{"data-key":"cal-"+o.object,onclick:()=>openCalibration(o.object)},h("b",{},o.object),h("span",{class:"muted small"},plural(o.sets,"set")+" · "+plural(o.pictures,"picture"))))))}
async function openCalibration(object){
 let sets;try{sets=(await api("/api/calibration")).filter(s=>s.object===object)}catch(e){return toast(failed(e))}
 if(!alive()||document.querySelector("dialog[open]"))return;
 const d=modal(object+" calibration","wide"),filter=h("input",{type:"search",placeholder:"Filter sets and pictures","aria-label":"Filter sets and pictures",autofocus:true}),body=h("div",{class:"col"});
 const about=p=>[shotName(p.label),farOf(p),p.angle_deg?p.angle_deg+" deg":"",p.exposure!=null?"brightness "+p.exposure:""].filter(Boolean).join(" · ");
 const paint=()=>{const q=filter.value.trim().toLowerCase();
  body.replaceChildren(...sets.map(s=>{const items=s.items.filter(p=>!q||(s.title+" "+about(p)+" "+p.label).toLowerCase().includes(q));if(!items.length)return"";
   return h("section",{},h("h4",{},s.title+" · "+plural(items.length,"picture")),h("p",{class:"muted small"},s.kind+". "+(s.note||"")),
    h("div",{class:"thumbs"},items.map(p=>h("figure",{},h("button",{class:"thumb","aria-label":"Enlarge: "+about(p),onclick:()=>look("/cimg/"+enc(p.path),about(p)+(p.note?" · "+p.note:"")+" · stored as "+p.label)},h("img",{loading:"lazy",decoding:"async",alt:"",src:"/cimg/"+enc(p.path)})),h("figcaption",{},about(p))))))}))};
 filter.addEventListener("input",paint);
 d.append(h("h3",{},object+" calibration"),filter,body,h("div",{class:"dlgfoot"},h("button",{onclick:()=>d.close()},"Close")));paint()}
function look(url,text){const d=modal("Picture","wide");d.append(h("img",{class:"big-img",src:url,alt:text}),h("p",{},text),h("div",{class:"dlgfoot"},h("button",{autofocus:true,onclick:()=>d.close()},"Close")))}

/* A calibration shot's label in plain words ("wall_straight": "Wall, straight on"); the label as stored is shown with the picture's details. */
const BAD_GRIPS={grab_stand:"picked up standing",low:"held too low",left:"off to the left",right:"off to the right",oneend:"held by one end",tilted:"tilted",tips:"held by the tips",touching:"touching"};
const SHOTS=[
 [/^tub_(\d+)in_(.+)$/,(d,r)=>"Tub "+d+" in away, "+r.replace(/^front_(\d+)in$/,"puck $1 in in front of it").replace(/^front_touching$/,"puck touching its front").replace(/^beside_(\w+)$/,"puck beside it, $1").replace(/^past$/,"puck past it").replace(/^(inside|outside)_(.+)$/,(x,a,b)=>"puck "+a+", "+b.replace(/_/g," "))],
 [/^puck_align_(\d+)in$/,d=>"Puck lined up "+d+" in away"],
 [/^puck_floor_(\d+)in$/,d=>"Puck on the floor "+d+" in away"],
 [/^puck_floor_side_(\d+)in(_edgewise)?$/,(d,e)=>"Puck on its side "+d+" in away"+(e?", edge on":"")],
 [/^basket_tub_(\d+)_ahead$/,d=>"Tub used as a basket "+d+" in ahead"],
 [/^basket_tub(\d+)_puck_(.+)$/,(d,r)=>"Tub used as a basket "+d+" in ahead, puck "+r.replace(/_/g," ")],
 [/^basket(\d+)_puck_(\d+)ahead$/,(d,n)=>"Basket "+d+" in away, puck "+n+" in ahead"],
 [/^bad_(.+)$/,r=>"Bad grip: "+(BAD_GRIPS[r]||r.replace(/_/g," "))],
 [/^held_good_(rest|stand)$/,r=>"Good grip: "+(r==="rest"?"at rest":"standing")],
 [/^good_full_(\d+)$/,n=>"Good grip, full, take "+n],
 [/^cylinder_side_(\w)$/,f=>"Cylinder on its side, face "+f],
 [/^cylinder_([A-D])$/,f=>"Cylinder, face "+f]];
function shotName(label){
 let l=String(label||"");if(l==="unlabelled")return"No label";
 if(l==="wall_straight")return"Wall, straight on";
 const a=l.match(/^wall_angle_(left|right)(?:_?(slight|\d+))?$/);if(a)return"Wall, angled "+a[1]+(!a[2]?"":a[2]==="slight"?" slightly":" "+a[2]+"°");
 if(/^wall_(far|near|corner)$/.test(l))return"Wall, "+l.slice(5);
 const how=[];let m;                                              // what is said after the name: the claw, the offset, a second look
 while(m=l.match(/_(?:lift(\d+)|([LR])(\d+)|(left|right)(\d+)|recheck(\d*))$/)){
  how.unshift(m[1]?"claw at "+m[1]+"°":m[2]?m[3]+" in to the "+(m[2]==="L"?"left":"right"):m[4]?m[5]+" in to the "+m[4]:"checked again"+(m[6]?" ("+m[6]+")":""));l=l.slice(0,m.index)}
 let what;
 for(const[re,say]of SHOTS){const x=l.match(re);if(x){what=say(...x.slice(1));break}}
 if(what===undefined)what=cap(l.split("_").filter(Boolean).map(w=>w.replace(/^(\d+)in$/,"$1 in")).join(" ").replace(/ (\d+ in)\b/g,", $1"));
 return[what,...how].filter(Boolean).join(", ")||String(label)}
const farOf=p=>p.distance_in==null||shotName(p.label).includes(" "+p.distance_in+" in")?"":p.distance_in+" in";
const CHIPS=[["all","All",()=>true],["shot","Calibration shots",p=>p.src==="shot"],["roam","From roams",p=>p.src==="roam"],["none","No label",p=>p.src==="roam"&&p.state==="unlabeled"]];
async function openWalls(){walls={chip:"all",shown:WALL_PAGE,data:null};drawWallLine();parts.browse.replaceChildren(h("p",{class:"muted"},"Loading…"));await readWalls()}
async function readWalls(){
 const mine=++wallSeq;let got;
 try{got=await api("/api/wall/browse")}catch(e){if(mine===wallSeq&&walls&&alive())parts.browse.replaceChildren(h("p",{class:"bad",role:"alert"},"Wall pictures could not be read. "+e.message));return}
 if(mine!==wallSeq||!walls||!alive())return;
 walls.data=got;drawWalls()}
const wallList=()=>walls.data.pictures.filter(CHIPS.find(c=>c[0]===walls.chip)[2]);
function wallCaption(p){const W=window.wallParts;
 if(p.src==="shot")return[shotName(p.label),farOf(p)].filter(Boolean).join(" · ");
 return p.state==="person"?"⊘ Person":p.state==="labeled"?W.labelText(p):"No label"}
function drawWalls(){
 const had=parts.browse.contains(document.activeElement)?document.activeElement.dataset.key:null;
 const list=wallList(),W=window.wallParts;
 parts.browse.replaceChildren(
  h("div",{class:"chips",role:"group","aria-label":"Which wall pictures"},CHIPS.map(([id,name,test])=>h("button",{"data-key":"chip-"+id,"aria-pressed":String(walls.chip===id),onclick:()=>{walls.chip=id;walls.shown=WALL_PAGE;drawWalls()}},name+" "+walls.data.pictures.filter(test).length))),
  h("div",{class:"wallgrid"},list.slice(0,walls.shown).map(p=>h("button",{class:"wthumb","data-key":"w-"+p.id,onclick:()=>openWall(p.id)},h("img",{loading:"lazy",decoding:"async",alt:"",src:W.src(p.path)}),h("span",{},wallCaption(p))))),
  list.length>walls.shown?h("button",{"data-key":"more-walls",onclick:()=>{const n=walls.shown;walls.shown+=WALL_PAGE;drawWalls();const b=parts.browse.querySelectorAll(".wthumb")[n];if(b)b.focus()}},"Show more ("+(list.length-walls.shown)+" more)"):list.length?"":h("p",{class:"muted"},"No pictures here."));
 if(had){const b=[...parts.browse.querySelectorAll("[data-key]")].find(x=>x.dataset.key===had);if(b)b.focus({preventScroll:true})}}
function openWall(id){
 const W=window.wallParts;let ids=wallList().map(p=>p.id),cur=id,busy=false,shown=null;
 const d=modal("Wall picture","wide",()=>{});
 const find=()=>walls&&walls.data.pictures.find(p=>p.id===cur);
 const move=n=>{const i=ids.indexOf(cur)+n;if(i>=0&&i<ids.length){cur=ids[i];paint()}};
 async function after(){window.refreshHeader();await reload();if(!d.isConnected)return;const now=walls?wallList().map(p=>p.id):[];cur=nextAfter(ids,cur,now);ids=now;if(!cur)return d.close();paint()}
 async function send(path,body,say){if(busy)return;busy=true;
  try{const got=await api("/api/wall/"+path,body);toast(say(got),async()=>{await api("/api/wall/undo",{action:got.action});await after();return"Undone."});await after()}catch(e){toast(failed(e))}finally{busy=false}}
 const remove=()=>{const p=find(),go=()=>send("delete",{ids:[p.id]},got=>"Moved to Trash. Restore brings it back as it was."+notDeleted(got));
  if(p.src!=="shot")return go();
  ask("Delete this calibration shot?",p.id.replace(".jpg","")+" · "+wallCaption(p)+". It goes to the Trash, where you can restore it, and leaves the Wall calibration pictures until then.","Delete 1 shot",()=>{cur=p.id;go()})};
 function change(){const p=find(),box=modal("Change label");
  const typed=h("input",{"aria-label":"Or type what it shows",maxlength:"30",placeholder:"Or type it, then Return"}),dist=h("input",{"aria-label":"Inches, if known",inputmode:"decimal",maxlength:"5",value:p.how==="hand"&&p.distance_in!=null?String(p.distance_in):""}),warn=h("p",{class:"warnline small",role:"alert"});
  const save=what=>{const v=dist.value.trim();if(v&&!(/^\d*\.?\d+$/.test(v)&&Number(v)>0&&Number(v)<600)){warn.textContent="Type inches as a number, or leave it blank.";return dist.focus()}
   box.close();send("label",{ids:[p.id],what,distance_in:v&&what!=="nothing"?Number(v):null},got=>"Saved: "+got.label+(got.confirmed?".":". Not confirmed yet: it is in the wall labeling queue."))};
  for(const i of[typed,dist])i.addEventListener("keydown",e=>{if(e.key==="Enter"){e.preventDefault();e.stopPropagation();const w=typed.value.trim()||(p.label||"");if(w)save(w)}});
  box.append(h("h3",{},"Change label"),h("label",{},"Inches from the camera to the base of the thing, if known"),dist,warn,h("label",{},"What does it show?"),
   h("div",{class:"chips"},["nothing",...W.KINDS,...walls.data.words].map((w,i)=>h("button",{autofocus:i===0||null,"aria-pressed":String(p.label===w),onclick:()=>save(w)},w))),typed,
   h("div",{class:"dlgfoot"},h("button",{onclick:()=>box.close()},"Cancel")))}
 function paint(){
  const p=find();if(!p)return d.close();
  const had=d.contains(document.activeElement)?document.activeElement.dataset.key:"close";
  const lines=p.src==="shot"?[["Label",shotName(p.label)],["Stored as",p.label],["Distance",p.distance_in!=null?p.distance_in+" in":"not given"],["Angle",p.angle_deg?p.angle_deg+" deg":""],["Set",p.set||""],["Flags",p.flags.join("; ")],["Note",p.note]]
   :[["Label",p.state==="person"?"Person: used for nothing":p.state==="labeled"?W.labelText(p)+" · "+(p.how==="accepted"?"accepted guess":"by hand")+(p.waits?" · not confirmed":""):"No label"],["G2 read",W.guessText(p.guess)||"no reading"],["Taken",stamp(p.time)]];
  const b=(key,text,run,cls)=>h("button",{"data-key":key,class:cls||null,onclick:run},text);
  shown=p.id;
  d.replaceChildren(h("h3",{},(p.src==="shot"?"Calibration shot":"Wall picture from a roam")+" · "+(ids.indexOf(cur)+1)+" of "+ids.length),
   h("img",{class:"big-img",alt:wallCaption(p),src:W.src(p.path)}),
   h("table",{class:"facts"},lines.filter(x=>x[1]).map(([k,v])=>h("tr",{},h("th",{},k),h("td",{},v)))),
   h("div",{class:"dlgfoot"},b("prev","‹ Left",()=>move(-1)),b("next","Right ›",()=>move(1)),p.src==="roam"?b("change","Change label",change):null,b("del",["Delete ",kbd("⌫")],remove,"danger"),b("close","Close",()=>d.close())));
  const f=d.querySelector("[data-key="+(had||"close")+"]");if(f)f.focus()}
 d.addEventListener("keydown",e=>{if(e.metaKey||e.ctrlKey||e.altKey)return;
  if(e.key==="ArrowLeft"){e.preventDefault();move(-1)}else if(e.key==="ArrowRight"){e.preventDefault();move(1)}
  else if((e.key==="Backspace"||e.key==="Delete")&&find()){e.preventDefault();if(!e.repeat)remove()}});
 paint()}

// ---- pictures of one object, and the labeled pictures that are not in training
function openObject(folder,name,inRoom){
 let only=inRoom||"";
 openSet({title:name||folder,load:async()=>{const got=await api("/api/recognition/object?folder="+encodeURIComponent(folder));
   const pics=got.pictures.filter(p=>!only||p.room===only),notes=[];
   if(got.waiting)notes.push(h("button",{class:"link",onclick:()=>{for(const d of[...document.querySelectorAll("dialog[open]")].reverse())d.close();go("label")}},plural(got.waiting,"more picture")+" of this name "+(got.waiting===1?"waits":"wait")+" for Confirm"));
   if(got.in_training)notes.push(h("span",{},"Training uses "+plural(got.in_training,"picture")+" named "+got.name+"."+(got.gone_from_library?" "+got.gone_from_library+" of them "+(got.gone_from_library===1?"is":"are")+" no longer listed here.":"")));
   if(got.aside)notes.push(h("span",{},got.aside+" not shown here (a person, a near-duplicate or set aside by the clean-up): listed under “labeled, not in training”."));
   if(only)notes.push(h("button",{class:"link",onclick:e=>{only="";e.target.closest("dialog").refresh()}},"Showing only the "+only+": show all rooms"));
   return{...got,title:got.name+" · "+plural(pics.length,"picture"),groups:[{pictures:pics}],notes}}})}
function openUntrained(){
 openSet({title:"Labeled, not in training",grouped:true,load:async()=>{const got=await api("/api/recognition/untrained");
  return{...got,title:got.n||!got.taken_out?got.n+" labeled, not in training":got.taken_out+" you took out of training",groups:got.groups.map(g=>g.yours?{title:g.name+" ("+g.pictures.length+")",note:"Add all leaves these out. To add one back, select it alone.",pictures:g.pictures}:{title:g.name+" · "+g.pictures.length+" · "+reasons(g.pictures),pictures:g.pictures}),
   notes:[h("span",{},"Delete is how a picture is taken out for good.")]}}})}
function reasons(ps){const by={};for(const p of ps)by[p.why]=(by[p.why]||0)+1;return Object.entries(by).map(([k,n])=>k+(Object.keys(by).length>1?" "+n:"")).join(", ")}

async function openSet(spec){
 const d=modal(spec.title,"wide pset",()=>{S.closed=true});
 const S={data:null,shown:PAGE_SIZE,sel:new Set(),cur:null,anchor:null,chain:Promise.resolve(),pending:0,going:new Set(),undoing:null,undo:[],closed:false,read:0,big:null,lastDel:0};
 const all=()=>S.data.groups.flatMap(g=>g.pictures),ids=()=>all().map(p=>p.id),byId=id=>all().find(p=>p.id===id);
 const shownIds=()=>ids().slice(0,S.shown);
 const targets=()=>S.sel.size?all().filter(p=>S.sel.has(p.id)):[byId(S.cur)].filter(Boolean);
 const head=h("div",{}),notes=h("div",{class:"b-row small muted"}),grid=h("div",{class:"setgrid",role:"listbox","aria-multiselectable":"true","aria-label":"Pictures"}),more=h("div",{});
 const name=nameBox(()=>S.data,n=>rename(targets(),n));
 const selLine=h("div",{class:"small","aria-live":"polite"}),roomChips=h("div",{class:"chips",role:"group","aria-label":"Room for the selected pictures"});
 const person=h("button",{onclick:()=>flag(targets())},"Person ",kbd("P")),del=h("button",{class:"danger",onclick:()=>remove(targets())},"Delete ",kbd("⌫")),add=h("button",{onclick:()=>addToTraining(mayAdd(targets()))},"Add to training…"),
   addAll=h("button",{class:"primary",onclick:()=>addToTraining(all().filter(p=>p.addable&&!p.taken))});
 // a picture taken out by hand goes back only when it is the one picked
 const mayAdd=t=>t.filter(p=>!p.training&&(spec.grouped?p.addable:!p.person)&&(t.length===1||!p.taken));
 d.append(head,notes,h("div",{class:"setcols"},h("div",{class:"col setmain"},grid,more),
   h("div",{class:"col setside"},selLine,h("label",{},"Name"),name.node,h("label",{},"Room"),roomChips,h("div",{class:"b-row"},person,del),add,spec.grouped?addAll:null,
    h("button",{onclick:()=>{S.sel=new Set(shownIds());paint()}},"Select all shown ",kbd("A")),h("button",{onclick:undo},"Undo ",kbd("Z")))),
  h("div",{class:"dlgfoot"},h("span",{class:"muted small lead"},"Click selects, ⇧ a run. Double-click or ",kbd("↩")," enlarges."),h("button",{onclick:()=>d.close()},"Close")));

 async function read(){
  const mine=++S.read;let got;
  try{got=await spec.load()}catch(e){if(!S.closed&&mine===S.read){if(!S.data)head.replaceChildren(h("h3",{},spec.title),h("p",{class:"bad",role:"alert"},"The pictures could not be read. "+e.message));else toast("Could not read the pictures: "+e.message)}return}
  if(S.closed||mine!==S.read)return;
  const before=S.data?ids():[];S.data=got;const now=ids();
  S.sel=new Set([...S.sel].filter(id=>now.includes(id)));S.cur=S.cur?nextAfter(before,S.cur,now):now[0]||null;S.anchor=now.includes(S.anchor)?S.anchor:S.cur;
  paint();if(S.big)S.big.paint(before)}
 d.refresh=read;
 function paint(){
  if(!S.data)return;const had=grid.contains(document.activeElement);
  head.replaceChildren(h("h3",{},S.data.title));notes.replaceChildren(...S.data.notes);
  let left=S.shown;const out=[];
  for(const g of S.data.groups){if(left<=0)break;const some=g.pictures.slice(0,left);left-=some.length;
   if(g.title)out.push(h("h4",{},g.title));
   if(g.note)out.push(h("p",{class:"muted small"},g.note));
   out.push(h("div",{class:"setrow"},some.map(card)))}
  grid.replaceChildren(...(out.length?out:[h("p",{class:"muted"},"No pictures here now.")]));
  const n=ids().length;
  more.replaceChildren(...(n>S.shown?[h("button",{onclick:()=>{const first=ids()[S.shown];S.shown+=PAGE_SIZE;S.cur=first;paint();focusCur()}},"Show more ("+(n-S.shown)+" more)")]:[]));
  side();if(had)focusCur()}
 function card(p){
  return h("div",{class:"pic"+(p.person?" person":""),role:"option",tabindex:p.id===S.cur?"0":"-1","data-id":p.id,"aria-selected":String(S.sel.has(p.id)),
    "aria-label":p.name+", "+stamp(p.time)+(p.room?", "+p.room:"")+(p.training?", in training":", not in training: "+p.why),
    onclick:e=>click(p.id,e),ondblclick:()=>enlarge(p.id),onfocus:()=>{if(S.cur!==p.id){S.cur=p.id;side()}}},
   h("img",{loading:"lazy",decoding:"async",alt:"",draggable:"false",src:src(p.path)}),
   h("div",{class:"cap"},h("span",{},stamp(p.time)),h("span",{class:"muted"},p.training?(p.room||""):!spec.grouped?p.why:p.taken?p.name:p.why==="reason not known"?(p.room||""):p.why)))}
 const cardOf=id=>[...grid.querySelectorAll(".pic")].find(c=>c.dataset.id===id);
 function focusCur(){const c=cardOf(S.cur);if(c){c.focus({preventScroll:true});c.scrollIntoView({block:"nearest"})}}
 function marks(){for(const c of grid.querySelectorAll(".pic")){c.setAttribute("aria-selected",String(S.sel.has(c.dataset.id)));c.setAttribute("tabindex",c.dataset.id===S.cur?"0":"-1")}side()}
 function click(id,e){
  if(e.detail>1)return;                                  // the second click of a double-click enlarges; it must not undo the first one's selection
  if(e.shiftKey)for(const x of run(ids(),S.anchor,id))S.sel.add(x);
  else{if(S.sel.has(id))S.sel.delete(id);else S.sel.add(id);S.anchor=id}
  S.cur=id;marks();const c=cardOf(id);if(c)c.focus({preventScroll:true})}
 function side(){
  const t=targets();
  selLine.textContent=!t.length?"Nothing selected":S.sel.size?plural(t.length,"picture")+" selected":"The picture with the cursor";
  const one=t.length&&t.every(p=>p.room===t[0].room)?t[0].room:null;
  const had=roomChips.contains(document.activeElement)?document.activeElement.textContent:null;
  roomChips.replaceChildren(...S.data.rooms.map(r=>h("button",{"aria-pressed":String(one===r),disabled:!t.length,onclick:()=>setRoom(targets(),r)},r)),h("button",{disabled:!t.length,onclick:()=>newRoom(targets())},"+ new"));
  if(had){const b=[...roomChips.children].find(x=>x.textContent===had);if(b)b.focus()}
  person.disabled=del.disabled=!t.length;name.disable(!t.length);
  const may=mayAdd(t);
  add.hidden=!may.length;add.textContent="Add "+(may.length>1?may.length+" ":"")+"to training…";
  if(spec.grouped){const n=all().filter(p=>p.addable&&!p.taken).length;addAll.hidden=!n;addAll.textContent="Review and add all "+n+"…"}}

 // one request for one action, however many pictures, one after another in the order asked. The pictures are read again when the last one is answered.
 // `clear`: the selection goes once it is done; a refused action keeps it, as the screen shows
 function queue(run){S.pending++;S.read++;
  return S.chain=S.chain.then(run).catch(e=>toast(failed(e))).then(async()=>{if(--S.pending)return;S.going.clear();await read();await changed()}).catch(e=>console.error(e))}
 function send(path,body,say,clear){
  queue(async()=>{const got=await api("/api/recognition/"+path,body),step={action:got.action,at:(body.ids||[])[0]};S.undo.push(step);if(clear)S.sel.clear();
   toast(say(got),async()=>{const i=S.undo.indexOf(step);if(i<0)return"That is already undone.";S.undo.splice(i,1);await queue(()=>back(step));return"Undone."})})}
 // the cursor goes back to the picture that was undone
 async function back(step){await api("/api/label/undo",{action:step.action});if(!S.closed){await read();
   if(!S.closed&&ids().includes(step.at)){S.cur=S.anchor=step.at;paint();focusCur();if(S.big)S.big.paint(ids())}}await changed()}
 // keys pressed meanwhile wait for it: they are meant for the picture that comes back
 function undo(){const done=queue(async()=>{const a=S.undo.pop();if(!a)return toast("Nothing to undo here.");try{await back(a);toast("Undone.")}catch(e){toast("Not undone: "+e.message)}});
  S.undoing=done;done.then(()=>{if(S.undoing===done)S.undoing=null})}
 const later=(e,handler,target)=>{e.preventDefault();const k={key:e.key,shiftKey:e.shiftKey,metaKey:e.metaKey,ctrlKey:e.ctrlKey,altKey:e.altKey,repeat:e.repeat,preventDefault(){}};S.undoing.then(()=>handler({...k,target:target()}))};
 const pick=t=>t.map(p=>p.id);
 function rename(t,n){if(!t.length||!n)return;name.clear();
  send("correct",{ids:pick(t),name:n},got=>"Renamed "+plural(got.count,"picture")+" to “"+got.name+"”."+(got.waiting?" "+plural(got.waiting,"picture")+" not in training "+(got.waiting===1?"waits":"wait")+" for Confirm.":" The training "+(got.count===1?"copy moved":"copies moved")+" with "+(got.count===1?"it":"them")+"."),true)}
 function setRoom(t,r){if(t.length)send("room",{ids:pick(t),room:r},got=>"Room set to "+got.room+" for "+plural(got.count,"picture")+".")}
 function newRoom(t){textDialog("New room","Name of the room","","Use this room",r=>setRoom(t,r))}
 function flag(t){if(t.length)send("person",{ids:pick(t)},got=>got.marked?"Marked "+plural(got.count,"picture")+" as a person."+(got.taken?" The training "+(got.taken===1?"copy was":"copies were")+" taken out.":" Kept out of training."):"Person flag removed.")}
 // a picture on its way to the Trash leaves the screen at once, so the next key is for the next one
 function drop(gone){const before=ids();for(const id of gone)S.going.add(id);for(const g of S.data.groups)g.pictures=g.pictures.filter(p=>!S.going.has(p.id));
  if(S.cur)S.cur=nextAfter(before,S.cur,ids());paint();if(S.big)S.big.paint(before)}
 function remove(t){if(!t.length)return;
  if(!S.sel.size&&Date.now()-S.lastDel<600)return;                          // a key pressed twice in a hurry takes one picture
  S.lastDel=Date.now();const go=()=>{drop(pick(t));send("delete",{ids:pick(t)},got=>plural(got.count,"picture")+" moved to Trash, with any training copy. What G2 already learned is not unlearned."+notDeleted(got),true)};
  if(t.length>1)ask("Delete "+plural(t.length,"picture")+"?","They go to the Trash, where you can restore them.","Delete "+plural(t.length,"picture"),go);else go()}
 async function addToTraining(t){
  const want=t.filter(p=>!p.training);if(!want.length)return toast("These are in training already.");
  let r;try{r=await api("/api/recognition/add/review",{ids:pick(want)})}catch(e){return toast(failed(e))}
  if(!d.isConnected)return;
  confirmAdd(r,async got=>{S.sel.clear();S.undo=[];await read();await changed();
   toast("✓ "+plural(got.added,"picture")+" added to training."+(got.failed.length?" "+got.failed.length+" could not be added.":""));
   if(got.batch)api("/api/label/gallery",{batch:got.batch}).then(x=>toast(x.words.join(" "))).catch(()=>toast("G2’s answer could not be read. The pictures are in training on this Mac, and G2 gets them with the next sync."))})}
 function enlarge(id){
  if(S.big)return;S.cur=id;marks();
  let editing=null;
  const big=modal("Picture","wide one",()=>{S.big=null;if(!S.closed)setTimeout(focusCur,0)});
  const nb=nameBox(()=>S.data,n=>{editing=null;const p=byId(S.cur);if(p)rename([p],n)});
  const move=n=>{const l=ids(),i=l.indexOf(S.cur)+n;if(i>=0&&i<l.length){S.cur=l[i];editing=null;if(i>=S.shown){S.shown+=PAGE_SIZE;paint()}else marks();draw()}};
  const one=()=>{const p=byId(S.cur);return p?[p]:[]};
  function draw(){
   const p=byId(S.cur);if(!p)return big.close();
   const l=ids(),had=big.contains(document.activeElement)?document.activeElement.dataset.key:"close";
   const b=(key,text,run,cls)=>h("button",{"data-key":key,class:cls||null,onclick:run},text);
   const tags=p.tags.length?h("div",{class:"chips"},h("span",{class:"muted"},"sees:"),p.tags.map(t=>h("button",{"data-key":"tag-"+t,"aria-label":"Remove the tag "+t+" as wrong",title:"Wrong? Remove this tag",onclick:()=>untag(p,t)},t+" ×"))):h("p",{class:"muted small"},"The detector saw nothing it knows.");
   const edit=editing==="name"?h("div",{class:"col tight"},h("label",{},"Correct name"),nb.node)
    :editing==="room"?h("div",{class:"chips",role:"group","aria-label":"Room for this picture"},S.data.rooms.map(r=>h("button",{"data-key":"r-"+r,"aria-pressed":String(p.room===r),onclick:()=>{editing=null;setRoom([p],r)}},r)),b("r-new","+ new",()=>{editing=null;newRoom([p])})):"";
   big.classList.toggle("editing",!!editing);
   big.replaceChildren(h("h3",{},p.name+" · "+(l.indexOf(p.id)+1)+" of "+l.length),h("img",{class:"big-img",src:src(p.path),alt:p.name+", "+stamp(p.time)}),
    h("table",{class:"facts"},[["Name",p.name],["Taken",stamp(p.time)],["Room",p.room||"not set"],["Person",p.person?"marked: a person is in it":"no"],["Training",p.training?"In training":"Not in training: "+p.why]].map(([k,v])=>h("tr",{},h("th",{},k),h("td",{},v)))),
    tags,edit,
    h("div",{class:"dlgfoot"},b("prev","‹ Left",()=>move(-1)),b("next","Right ›",()=>move(1)),b("name","Correct name",()=>{editing="name";draw();nb.clear();nb.focus()}),b("room","Change room",()=>{editing=editing==="room"?null:"room";draw();const f=big.querySelector("[data-key^='r-']");if(f)f.focus()}),
     b("person",["Person ",kbd("P")],()=>flag(one())),b("del",["Delete ",kbd("⌫")],()=>remove(one()),"danger"),!p.training&&p.addable!==false&&!p.person?b("add","Add to training…",()=>addToTraining(one())):null,b("close","Close",()=>big.close())));
   if(editing!=="name"){const f=[...big.querySelectorAll("[data-key]")].find(x=>x.dataset.key===had)||big.querySelector("[data-key=close]");if(f)f.focus()}}
  async function untag(p,label){
   try{await api("/api/pictures/label",{path:p.path,label});toast("Removed the tag: "+label,async()=>{const got=await api("/api/pictures/label",{path:byId(p.id)?byId(p.id).path:p.path,label,restore:true});await read();return got.taken_out?tagTookOut:"Undone."});await read()}catch(e){toast(failed(e))}}
  big.addEventListener("keydown",function bigKey(e){
   if(/^(INPUT|TEXTAREA)$/.test((e.target||{}).tagName||"")||e.metaKey||e.ctrlKey||e.altKey)return;
   if(S.undoing&&e.key!=="Escape"&&e.key!=="Tab")return later(e,bigKey,()=>big);
   if(e.key==="ArrowLeft"){e.preventDefault();move(-1)}else if(e.key==="ArrowRight"){e.preventDefault();move(1)}
   else if(e.key==="Backspace"||e.key==="Delete"){e.preventDefault();if(!e.repeat)remove(one())}
   else if(e.key.toLowerCase()==="p"){e.preventDefault();if(!e.repeat)flag(one())}
   else if(e.key.toLowerCase()==="z"){e.preventDefault();if(!e.repeat)undo()}});
  S.big={paint:before=>{const l=ids();if(!l.length)return big.close();if(!l.includes(S.cur))S.cur=nextAfter(before,S.cur,l);draw()}};
  draw();const c=big.querySelector("[data-key=next]");if(c)c.focus()}
 d.addEventListener("keydown",function setKey(e){
  if(e.target.closest("dialog")!==d||/^(INPUT|TEXTAREA)$/.test(e.target.tagName)||!S.data)return;
  if(S.undoing&&e.key!=="Escape"&&e.key!=="Tab")return later(e,setKey,()=>cardOf(S.cur)||d);
  const k=e.key,low=k.toLowerCase();
  if((e.metaKey||e.ctrlKey)&&low==="z"){e.preventDefault();return undo()}
  if(e.metaKey||e.ctrlKey||e.altKey)return;
  const onCard=e.target.classList.contains("pic");
  if(onCard&&["ArrowLeft","ArrowRight","ArrowUp","ArrowDown"].includes(k)){e.preventDefault();
   const l=ids().slice(0,S.shown),row=e.target.parentNode,cols=getComputedStyle(row).gridTemplateColumns.split(" ").length;
   const to=l[Math.max(0,Math.min(l.length-1,l.indexOf(S.cur)+{ArrowLeft:-1,ArrowRight:1,ArrowUp:-cols,ArrowDown:cols}[k]))];
   if(e.shiftKey)for(const x of run(l,S.anchor,to))S.sel.add(x);else S.anchor=to;S.cur=to;marks();focusCur()}
  else if(onCard&&k===" "){e.preventDefault();if(S.sel.has(S.cur))S.sel.delete(S.cur);else S.sel.add(S.cur);S.anchor=S.cur;marks()}
  else if(onCard&&k==="Enter"){e.preventDefault();if(!e.repeat)enlarge(S.cur)}
  else if(low==="a"){e.preventDefault();S.sel=new Set(shownIds());marks()}
  else if(low==="n"){e.preventDefault();name.focus()}
  else if(low==="p"){e.preventDefault();if(!e.repeat)flag(targets())}
  else if(low==="z"){e.preventDefault();if(!e.repeat)undo()}
  else if(k==="Backspace"||k==="Delete"){e.preventDefault();if(!e.repeat)remove(targets())}});
 d.addEventListener("cancel",e=>{if(e.target===d&&S.sel.size){e.preventDefault();S.sel.clear();marks();focusCur()}});          // Esc clears the selection first, then closes
 head.replaceChildren(h("h3",{},spec.title),h("p",{class:"muted"},"Loading…"));
 await read();focusCur()}

/* A name box with the labeling screen's suggestions and near-match hint. */
function nameBox(data,use){
 const P=window.labelParts,input=h("input",{type:"text","aria-label":"Name",placeholder:"Type a name, then Return",autocomplete:"off",spellcheck:"false",maxlength:"80"});
 const hint=h("div",{}),list=h("div",{class:"sugg"}),node=h("div",{class:"namebox"},input,hint,list);let hi=0,rows=[];
 const paint=()=>{const text=input.value.trim();hint.replaceChildren();list.replaceChildren();rows=[];if(!text)return;
  const names=data().names,got=P.suggest(text,names);rows=got.rows;hi=Math.max(0,Math.min(hi,rows.length-1));
  if(got.hint)hint.replaceChildren(h("div",{class:"hint"},got.hint));list.replaceChildren(...P.suggestButtons(got,names,hi,use))};
 input.addEventListener("input",()=>{hi=0;paint()});
 input.addEventListener("keydown",e=>{
  if(e.key==="ArrowDown"){hi=Math.min(rows.length-1,hi+1);paint();e.preventDefault()}
  else if(e.key==="ArrowUp"){hi=Math.max(0,hi-1);paint();e.preventDefault()}
  else if(e.key==="Enter"){e.preventDefault();e.stopPropagation();if(rows[hi]&&!e.repeat)use(rows[hi])}
  else if(e.key==="Escape"&&input.value){e.preventDefault();e.stopPropagation();input.value="";paint()}});
 return{node,clear:()=>{input.value="";paint()},focus:()=>input.focus(),disable:v=>{input.disabled=v}}}

/* The same Confirm as labeling: what will be added, what will not, and the room asked for when some have none. */
function confirmAdd(r,done){
 hideToast();const d=modal("Add to training?");let chosen="",sent=false;
 const yes=h("button",{class:"primary",autofocus:!r.no_room||null,disabled:!r.add,onclick:async()=>{if(sent)return;sent=true;
   try{const got=await api("/api/recognition/add/confirm",{ids:r.ids,room:chosen});d.close();done(got)}catch(e){toast(failed(e));sent=false}}},r.no_room?"Confirm without a room":"Confirm");
 const chips=h("div",{class:"chips",role:"group","aria-label":"Which room was this"});
 const pick=v=>{chosen=v;yes.textContent="Confirm";paintChips();yes.focus()};
 const paintChips=()=>chips.replaceChildren(...[...new Set([...r.rooms,...(chosen?[chosen]:[])])].map(v=>h("button",{"aria-pressed":String(chosen===v),onclick:()=>pick(v)},v)),h("button",{onclick:()=>textDialog("New room","Name of the room","","Use this room",pick)},"+ new"));
 paintChips();
 d.append(h("h3",{},"Add to training?"),h("div",{class:"col"},
   r.no_room?h("div",{class:"ask"},h("b",{},"⚠ "+plural(r.no_room,"picture")+" "+(r.no_room===1?"has":"have")+" no room. Which room was it?"),chips):null,
   r.filter?h("p",{class:"warnline",role:"alert"},r.filter):null,
   h("p",{class:"big"},plural(r.add,"picture")+" will be added to training"),
   r.names.length?h("table",{},h("tr",{},h("th",{},"Name"),h("th",{},"Pictures"),h("th",{},"In training now")),r.names.map(x=>h("tr",{},h("td",{},x.name),h("td",{},x.n),h("td",{},x.already)))):null,
   r.names.length?h("p",{class:"muted small"},"“In training now” also counts older pictures that are no longer listed here."):null,
   r.not_added.length?h("p",{class:"warnline"},plural(r.not_added.length,"picture")+" will not be added: "+r.not_added.map(x=>x.name+" ("+x.why+")").join(", ")+"."):null,
   h("p",{class:"muted small"},"Nothing joins training until you press Confirm.")),
  h("div",{class:"dlgfoot"},h("button",{onclick:()=>d.close()},"Go back"),yes));
 if(!r.no_room)yes.focus()}

window.dialogs={modal,ask};
window.recogView={show,_logic:{run,nextAfter}};
})();
