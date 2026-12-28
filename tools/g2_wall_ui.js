/* Labeling the wall pictures, roam by roam (inserted into tools/g2_review.py's page at start-up). The server does every change (tools/g2_walls.py); this file draws the open roam and sends one action at a
   time, in the order pressed. G2's guess is never filled in and there is no accept-all. An answer for a screen that was left is not drawn. All text goes in as text. */
(function(){
const KINDS=["wall","door","corner","chair","box"];
let D=null,cur=null,view=-1,lastDel=0,sending=0,version=0,chain=Promise.resolve(),drag=null,dragEnded=false,gate=keyGate(),parts=null;
let before=null;                              // what was picked before the last click, which a double-click puts back
const memory=new Map();                       // roam id -> {cur, anchor, sel, undo, done}
const cards=new Map();
const h=(...a)=>window.dom.h(...a),kbd=t=>window.dom.kbd(t),plural=(...a)=>window.dom.plural(...a),day=d=>window.dom.day(d),clock=t=>window.labelParts.clock(t),norm=x=>window.labelParts.norm(x);
const alive=()=>tab==="wlabel"&&window.viewSeq()===view;
const roam=()=>D&&D.roams.find(r=>r.id===cur);
const list=()=>(roam()||{pictures:[]}).pictures;
const mem=id=>{if(!memory.has(id))memory.set(id,{cur:null,anchor:null,sel:new Set(),undo:[],done:null});return memory.get(id)};
const index=()=>{const i=list().findIndex(p=>p.id===mem(cur).cur);return i<0?0:i};
const at=()=>list()[index()];
const targets=()=>{const m=mem(cur),l=list();return(m.sel.size?l.filter(p=>m.sel.has(p.id)):[at()]).filter(p=>p&&p.state!=="gone")};
const src=(path,trash)=>(trash?"/wtimg/":"/wimg/")+path.split("/").map(encodeURIComponent).join("/")+"?t="+TOKEN;
const inches=d=>(d.within_in?d.within_in+" in or closer":d.distance_in!=null?d.distance_in+" in":"");
const labelText=p=>p.label==="nothing"?"Nothing":p.label+", "+(inches(p)||"no distance");
const guessText=g=>!g?"":g.what==="nothing"?"nothing near":"a wall, "+inches(g);

// ---- reading
async function show(){
 view=window.viewSeq();parts=null;cards.clear();D=null;
 $("#list").replaceChildren(h("p",{class:"muted"},"Loading…"));
 await fetchData();if(!alive()||!D)return;
 for(const m of memory.values())m.done=null;
 const known=D.roams.find(r=>r.id===cur);
 if(!known||!known.waiting)cur=(D.roams.find(r=>r.waiting)||D.roams[0]||{}).id||null;
 draw();focusCard()}
async function fetchData(){
 const mine=++version;let got;
 try{got=await api("/api/wall")}catch(e){if(alive()&&!D)$("#list").replaceChildren(h("p",{class:"bad",role:"alert"},"The wall pictures could not be read. "+e.message),h("button",{class:"btn",onclick:()=>show()},"Try again"));else if(alive())toast("Could not read the wall pictures: "+e.message);return}
 if(mine===version&&!sending&&alive())D=got}
function send(run){
 sending++;version++;
 const job=chain.then(run);
 chain=job.catch(e=>{toast(failed(e))}).catch(e=>console.error(e)).then(async()=>{
  if(--sending)return;
  window.refreshHeader();await fetchData();if(alive()&&D&&!sending){draw();const a=document.activeElement;if(!a||a===document.body)focusCard()}}).catch(e=>console.error(e));     // whatever goes wrong, the next action is still sent
 return job}
const post=(path,body)=>api("/api/wall/"+path,body);

// ---- drawing
function focusCard(){const p=cur&&at(),c=p&&cards.get(p.id);if(c&&c.isConnected){c.focus({preventScroll:true});c.scrollIntoView({block:"nearest"})}}
function build(){
 const strip=h("div",{class:"strip",role:"group","aria-label":"Roams, newest first"}),head=h("div",{class:"small muted"}),main=h("div",{});
 parts={strip,head,main,id:null};
 $("#list").replaceChildren(h("div",{class:"lab"},h("div",{},head,strip),main))}
function draw(){
 if(!alive()||!D)return;
 if(!parts||!parts.strip.isConnected)build();
 if(!D.roams.some(r=>r.id===cur))cur=(D.roams.find(r=>r.waiting)||D.roams[0]||{}).id||null;
 drawStrip();
 if(!cur){parts.id=null;parts.main.replaceChildren(h("div",{class:"panel done",role:"status"},h("p",{class:"big"},"No wall pictures are waiting to be labeled."),
   h("div",{class:"b-row center"},h("button",{onclick:()=>go("recognition",{at:"walls"})},"Browse walls"),h("button",{onclick:()=>go("bridge")},"Back to the Bridge"))));return}
 const r=roam(),m=mem(cur);
 if(m.done)return drawDone(r,m);
 if(!r.pictures.length){parts.id=null;parts.main.replaceChildren(h("div",{class:"panel done"},h("p",{class:"big"},"Nothing is waiting in this roam.")));return}
 if(parts.id!==cur)buildRoam(r);
 update()}
function drawStrip(){
 const s=parts.strip,keep=s.scrollLeft,had=s.contains(document.activeElement)?document.activeElement.dataset.key:null;
 s.replaceChildren(...D.roams.map(r=>h("button",{"data-key":"r-"+r.id,class:r.started?"half":r.waiting?null:"fin","aria-current":r.id===cur?"true":null,onclick:()=>open(r.id),title:plural(r.waiting,"picture")+" to label"+(r.started?", half done":"")},
   h("span",{},r.start?day(r.start):"No date"),h("span",{},clock(r.start).replace(/:\d\d /," ")),h("b",{},r.waiting?(r.started?"◐ ":"")+r.waiting:"✓"))));
 s.scrollLeft=keep;
 if(had){const b=[...s.children].find(x=>x.dataset.key===had);if(b)b.focus({preventScroll:true})}
 parts.head.replaceChildren("Wall pictures, lower priority · "+plural(D.roams.length,"roam")+", newest first (a gap over 30 minutes starts a new one) · number is pictures to label · ◐ half done · ",kbd("["),kbd("]")," other roam")}
function open(id){cur=id;mem(id).done=null;draw();focusCard();const b=parts.strip.querySelector("[aria-current]");if(b)b.scrollIntoView({block:"nearest",inline:"nearest"})}

function recordLine(){
 const r=D.record;if(!r.n)return"You have not labeled any before.";
 const all=r.labels.length===1?", all “"+r.labels[0][0]+"”":": "+r.labels.map(([k,n])=>n+" “"+k+"”").join(", ");
 return"You labeled "+r.n+" before"+all+". G2 had said “near” on "+r.near+" of them."}

function buildRoam(r){
 parts.id=cur;cards.clear();
 const typed=h("input",{type:"text","aria-label":"Type what the picture shows",placeholder:"Or type it (T), then Return",autocomplete:"off",spellcheck:"false",maxlength:"30"});
 typed.addEventListener("keydown",e=>{
  if(e.key==="Enter"){e.preventDefault();if(e.metaKey||e.ctrlKey)return;e.stopPropagation();if(typed.value.trim()&&!e.repeat)give(typed.value)}
  else if(e.key==="Escape"){e.preventDefault();e.stopPropagation();typed.value="";focusCard()}});
 const dist=h("input",{type:"text",inputmode:"decimal","aria-label":"Inches from the camera to the base of the thing",placeholder:"Blank if not known",autocomplete:"off",maxlength:"5"});
 dist.addEventListener("keydown",e=>{
  if(e.key==="Enter"){e.preventDefault();if(e.metaKey||e.ctrlKey)return;e.stopPropagation();enterDistance()}
  else if(e.key==="Escape"){e.preventDefault();e.stopPropagation();dist.value="";parts.distHint.textContent="";focusCard()}});
 Object.assign(parts,{typed,dist,flag:"",distHint:h("div",{class:"small",role:"status"}),selLine:h("div",{class:"small","aria-live":"polite"}),
  accept:h("button",{class:"choice",onclick:accept}),nothing:h("button",{class:"choice",onclick:()=>give("nothing")},h("span",{},h("b",{},"Nothing there "),kbd("N")),h("span",{class:"small"},"by hand")),
  chips:h("div",{class:"quick",role:"group","aria-label":"What it shows"}),record:h("div",{class:"hint"}),tally:h("div",{class:"small"}),all:h("div",{class:"small muted"}),
  title:h("h3",{}),sub:h("span",{class:"muted small"}),objects:h("button",{onclick:()=>go("label")},"Object pictures"),
  confirm:h("button",{class:"primary",onclick:review},"Review and confirm ",kbd("⌘↩")),
  grid:h("div",{class:"pics wpics",role:"listbox","aria-multiselectable":"true","aria-label":"Wall pictures in this roam"})});
 const key=(...k)=>h("span",{},...k);
 parts.main.replaceChildren(h("div",{class:"labcols"},
  h("div",{class:"col"},
   h("div",{class:"b-row between"},h("div",{class:"areatitle t-recognition"},window.areaIcon?window.areaIcon("recognition"):null,h("div",{},parts.title,parts.sub)),h("div",{class:"b-row"},h("button",{onclick:selectAll},"Select all unlabeled ",kbd("A")),parts.objects)),
   parts.grid,
   h("div",{class:"keys"},key("Click or drag across pictures to select"),key(kbd("←"),kbd("↑"),kbd("↓"),kbd("→")," move"),key(kbd("Space")," select"),key(kbd("⇧"),"+click or arrows: a run"),key(kbd("G")," accept"),
    key(kbd("N")," nothing"),key(kbd("1"),"–",kbd("5")," what"),key(kbd("T")," type"),key(kbd("D")," inches"),key(kbd("P")," person"),key(kbd("⌫")," delete"),key(kbd("Z")," undo"),key(kbd("V")," or double-click: enlarge"),key(kbd("Esc")," clear"))),
  h("div",{class:"panel col side"},
   h("div",{class:"step"},h("h2",{},"1 · Inches, if known ",kbd("D")),h("div",{class:"small muted"},"Camera to the base of the thing."),parts.dist,parts.distHint),
   h("div",{class:"step"},h("h2",{},"2 · What does it show?"),parts.selLine,h("div",{class:"choices"},parts.accept,parts.nothing),parts.record,parts.chips,parts.typed),
   h("div",{class:"b-row acts"},h("button",{onclick:person},"Person ",kbd("P")),h("button",{onclick:remove},"Delete ",kbd("⌫")),h("button",{onclick:undo},"Undo ",kbd("Z"))),
   h("div",{class:"step col"},h("h2",{},"3 · Confirm"),parts.tally,parts.confirm,parts.all))))}

function makeCard(p){
 const img=h("img",{loading:"lazy",decoding:"async",alt:"",draggable:"false",src:src(p.path,p.state==="gone")});
 const card=h("div",{class:"pic",role:"option",tabindex:"-1"},img,h("div",{class:"cap wcap"}));
 card.gone=p.state==="gone";card.img=img;
 card.addEventListener("click",e=>click(p.id,e));
 card.addEventListener("dblclick",e=>{if(!e.target.closest("button"))enlarge(p.id)});
 card.addEventListener("focus",()=>{const m=mem(cur);if(m.cur!==p.id){m.cur=p.id;update()}});
 card.addEventListener("mousedown",e=>{if(e.button===0&&!e.shiftKey&&!e.target.closest("button")){drag={from:p.id,moved:false};e.preventDefault()}});
 card.addEventListener("mouseenter",e=>{if(!drag||!(e.buttons&1)||(p.id===drag.from&&!drag.moved))return;drag.moved=true;const m=mem(cur);
  for(const id of[drag.from,p.id])if(list().some(q=>q.id===id&&q.state!=="gone"))m.sel.add(id);m.cur=p.id;update()});
 return card}
function paintCard(c,p,m,i){
 const gone=p.state==="gone",g=guessText(p.guess);
 if(c.gone!==gone){c.gone=gone;if(!c.img.complete||!c.img.naturalWidth)c.img.src=src(p.path,gone)}  // a loaded picture stays: the file is still moving
 c.className="pic"+(p.state==="labeled"||p.state==="person"?" named":"")+(gone?" gone":"");
 c.setAttribute("aria-selected",String(m.sel.has(p.id)));c.setAttribute("tabindex",p.id===m.cur?"0":"-1");
 const cap=c.querySelector(".cap");cap.replaceChildren(h("b",{},gone?"Deleted":p.state==="person"?"⊘ Person, not used":p.state==="labeled"?"✓ "+labelText(p):"Not labeled"));
 if(gone)cap.append(h("button",{class:"link",tabindex:"-1",onclick:e=>{e.stopPropagation();restore(p)}},"Restore"));
 else{cap.append(h("span",{class:"muted"},clock(p.time)));
  if(p.state==="labeled")cap.append(h("span",{class:"tag"+(p.how==="accepted"?" ex":"")},p.how==="accepted"?"Accepted guess":"By hand"));
  else if(p.state==="unlabeled")cap.append(h("span",{class:"muted"},g?"G2: "+g:"G2: no reading"))}
 c.setAttribute("aria-label","Picture "+(i+1)+", "+clock(p.time)+", "+(gone?"deleted":p.state==="person"?"person, not used":p.state==="labeled"?labelText(p)+", "+(p.how==="accepted"?"accepted guess":"by hand"):"not labeled, "+(g?"G2 says "+g:"no reading from G2")))}
function words(){const seen=new Set(D.words);for(const r of D.roams)for(const p of r.pictures)if(p.label&&p.label!=="nothing"&&!KINDS.includes(p.label))seen.add(p.label);return[...seen].slice(0,5)}
function counts(l){const lab=l.filter(p=>p.state==="labeled"),acc=lab.filter(p=>p.how==="accepted").length;
 return{labeled:lab.length,accepted:acc,hand:lab.length-acc,people:l.filter(p=>p.state==="person").length,deleted:l.filter(p=>p.state==="gone").length,open:l.filter(p=>p.state==="unlabeled").length}}
function update(){
 const r=roam(),m=mem(cur),l=r.pictures;if(!l.length||parts.id!==cur)return draw();
 if(!l.some(p=>p.id===m.cur))m.cur=(l.find(p=>p.state==="unlabeled")||l[0]).id;
 if(!m.anchor||!l.some(p=>p.id===m.anchor))m.anchor=m.cur;
 for(const id of[...m.sel])if(!l.some(p=>p.id===id&&p.state!=="gone"))m.sel.delete(id);
 if(D.object_queue!=null)parts.objects.textContent="Object pictures: "+D.object_queue;
 parts.title.textContent=r.start?day(r.start)+", "+clock(r.start)+(r.start===r.end?"":" to "+clock(r.end)):"A picture without a date";
 parts.sub.textContent=plural(l.filter(p=>p.state!=="gone").length,"picture");
 for(const [id,c] of cards)if(!l.some(p=>p.id===id)){c.remove();cards.delete(id)}
 l.forEach((p,i)=>{let c=cards.get(p.id);if(!c){c=makeCard(p);cards.set(p.id,c)}
  if(parts.grid.children[i]!==c)parts.grid.insertBefore(c,parts.grid.children[i]||null);
  paintCard(c,p,m,i)});
 const flag=cur+":"+m.cur+":"+[...m.sel].join();
 if(flag!==parts.flag){parts.flag=flag;parts.dist.value="";parts.distHint.textContent="";parts.typed.value=""}
 const t=targets(),many=m.sel.size>1,p=t[0],g=!many&&p?guessText(p.guess):"";
 parts.selLine.textContent=t.length?(m.sel.size?plural(t.length,"picture")+" selected":"The picture with the cursor"):"Deleted picture: nothing to label";
 parts.accept.disabled=!g;
 parts.accept.replaceChildren(h("span",{},h("b",{},"Accept guess "),kbd("G")),h("span",{class:"small"},many?"one picture at a time":g?g:p?"no reading":""));
 parts.nothing.disabled=!t.length;
 const had=parts.chips.contains(document.activeElement)?document.activeElement.dataset.key:null;
 parts.chips.replaceChildren(...KINDS.map((w,i)=>h("button",{"data-key":"k-"+w,disabled:!t.length,onclick:()=>give(w)},kbd(String(i+1))," ",w)),...words().map(w=>h("button",{"data-key":"k-"+w,disabled:!t.length,onclick:()=>give(w)},w)));
 if(had){const b=[...parts.chips.children].find(x=>x.dataset.key===had);if(b)b.focus()}
 parts.record.textContent=recordLine();
 const n=counts(l);
 parts.tally.textContent=n.hand+" by hand · "+plural(n.accepted,"accepted guess","accepted guesses")+" · "+plural(n.people,"person","people")+" · "+n.deleted+" deleted · "+n.open+" not labeled";
 parts.confirm.disabled=!(n.labeled+n.people+n.deleted);
 parts.all.textContent="All roams: "+D.counts.to_label+" to label. Confirmed here: "+D.counts.hand+" by hand, "+D.counts.accepted+" accepted."}

// ---- actions: shown at once, then sent
const none=()=>toast("Choose a picture that is not deleted first.");
function recount(){const r=roam();r.waiting=r.pictures.filter(p=>p.state!=="gone").length;r.started=r.waiting>0&&r.pictures.some(p=>p.state!=="unlabeled")}
function advance(done){
 const m=mem(cur),l=list();m.sel.clear();
 const from=Math.max(...done.map(p=>l.indexOf(p)));let next=null,other=null;
 for(let k=1;k<=l.length&&!next;k++){const p=l[(from+k)%l.length];if(p.state==="unlabeled")next=p;else if(!other&&p.state!=="gone")other=p}
 if(next)m.cur=next.id;else if(other&&(at()||{}).state==="gone")m.cur=other.id;
 m.anchor=m.cur;parts.dist.value="";parts.typed.value="";parts.distHint.textContent=""}
function after(t,moveOn){recount();if(moveOn)advance(t);drawStrip();update();focusCard()}
/* One action, one undo: it remembers only the pictures it touched. */
function act(what,ids,path,body,say){
 const rid=cur,m=mem(rid),entry={what,ids,roam:rid};
 entry.req=send(()=>post(path,body));m.undo.push(entry);
 entry.req.then(got=>{if(say)toast(say(got),()=>reverse(entry))},()=>{const i=m.undo.indexOf(entry);if(i>=0)m.undo.splice(i,1)});
 return entry}
function distance(){const v=parts.dist.value.trim().replace(/\s*(in|inches|")$/i,"");if(!v)return null;const n=Number(v);return/^\d*\.?\d+$/.test(v)&&n>0&&n<600?n:NaN}
const badDistance=()=>{parts.distHint.textContent="⚠ Type inches as a number (example: 12), or leave it blank.";parts.dist.focus()};
const ids=t=>t.map(p=>p.id);
// the captions that just took a name flash, since the cursor has already moved on; a deleted picture fades to its faint state
const flash=t=>{if(window.motion)for(const p of t){const c=cards.get(p.id);if(c)window.motion.play(c.querySelector(".cap"),[{backgroundColor:"rgba(98,212,255,.55)",offset:0}],250)}};
const fadeOut=t=>{if(window.motion)for(const p of t){const c=cards.get(p.id);if(c)window.motion.play(c.querySelector("img"),[{opacity:1},{opacity:.18}],180)}};
// the tick draws itself on the first drawing of a finished panel; a redraw while it draws carries on from there
function tick(d){const sign=h("span",{class:"tick"},"✓");const since=d.ticked===undefined?0:Date.now()-d.ticked;if(d.ticked===undefined)d.ticked=Date.now();
 if(window.motion&&since<350)window.motion.play(sign,[{clipPath:"inset(0 100% 0 0)"},{clipPath:"inset(0 0 0 0)"}],{duration:350,delay:-since});return sign}
function give(text){
 const t=targets();if(!t.length)return none();
 let what=String(text).trim().toLowerCase().replace(/\s+/g," ");if(!what)return;
 what=["nothing",...KINDS,...words()].find(w=>norm(w)===norm(what))||what;
 const n=what==="nothing"?null:distance();if(Number.isNaN(n))return badDistance();
 for(const p of t){const kept=p.state==="labeled"&&p.how==="hand"?p.distance_in:null;Object.assign(p,{state:"labeled",label:what,how:"hand",within_in:null,distance_in:what==="nothing"?null:n!==null?n:kept})}
 act("label",ids(t),"label",{ids:ids(t),what,distance_in:n},()=>"Saved "+plural(t.length,"picture")+": "+(t.length===1?labelText(t[0]):what+(n!==null?", "+n+" in":""))+". Not confirmed yet.");
 after(t,true);flash(t)}
function accept(){
 const m=mem(cur),t=targets();
 if(m.sel.size>1)return toast("Accept works on one picture at a time. To label several, choose what they show.");
 const p=t[0];if(!p)return none();
 if(!p.guess)return toast("G2 has no reading for this picture. Label it by hand.");
 if(parts.dist.value.trim())return toast("You typed a distance. Choose what it shows, or clear the box to accept.");
 const g=p.guess;Object.assign(p,{state:"labeled",label:g.what,how:"accepted",distance_in:g.distance_in,within_in:g.within_in});
 act("accept",[p.id],"accept",{ids:[p.id]},()=>"Accepted G2’s guess: "+guessText(g)+". Saved as accepted, not confirmed yet.");
 after(t,true);flash([p])}
/* Return in the distance box: change the distance of pictures already labeled, otherwise go back and pick what it shows. */
function enterDistance(){
 const n=distance();if(Number.isNaN(n))return badDistance();
 const t=targets();
 if(n!==null&&t.length&&t.every(p=>p.state==="labeled"&&p.label!=="nothing")){
  for(const p of t)Object.assign(p,{distance_in:n,within_in:null,how:"hand"});
  act("label",ids(t),"label",{ids:ids(t),distance_in:n},()=>"Distance set to "+n+" in.");return after(t,true)}
 if(n!==null)parts.distHint.textContent=n+" in is ready. Now choose what it shows.";
 focusCard()}
function person(){
 const t=targets();if(!t.length)return none();
 const off=t.every(p=>p.state==="person");
 for(const p of t)p.state=off?"unlabeled":"person";
 act("person",ids(t),"person",{ids:ids(t)},got=>got.marked?"Marked "+plural(got.count,"picture")+" as a person. Nothing that reads the wall labels uses it.":"Person flag removed.");
 after(t,true)}
function remove(){
 const t=targets();if(!t.length)return;
 if(!mem(cur).sel.size&&Date.now()-lastDel<600)return;                       // a key pressed twice in a hurry takes one picture
 lastDel=Date.now();
 for(const p of t){p.was=p.state;p.state="gone"}
 act("delete",ids(t),"delete",{ids:ids(t)},got=>plural(got.count,"picture")+" moved to Trash. Restore brings it back as it was."+notDeleted(got));
 after(t,true);fadeOut(t)}
function restore(p){
 p.state=p.was||(p.label?"labeled":"unlabeled");mem(cur).cur=p.id;
 act("restore",[p.id],"restore",{ids:[p.id]},()=>"Restored.");
 after([p],false)}
function reverse(entry){
 const m=mem(entry.roam),i=m.undo.indexOf(entry);
 if(i<0)return Promise.resolve("That is already confirmed or undone.");
 m.undo.splice(i,1);
 const run=send(async()=>post("undo",{action:(await entry.req).action}));
 return gate.until(run.then(got=>{if(got.files.length){m.cur=entry.ids[0];m.anchor=m.cur}m.sel.clear();
   return chain.then(()=>{if(alive()&&entry.roam===cur){draw();focusCard()}return got.lost?plural(got.lost,"picture")+" could not be brought back.":"Undone."})},e=>"Not undone: "+e.message))}
function undo(){const m=mem(cur),e=m.undo[m.undo.length-1];if(!e||m.done)return toast("Nothing to undo in this roam.");reverse(e).then(msg=>toast(msg))}
function selectAll(){mem(cur).sel=new Set(list().filter(p=>p.state==="unlabeled").map(p=>p.id));update();focusCard()}
function toggle(p){if(!p||p.state==="gone")return;const s=mem(cur).sel;if(s.has(p.id))s.delete(p.id);else s.add(p.id)}
function range(a,b){const m=mem(cur),l=list(),x=l.findIndex(p=>p.id===a),y=l.findIndex(p=>p.id===b);m.sel.clear();
 for(let i=Math.min(x,y);i<=Math.max(x,y);i++)if(l[i]&&l[i].state!=="gone")m.sel.add(l[i].id)}
function click(id,e){
 if(dragEnded||e.detail>1)return;const m=mem(cur),p=list().find(q=>q.id===id);if(!p)return;
 before={id,sel:new Set(m.sel),anchor:m.anchor,at:Date.now()};
 if(e.shiftKey){range(m.anchor,id);m.cur=id}else{m.cur=id;m.anchor=id;toggle(p)}
 update();focusCard()}

function enlarge(id){
 if(!alive()||document.querySelector("dialog[open]"))return;
 const rid=cur,m=mem(rid);
 if(before&&before.id===id&&Date.now()-before.at<800){m.sel=before.sel;m.anchor=before.anchor}      // a double-click picks nothing
 before=null;m.cur=id;update();
 window.labelParts.viewer({title:"Wall picture",start:id,ids:()=>list().map(p=>p.id),
  back:last=>{if(!alive()||cur!==rid||parts.id!==cur)return;m.cur=last;m.anchor=last;update();focusCard()},
  show:pid=>{const p=list().find(q=>q.id===pid),gone=p.state==="gone";
   const what=gone?"Deleted":p.state==="person"?"A person: not used":p.state==="labeled"?labelText(p)+" · "+(p.how==="accepted"?"accepted guess":"by hand"):"Not labeled";
   return[h("img",{class:"big-img",src:src(p.path,gone),alt:what+", "+clock(p.time)}),
    h("table",{class:"facts"},[["Label",what],["G2 read",guessText(p.guess)||"no reading"],["Taken",p.time?day(p.time)+", "+clock(p.time):"No date"]].map(([k,v])=>h("tr",{},h("th",{},k),h("td",{},v))))]}})}

// ---- confirm
async function review(){
 const m=mem(cur),rid=cur;if(!roam()||m.done||document.querySelector("dialog[open]"))return;
 if(!list().some(p=>p.state!=="unlabeled"))return toast("Nothing to confirm yet.");
 await chain;let r;
 try{r=await api("/api/wall/review?roam="+encodeURIComponent(rid))}catch(e){return toast(failed(e))}
 if(!alive()||cur!==rid||document.querySelector("dialog[open]"))return;
 const n=r.rows.reduce((a,x)=>a+x.accepted+x.hand,0),acc=r.rows.reduce((a,x)=>a+x.accepted,0);
 const body=h("div",{class:"col"},
  h("p",{class:"big"},plural(n,"wall label")+" will be confirmed"),
  r.rows.length?h("table",{},h("tr",{},h("th",{},"It shows"),h("th",{},"Accepted guesses"),h("th",{},"By hand"),h("th",{},"Pictures")),
    r.rows.map(x=>h("tr",{},h("td",{},x.label+(x.within_in?", "+x.within_in+" in or closer":"")),h("td",{},x.accepted),h("td",{},x.hand),h("td",{},x.accepted+x.hand))),
    h("tr",{},h("th",{},"Total"),h("th",{},acc),h("th",{},n-acc),h("th",{},n))):null,
  h("p",{},"Person pictures, used for nothing: "+r.person+". In Trash: "+r.deleted+". Still not labeled: "+r.waiting+"."),
  h("p",{class:"muted small"},"Accepted guesses are saved as such: they are not an independent check of G2. Wall labels are kept for checking G2’s wall detector; they are not object training data."));
 const was=document.activeElement,d=h("dialog",{"aria-label":"Confirm these wall labels?"});let chose=false;
 d.append(h("h3",{},"Confirm these wall labels?"),body,h("div",{class:"dlgfoot"},h("button",{onclick:()=>d.close()},"Go back"),h("button",{class:"primary",autofocus:true,onclick:()=>{chose=true;d.close();confirmNow(rid,r)}},"Confirm")));
 d.addEventListener("close",()=>{d.remove();if(!chose){if(was&&was.isConnected&&was!==document.body)was.focus();else focusCard()}});
 document.body.appendChild(d);d.showModal();queueMicrotask(()=>window.placeToast&&window.placeToast())}
function confirmNow(rid,r){
 const m=mem(rid);if(m.confirming)return;m.confirming=true;
 const job=send(()=>post("confirm",{roam:rid,ids:r.ids}));
 job.then(got=>{m.confirming=false;m.undo=[];m.sel.clear();m.cur=null;m.done=got;toastBox.style.display="none";
   chain.then(()=>{if(alive()&&cur===rid){draw();const b=parts.main.querySelector(".done button");if(b)b.focus()}})},()=>{m.confirming=false})}
function nextRoam(){const i=D.roams.findIndex(r=>r.id===cur);for(let k=1;k<D.roams.length;k++){const r=D.roams[(i+k)%D.roams.length];if(r.waiting)return r}return null}
function drawDone(r,m){
 const d=m.done,next=nextRoam(),left=r.waiting;
 parts.id=null;cards.clear();
 parts.main.replaceChildren(h("div",{class:"panel done",role:"status"},
  window.g2Face?window.g2Face("large","ok"):null,
  h("p",{class:"big"},tick(d)," "+plural(d.labeled,"wall label")+" confirmed"),
  h("p",{},plural(d.accepted,"accepted guess","accepted guesses")+", "+d.hand+" by hand, "+plural(d.person,"person picture")+" set apart, "+d.deleted+" in Trash, "+left+" still to label here."),
  h("p",{class:"muted"},plural(d.counts.to_label,"wall picture")+" left to label in all."),
  h("div",{class:"b-row center"},
   next?h("button",{class:"primary",onclick:()=>open(next.id)},"Next roam: "+(next.start?day(next.start)+", ":"")+plural(next.waiting,"picture")+" ",kbd("↩")):h("b",{},"All wall pictures are labeled."),
   left?h("button",{onclick:()=>{m.done=null;draw();focusCard()}},"Finish the "+left+" left here"):null,
   h("button",{onclick:()=>go("bridge")},"Done for now"))))}

// ---- keys (tools/g2_views_ui.js hands them over while this view is open and no dialog is)
function key(e){
 if(!alive()||!D||!cur||!parts)return false;
 const m=mem(cur),active=document.activeElement,typing=/^(INPUT|TEXTAREA|SELECT)$/.test((active||{}).tagName||""),k=e.key,low=k.toLowerCase();
 if(e.altKey)return false;
 if((e.metaKey||e.ctrlKey)&&k==="Enter"&&!m.done&&parts.id===cur){if(!e.repeat)review();return true}
 if(typing)return false;
 if(gate.held(()=>key(e)))return true;
 if((k==="["||k==="]")&&!e.metaKey&&!e.ctrlKey){const i=D.roams.findIndex(r=>r.id===cur),r=D.roams[i+(k==="]"?1:-1)];if(r)open(r.id);return true}
 if(m.done||parts.id!==cur)return false;
 if((e.metaKey||e.ctrlKey)&&low==="z"){undo();return true}
 if(e.metaKey||e.ctrlKey)return false;
 const onCard=active===document.body||parts.grid.contains(active)&&active.classList.contains("pic");
 const l=list(),cols=getComputedStyle(parts.grid).gridTemplateColumns.split(" ").length,step={ArrowLeft:-1,ArrowRight:1,ArrowUp:-cols,ArrowDown:cols}[k];
 if(step&&onCard){const to=l[Math.max(0,Math.min(l.length-1,index()+step))].id;
  if(e.shiftKey){m.cur=to;range(m.anchor,to)}else{m.cur=to;m.anchor=to}update();focusCard();return true}
 if(k===" "&&onCard){toggle(at());m.anchor=m.cur;update();focusCard();return true}
 if(k==="Enter"&&onCard){if(!e.repeat&&at().state==="gone")restore(at());return true}
 if(low==="a"){selectAll();return true}
 if(low==="v"){if(!e.repeat)enlarge(at().id);return true}
 if(low==="t"){parts.typed.focus();return true}
 if(low==="d"){parts.dist.focus();return true}
 if(low==="z"){if(!e.repeat)undo();return true}
 if(low==="p"){if(!e.repeat)person();return true}
 if(low==="g"){if(!e.repeat)accept();return true}
 if(low==="n"){if(!e.repeat)give("nothing");return true}
 if(/^[1-5]$/.test(k)){if(!e.repeat)give(KINDS[+k-1]);return true}
 if(k==="Backspace"||k==="Delete"){if(!e.repeat)remove();return true}
 if(k==="Escape"&&m.sel.size){m.sel.clear();update();focusCard();return true}
 return false}
window.addEventListener("mouseup",()=>{if(drag&&drag.moved){dragEnded=true;setTimeout(()=>{dragEnded=false},0)}drag=null});
window.wallView={show,key};
window.wallParts={KINDS,labelText,guessText,inches,src};
})();
