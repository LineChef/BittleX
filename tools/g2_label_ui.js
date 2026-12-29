/* Labeling new pictures, outing by outing (inserted into tools/g2_review.py's page at start-up). The server holds the queue and does every change (tools/g2_labeling.py); this file draws the open
   outing and sends one action at a time, in the order pressed. Pictures are known by an id that naming does not change. An answer for a screen that was left is not drawn. All text goes in as text. */
(function(){
let D=null,cur=null,view=-1,lastDel=0,sending=0,version=0,chain=Promise.resolve(),drag=null,dragEnded=false,gate=keyGate(),typed="",hi=0,choices=[],outingIds=[];
const memory=new Map();                       // outing id -> {cur, anchor, sel, undo, done, quick}: kept while the page is open
const cards=new Map();                        // picture id -> its card, so that a picture is loaded once
let parts=null;                               // the elements of the screen, made once per visit
let before=null;                              // what was picked before the last click, which a double-click puts back
const h=(...a)=>window.dom.h(...a),kbd=t=>window.dom.kbd(t),plural=(...a)=>window.dom.plural(...a),day=d=>window.dom.day(d);
const clock=t=>{const d=String(t||""),H=+d.slice(11,13);return d.length<16?"":(H%12||12)+":"+d.slice(14,16)+(H<12?" AM":" PM")};
const norm=x=>String(x).toLowerCase().replace(/[\s\-_]+/g,"");
function apart(a,b){const d=Array.from({length:a.length+1},(_,i)=>[i]);for(let j=1;j<=b.length;j++)d[0][j]=j;
 for(let i=1;i<=a.length;i++)for(let j=1;j<=b.length;j++)d[i][j]=Math.min(d[i-1][j]+1,d[i][j-1]+1,d[i-1][j-1]+(a[i-1]!==b[j-1]));return d[a.length][b.length]}
const alive=()=>tab==="label"&&window.viewSeq()===view;
const src=p=>(p.state==="gone"?"/timg/":"/img/")+p.path.split("/").map(encodeURIComponent).join("/")+"?t="+TOKEN;
const WAITING=["unnamed","named","person"];
const outing=()=>D&&D.outings.find(o=>o.id===cur);
const mem=id=>{if(!memory.has(id))memory.set(id,{cur:null,anchor:null,sel:new Set(),undo:[],done:null,quick:null});return memory.get(id)};
const list=()=>(outing()||{pictures:[]}).pictures;
const index=()=>{const m=mem(cur),l=list(),i=l.findIndex(p=>p.id===m.cur);return i<0?0:i};
const at=()=>list()[index()];
const targets=()=>{const m=mem(cur),l=list();return(m.sel.size?l.filter(p=>m.sel.has(p.id)):[at()]).filter(p=>p&&p.state!=="gone")};

// ---- reading
async function show(){
 view=window.viewSeq();parts=null;cards.clear();D=null;typed="";hi=0;
 $("#list").replaceChildren(h("p",{class:"muted"},"Loading…"));
 await fetchData();if(!alive()||!D)return;
 for(const m of memory.values())m.done=null;                                   // coming back shows each outing as it stands
 const known=D.outings.find(o=>o.id===cur);
 if(!known||!known.waiting)cur=(D.outings.find(o=>o.waiting)||D.outings[0]||{}).id||null;
 draw();focusCard()}
async function fetchData(){
 const mine=++version;let got;
 try{got=await api("/api/label")}catch(e){if(alive()&&!D){loadFailed(e.message)}else if(alive())toast("Could not read the pictures: "+e.message);return}
 if(mine===version&&!sending&&alive())D=got}                                   // an answer that is older than an action is left alone
function loadFailed(why){$("#list").replaceChildren(h("p",{class:"bad",role:"alert"},"The pictures could not be read. "+why),h("button",{class:"btn",onclick:()=>show()},"Try again"))}

/* One action at a time, in the order pressed. When the last one is answered the data is read again, so what is shown is what the server holds. */
function send(run){
 sending++;version++;
 const job=chain.then(run);
 chain=job.catch(e=>{toast(failed(e))}).catch(e=>console.error(e)).then(async()=>{
  if(--sending)return;
  window.refreshHeader();await fetchData();if(alive()&&D&&!sending){draw();keepFocus()}}).catch(e=>console.error(e));     // whatever goes wrong, the next action is still sent
 return job}
function keepFocus(){const a=document.activeElement;if(!a||a===document.body)focusCard()}
const post=(path,body)=>api("/api/label/"+path,body);

// ---- drawing
function focusCard(){const p=cur&&at(),c=p&&cards.get(p.id);if(c&&c.isConnected)c.focus({preventScroll:false})}
function build(){
 const strip=h("div",{class:"strip",role:"group","aria-label":"Outings, newest first"}),stripHead=h("div",{class:"b-row between small muted"}),main=h("div",{});
 const filter=h("p",{class:"warnline",role:"alert"});
 parts={strip,stripHead,main,filter,id:null};
 $("#list").replaceChildren(h("div",{class:"lab"},h("div",{},stripHead,strip),filter,main))}
function draw(){
 if(!alive()||!D)return;
 if(!parts||!parts.strip.isConnected)build();
 if(!D.outings.some(o=>o.id===cur))cur=(D.outings.find(o=>o.waiting)||D.outings[0]||{}).id||null;
 drawStrip();
 parts.filter.textContent=D.filter||"";parts.filter.hidden=!D.filter;
 if(!cur){parts.id=null;parts.main.replaceChildren(h("div",{class:"panel done",role:"status"},h("p",{class:"big"},"No pictures are waiting to be labeled."),
   h("div",{class:"b-row center"},wallButton(),h("button",{onclick:()=>go("bridge")},"Back to the Bridge"))));return}
 const o=outing(),m=mem(cur);
 if(m.done)return drawDone(o,m);
 if(!o.pictures.length){parts.id=null;parts.main.replaceChildren(h("div",{class:"panel done"},h("p",{class:"big"},"Nothing is waiting in this outing."),
   o.aside.length?h("button",{onclick:asideDialog},"Set aside: "+o.aside.length):null));return}
 if(parts.id!==cur)buildOuting(o);
 update()}
function drawStrip(){
 const s=parts.strip,keep=s.scrollLeft,had=s.contains(document.activeElement)?document.activeElement.dataset.key:null;
 const same=outingIds.join()===D.outings.map(o=>o.id).join();outingIds=D.outings.map(o=>o.id);
 s.replaceChildren(...D.outings.map(o=>h("button",{"data-key":"o-"+o.id,class:o.started?"half":o.waiting?null:"fin","aria-current":o.id===cur?"true":null,onclick:()=>open(o.id),
   title:plural(o.waiting,"picture")+" waiting"+(o.aside.length?", "+o.aside.length+" set aside":"")+(o.started?", half done":"")},
   h("span",{},o.start?day(o.start):"No date"),h("span",{},clock(o.start).replace(/:\d\d /," ")),h("b",{},o.waiting?(o.started?"◐ ":"")+o.waiting:"✓"))));
 s.scrollLeft=keep;
 if(had){const b=[...s.children].find(x=>x.dataset.key===had);if(b)b.focus({preventScroll:true})}
 const n=D.outings.findIndex(o=>o.id===cur)+1;
 parts.stripHead.replaceChildren(h("span",{},(n?"Outing "+n+" of "+D.outings.length+" · ":"")+"newest first · number is pictures waiting · ◐ half done · ",kbd("["),kbd("]")," other outing"),
   s.scrollWidth>s.clientWidth+2?h("button",{class:"link",onclick:()=>s.scrollBy({left:s.clientWidth*0.8})},"More outings →"):"");
 if(!same){const b=[...s.children].find(x=>x.getAttribute("aria-current"));if(b)b.scrollIntoView({block:"nearest",inline:"nearest"})}}
function open(id){cur=id;mem(id).done=null;typed="";hi=0;draw();focusCard();const b=parts.strip.querySelector("[aria-current]");if(b)b.scrollIntoView({block:"nearest",inline:"nearest"})}
const wallButton=()=>h("button",{onclick:()=>go("wlabel")},D&&D.wall_queue!=null?"Wall queue: "+D.wall_queue:"Wall pictures");

function buildOuting(o){
 parts.id=cur;cards.clear();
 const input=h("input",{type:"text","aria-label":"Name for the selected pictures",placeholder:"Or type a name, then Return",autocomplete:"off",spellcheck:"false",maxlength:"80"});
 input.value=typed;
 input.addEventListener("input",()=>{typed=input.value;hi=0;drawNames()});input.addEventListener("keydown",nameKeys);
 Object.assign(parts,{input,title:h("h3",{}),sub:h("span",{class:"muted small"}),aside:h("button",{onclick:asideDialog}),
  grid:h("div",{class:"pics",role:"listbox","aria-multiselectable":"true","aria-label":"Pictures in this outing"}),rooms:h("div",{class:"chips",role:"group","aria-label":"Room for this outing"}),
  selLine:h("div",{class:"small","aria-live":"polite"}),names:h("div",{role:"group","aria-label":"Suggested names"}),hint:h("div",{}),tally:h("div",{class:"small"}),
  confirm:h("button",{class:"primary",onclick:review},"Review and confirm ",kbd("⌘↩")),preview:h("div",{class:"small muted"})});
 parts.roomStep=h("div",{class:"step"},h("h2",{},"1 · Room, once ",kbd("R")),parts.rooms);
 const key=(...k)=>h("span",{},...k);
 parts.main.replaceChildren(h("div",{class:"labcols"},
  h("div",{class:"col"},
   h("div",{class:"b-row between"},h("div",{class:"areatitle t-recognition"},window.areaIcon?window.areaIcon("recognition"):null,h("div",{},parts.title,parts.sub)),h("div",{class:"b-row"},h("button",{onclick:selectAll},"Select all unnamed ",kbd("A")),parts.aside,wallButton())),
   parts.grid,
   h("div",{class:"keys"},key("Click or drag across pictures to select"),key(kbd("←"),kbd("↑"),kbd("↓"),kbd("→")," move"),key(kbd("Space")," select"),key(kbd("⇧"),"+click or arrows: a run"),
    key(kbd("1"),"–",kbd("9")," quick name"),key(kbd("G")," take G2's guess"),key(kbd("P")," person"),key(kbd("⌫")," delete"),key(kbd("Z")," undo"),key(kbd("↩")," type a name, or restore"),
    key(kbd("S")," set aside"),key(kbd("V")," or double-click: enlarge"),key(kbd("Esc")," clear"))),
  h("div",{class:"panel col side"},parts.roomStep,
   h("div",{class:"step"},h("h2",{},"2 · Name ",kbd("N")),parts.selLine,parts.names,input,parts.hint,
    h("div",{class:"b-row acts"},h("button",{onclick:person},"Person ",kbd("P")),h("button",{onclick:remove},"Delete ",kbd("⌫")),h("button",{onclick:undo},"Undo ",kbd("Z")))),
   h("div",{class:"step col"},h("h2",{},"3 · Confirm"),parts.tally,parts.confirm),
   h("div",{class:"step"},parts.preview))))}

function makeCard(p){
 const img=h("img",{loading:"lazy",decoding:"async",alt:"",draggable:"false",src:src(p)});
 const card=h("div",{class:"pic",role:"option",tabindex:"-1"},img,p.cut_off?h("div",{class:"cut"},"cut off"):null,h("div",{class:"cap"}));
 card.img=img;card.shown=p.path;
 card.addEventListener("click",e=>click(p.id,e));
 card.addEventListener("dblclick",e=>{if(!e.target.closest("button"))enlarge(p.id)});
 card.addEventListener("focus",()=>{const m=mem(cur);if(m.cur!==p.id){m.cur=p.id;update()}});
 card.addEventListener("mousedown",e=>{if(e.button===0&&!e.shiftKey&&!e.target.closest("button")){drag={from:p.id,moved:false};e.preventDefault()}});
 card.addEventListener("mouseenter",e=>{if(!drag||!(e.buttons&1)||(p.id===drag.from&&!drag.moved))return;drag.moved=true;const m=mem(cur);
  for(const id of[drag.from,p.id])if(list().some(q=>q.id===id&&q.state!=="gone"))m.sel.add(id);m.cur=p.id;update()});
 return card}
function update(){
 const o=outing(),m=mem(cur),l=o.pictures;if(!l.length||parts.id!==cur)return draw();
 if(!l.some(p=>p.id===m.cur)){m.cur=(l.find(p=>p.state==="unnamed")||l[0]).id}
 if(!m.anchor||!l.some(p=>p.id===m.anchor))m.anchor=m.cur;
 for(const id of[...m.sel])if(!l.some(p=>p.id===id&&p.state!=="gone"))m.sel.delete(id);
 const waiting=l.filter(p=>p.state!=="gone").length;
 parts.title.textContent=o.start?day(o.start)+", "+clock(o.start)+" to "+clock(o.end):"A picture without a date";
 parts.sub.textContent=plural(waiting,"picture")+" waiting"+(o.aside.length?" · "+o.aside.length+" set aside":"");
 parts.aside.hidden=!o.aside.length;parts.aside.replaceChildren("Set aside: "+o.aside.length+" ",kbd("S"));
 // the grid: cards are kept, so a picture is not loaded again and nothing moves
 for(const [id,c] of cards)if(!l.some(p=>p.id===id)){c.remove();cards.delete(id)}
 l.forEach((p,i)=>{let c=cards.get(p.id);if(!c){c=makeCard(p);cards.set(p.id,c)}
  if(parts.grid.children[i]!==c)parts.grid.insertBefore(c,parts.grid.children[i]||null);
  if(c.shown!==p.path){c.shown=p.path;if(!c.img.complete||!c.img.naturalWidth)c.img.src=src(p)}
  paintCard(c,p,m)});
 // room
 const rooms=o.room&&!D.rooms.includes(o.room)?[...D.rooms,o.room]:D.rooms,had=parts.rooms.contains(document.activeElement)?document.activeElement.textContent:null;
 parts.rooms.replaceChildren(...rooms.map(r=>h("button",{"aria-pressed":String(o.room===r),onclick:()=>setRoom(r)},r)),h("button",{onclick:()=>newRoom(setRoom)},"+ new"));
 if(had){const b=[...parts.rooms.children].find(x=>x.textContent===had);if(b)b.focus()}
 parts.roomStep.classList.toggle("unset",!o.room);
 // naming
 const t=targets(),p=at();
 parts.selLine.textContent=t.length?(m.sel.size?plural(t.length,"picture")+" selected":"Naming the picture with the cursor"):"Deleted picture: nothing to name";
 drawNames();
 const count=s=>l.filter(q=>q.state===s).length,named=count("named"),ppl=count("person"),del=count("gone");
 parts.tally.textContent=named+" named, not confirmed · "+plural(ppl,"person","people")+" · "+del+" deleted · "+count("unnamed")+" not named · room: "+(o.room||"not set");
 parts.confirm.disabled=!(named+ppl+del);
 parts.preview.textContent="Cursor: "+clock(p.time)+". "+(p.state==="gone"?"Deleted.":p.tags.length?"Detector sees: "+p.tags.join(", ")+".":nothingSeen(p))}
function nothingSeen(p){return p.unchecked?"G2's camera never checked it for a person.":"Detector sees nothing it knows."}
function paintCard(c,p,m){
 const gone=p.state==="gone",done=p.state==="named"||p.state==="person";
 c.className="pic"+(done?" named":"")+(gone?" gone":"");
 c.setAttribute("aria-selected",String(m.sel.has(p.id)));c.setAttribute("tabindex",p.id===m.cur?"0":"-1");
 const what=gone?"Deleted":p.state==="person"?"⊘ Person, not for training":p.state==="named"?"✓ "+p.name:"Not named";
 const cap=c.querySelector(".cap");
 cap.replaceChildren(h("b",{},what));
 if(gone)cap.append(h("button",{class:"link",tabindex:"-1",onclick:e=>{e.stopPropagation();restore(p)}},"Restore"));
 else{cap.append(h("span",{class:"muted"},p.state==="named"?"not confirmed · "+clock(p.time):clock(p.time)));
  if(p.guess&&p.state==="unnamed")cap.append(h("span",{class:"guess"},h("button",{tabindex:"-1",onclick:e=>{e.stopPropagation();acceptGuess(p)}},"G2 guesses "+p.guess+"?")))}
 c.setAttribute("aria-label","Picture "+(list().indexOf(p)+1)+", "+clock(p.time)+", "+(gone?"deleted":p.state==="person"?"person, not for training":p.state==="named"?p.name+", not confirmed":"not named"+(p.guess?", G2 guesses "+p.guess:"")))}

// ---- the enlarged picture, for new pictures here and for wall pictures (tools/g2_wall_ui.js)
/* Left and Right move through `ids()`, Esc closes on the card of the picture last shown. `show(id, repaint)` gives what stands between the heading and the buttons. */
function viewer({title,ids,start,show,back}){
 let cur=start;const d=h("dialog",{"aria-label":title,class:"wide one"});
 const move=n=>{const l=ids(),i=l.indexOf(cur)+n;if(i>=0&&i<l.length){cur=l[i];paint()}};
 function paint(){
  if(!d.isConnected)return;const l=ids();if(!l.includes(cur))return d.close();
  const had=d.contains(document.activeElement)?document.activeElement.dataset.key:"next";
  d.replaceChildren(h("h3",{},title+" · "+(l.indexOf(cur)+1)+" of "+l.length),...show(cur,paint),
   h("div",{class:"dlgfoot"},h("button",{"data-key":"prev",onclick:()=>move(-1)},"‹ Left"),h("button",{"data-key":"next",onclick:()=>move(1)},"Right ›"),h("button",{"data-key":"close",onclick:()=>d.close()},"Close ",kbd("Esc"))));
  const f=[...d.querySelectorAll("[data-key]")].find(x=>x.dataset.key===had)||d.querySelector("[data-key=close]");f.focus()}
 d.addEventListener("keydown",e=>{if(e.metaKey||e.ctrlKey||e.altKey)return;
  if(e.key==="ArrowLeft"){e.preventDefault();move(-1)}else if(e.key==="ArrowRight"){e.preventDefault();move(1)}});
 d.addEventListener("close",()=>{d.remove();back(cur)});
 document.body.appendChild(d);d.showModal();paint();queueMicrotask(()=>window.placeToast&&window.placeToast())}
const byId=id=>{for(const o of D.outings){const p=o.pictures.find(p=>p.id===id);if(p)return p}};
function enlarge(id){
 if(!alive()||document.querySelector("dialog[open]"))return;
 const oid=cur,m=mem(oid);
 if(before&&before.id===id&&Date.now()-before.at<800){m.sel=before.sel;m.anchor=before.anchor}      // a double-click picks nothing
 before=null;m.cur=id;update();
 viewer({title:"New picture",start:id,ids:()=>list().map(p=>p.id),
  back:last=>{if(!alive()||cur!==oid||parts.id!==cur)return;m.cur=last;m.anchor=last;update();focusCard()},
  show:(pid,repaint)=>{const p=byId(pid),gone=p.state==="gone";
   const what=gone?"Deleted":p.state==="person"?"A person: not for training":p.state==="named"?p.name+", not confirmed":"Not named";
   return[h("img",{class:"big-img",src:src(p),alt:what+", "+clock(p.time)}),
    h("table",{class:"facts"},[["Name",what],["Taken",p.time?day(p.time)+", "+clock(p.time):"No date"],["G2 guesses",p.state==="unnamed"?p.guess:""]].filter(x=>x[1]).map(([k,v])=>h("tr",{},h("th",{},k),h("td",{},v)))),
    gone?null:p.tags.length?h("div",{class:"chips"},h("span",{class:"muted"},"Detector sees:"),p.tags.map(t=>h("button",{"data-key":"tag-"+t,"aria-label":"Remove the tag "+t+" as wrong",title:"Wrong? Remove this tag",onclick:()=>untag(pid,t,repaint)},t+" ×"))):h("p",{class:"muted small"},p.unchecked?nothingSeen(p):"The detector sees nothing it knows.")]}})}
function untag(id,label,repaint){
 const run=restore=>send(()=>api("/api/pictures/label",{path:byId(id).path,label,restore}));
 const p=byId(id);p.tags=p.tags.filter(t=>t!==label);repaint();
 run(false).then(()=>{toast("Removed the tag: "+label,async()=>{const got=await run(true);await chain;repaint();return got.taken_out?"Undone. With that tag back G2’s camera sees a person, so the picture was taken out of training.":"Undone."});chain.then(repaint)},()=>chain.then(repaint))}

// ---- names
const known=()=>D.names;                                                      // [{name, n}]: confirmed objects with their pictures, then names not confirmed yet
const canonical=text=>(known().find(x=>norm(x.name)===norm(text))||{}).name;
/* The number keys, fixed for the whole outing: what the detector saw here, then the most used names. The room does not reorder them. */
function quickNames(){
 const m=mem(cur);
 if(!m.quick){const seen=new Map();for(const p of list())for(const t of p.tags)seen.set(t,(seen.get(t)||0)+1);
  const all=[...[...seen].sort((a,b)=>b[1]-a[1]).map(x=>x[0]),...known().filter(x=>x.n).map(x=>x.name)];
  m.quick=[...new Map(all.map(n=>[norm(n),canonical(n)||n])).values()].slice(0,12)}
 return m.quick}
function drawNames(){
 const text=typed.trim(),box=parts.names;parts.hint.replaceChildren();
 if(!text){choices=quickNames();box.className="quick";
  box.replaceChildren(...choices.map((n,i)=>h("button",{onclick:()=>name(n)},i<9?[kbd(String(i+1))," "]:null,n)));return}
 box.className="sugg";
 const names=known(),got=suggest(text,names);choices=got.rows;
 if(got.hint)parts.hint.replaceChildren(h("div",{class:"hint"},got.hint));
 hi=Math.max(0,Math.min(hi,choices.length-1));
 box.replaceChildren(...suggestButtons(got,names,hi,name))}
/* The rows offered for a typed name, shared with the object dialog. Return takes the first row, which is what was typed (or the existing name it spells), unless the arrows moved to another. */
const saved=t=>t.replace(/\s+/g," ").trim().toLowerCase().replace(/[^a-z0-9 \-]/g,"").replace(/\s+/g," ").trim().slice(0,40).trim();   // as clean_name on the server
function suggest(typed,names){
 const text=saved(typed);
 if(!/^[a-z0-9]/.test(text))return{rows:[],exact:undefined,hint:"A name starts with a letter or a number (a to z, 0 to 9)."};
 const changed=text!==typed.replace(/\s+/g," ").trim().toLowerCase()?"“"+typed+"” will be saved as “"+text+"”. ":"";
 const q=norm(text),low=text,exact=(names.find(x=>norm(x.name)===q)||{}).name,n=x=>x.name;
 const near=names.map(n).filter(x=>x!==exact&&q.length>2&&apart(norm(x),q)<=(q.length>3?2:1));
 const starts=names.filter(x=>x.name!==exact&&x.name.toLowerCase().startsWith(low)).sort((a,b)=>b.n-a.n).map(n);
 const has=names.map(n).filter(x=>x!==exact&&x.toLowerCase().includes(low)&&!starts.includes(x));
 const rows=[exact||text,...new Set([...starts,...near,...has])].slice(0,6);
 const hint=exact&&exact!==typed?"“"+typed+"” is the same as “"+exact+"”. It will be saved as “"+exact+"”.":changed+(!exact&&rows[1]?"You already use “"+(near[0]||rows[1])+"”. Press ↓ to choose a name, or Return to keep “"+text+"”.":"");
 return{rows,exact,hint}}
function suggestButtons(got,names,hi,use){return got.rows.map((v,i)=>{const k=names.find(x=>x.name===v);
 return h("button",{"aria-selected":String(i===hi),onclick:()=>use(v)},h("span",{},!got.exact&&i===0?"New name: "+v:v),h("span",{class:"muted small"},!k?"not used yet":k.n?plural(k.n,"picture"):"named, not confirmed yet"))})}
function nameKeys(e){
 if(e.key==="ArrowDown"){hi=Math.min(choices.length-1,hi+1);drawNames();e.preventDefault()}
 else if(e.key==="ArrowUp"){hi=Math.max(0,hi-1);drawNames();e.preventDefault()}
 else if(e.key==="Enter"){e.preventDefault();if(e.metaKey||e.ctrlKey)return;e.stopPropagation();if(typed.trim()&&choices[hi]&&!e.repeat)name(choices[hi])}
 else if(e.key==="Escape"){e.preventDefault();e.stopPropagation();typed="";parts.input.value="";drawNames();focusCard()}}

// ---- actions: shown at once, then sent
function advance(done){
 const m=mem(cur),l=list();m.sel.clear();
 const from=Math.max(...done.map(p=>l.indexOf(p)));
 let next=null,other=null;
 for(let k=1;k<=l.length&&!next;k++){const p=l[(from+k)%l.length];if(p.state==="unnamed")next=p;else if(!other&&p.state!=="gone")other=p}
 if(next)m.cur=next.id;else if(other&&(at()||{}).state==="gone")m.cur=other.id;
 m.anchor=m.cur;typed="";hi=0;parts.input.value=""}
/* One action, one undo: it remembers only the pictures it touched. `say` gets the server's answer. */
function act(what,ids,path,body,say){
 const oid=cur,m=mem(oid),entry={what,ids,outing:oid};
 entry.req=send(()=>post(path,body));m.undo.push(entry);
 entry.req.then(got=>{if(say)toast(say(got),()=>reverse(entry))},()=>{const i=m.undo.indexOf(entry);if(i>=0)m.undo.splice(i,1)});
 return entry}
function recount(){const o=outing();o.waiting=o.pictures.filter(p=>p.state!=="gone").length;o.started=o.waiting>0&&(o.started||o.pictures.some(p=>p.state!=="unnamed"))}
function after(t,moveOn){recount();if(moveOn)advance(t);drawStrip();update();focusCard()}
const none=()=>toast("Choose a picture that is not deleted first.");
const ids=t=>t.map(p=>p.id);
// the captions that just took a name flash, since the cursor has already moved on; a deleted picture fades to its faint state
const flash=t=>{if(window.motion)for(const p of t){const c=cards.get(p.id);if(c)window.motion.play(c.querySelector(".cap"),[{backgroundColor:"rgba(98,212,255,.55)",offset:0}],250)}};
const fadeOut=t=>{if(window.motion)for(const p of t){const c=cards.get(p.id);if(c)window.motion.play(c.querySelector("img"),[{opacity:1},{opacity:.18}],180)}};
// the tick draws itself on the first drawing of a finished panel; a redraw while it draws carries on from there
function tick(d){const sign=h("span",{class:"tick"},"✓");const since=d.ticked===undefined?0:Date.now()-d.ticked;if(d.ticked===undefined)d.ticked=Date.now();
 if(window.motion&&since<350)window.motion.play(sign,[{clipPath:"inset(0 100% 0 0)"},{clipPath:"inset(0 0 0 0)"}],{duration:350,delay:-since});return sign}
function name(n,t){
 const moveOn=!t;t=t||targets();if(!t.length)return none();
 const nm=canonical(n)||n.trim().toLowerCase();
 for(const p of t){p.state="named";p.name=nm}
 if(!canonical(nm))D.names.push({name:nm,n:0});
 act("name",ids(t),"name",{ids:ids(t),name:nm},got=>"Named "+plural(got.count,"picture")+" “"+got.name+"”. Not in training until you confirm."+(got.wrong?" G2’s guess “"+got.wrong+"” is recorded as wrong.":""));
 if(moveOn)after(t,true);else{recount();drawStrip();update();focusCard()}
 flash(t)}
function acceptGuess(p){if(p&&p.state==="unnamed"&&p.guess){const was=mem(cur).cur;name(p.guess,[p]);mem(cur).cur=was;update();focusCard()}}
function person(){
 const t=targets();if(!t.length)return none();
 const off=t.every(p=>p.state==="person");
 for(const p of t)p.state=off?(p.name?"named":"unnamed"):"person";
 act("person",ids(t),"person",{ids:ids(t)},got=>got.marked?"Marked "+plural(got.count,"picture")+" as a person. Kept out of training.":"Person flag removed.");
 after(t,true)}
function remove(){
 const t=targets();if(!t.length)return;
 if(!mem(cur).sel.size&&Date.now()-lastDel<600)return;                       // a key pressed twice in a hurry takes one picture
 lastDel=Date.now();
 for(const p of t){p.was=p.state;p.state="gone"}
 act("delete",ids(t),"delete",{ids:ids(t)},got=>plural(got.count,"picture")+" moved to Trash, with any training copy. What G2 already learned is not unlearned."+notDeleted(got));
 after(t,true);fadeOut(t)}
function restore(p){
 p.state=p.was||"unnamed";mem(cur).cur=p.id;
 act("restore",[p.id],"restore",{ids:[p.id]},got=>got.training?"Restored, with its training copy.":"Restored. It is not in training.");
 after([p],false)}
function setRoom(r){
 const o=outing();if(o.room===r)return focusCard();
 o.room=r;if(!D.rooms.includes(r))D.rooms.push(r);
 act("room",[],"room",{outing:cur,room:r},got=>"Room set to "+got.room+" for this outing.");
 update();focusCard()}
/* Reverses one action only, whichever outing is on screen. */
function reverse(entry){
 const m=mem(entry.outing),i=m.undo.indexOf(entry);
 if(i<0)return Promise.resolve("That is already confirmed or undone.");
 m.undo.splice(i,1);
 const run=send(async()=>post("undo",{action:(await entry.req).action}));
 return gate.until(run.then(got=>{if(got.files.length&&entry.ids.length){m.cur=entry.ids[0];m.anchor=m.cur}m.sel.clear();
   const back=chain.then(()=>{if(alive()&&entry.outing===cur){draw();focusCard()}});
   return back.then(()=>got.lost?plural(got.lost,"picture")+" could not be brought back.":"Undone: "+got.undone+".")},e=>"Not undone: "+e.message))}
function undo(){const m=mem(cur),e=m.undo[m.undo.length-1];if(!e||m.done)return toast("Nothing to undo in this outing.");reverse(e).then(msg=>toast(msg))}
function selectAll(){const m=mem(cur);m.sel=new Set(list().filter(p=>p.state==="unnamed").map(p=>p.id));update();focusCard()}
function toggle(p){if(!p||p.state==="gone")return;const s=mem(cur).sel;if(s.has(p.id))s.delete(p.id);else s.add(p.id)}
function range(a,b){const m=mem(cur),l=list(),x=l.findIndex(p=>p.id===a),y=l.findIndex(p=>p.id===b);m.sel.clear();
 for(let i=Math.min(x,y);i<=Math.max(x,y);i++)if(l[i]&&l[i].state!=="gone")m.sel.add(l[i].id)}
function click(id,e){
 if(dragEnded||e.detail>1)return;const m=mem(cur),p=list().find(q=>q.id===id);if(!p)return;
 before={id,sel:new Set(m.sel),anchor:m.anchor,at:Date.now()};
 if(e.shiftKey){range(m.anchor,id);m.cur=id}else{m.cur=id;m.anchor=id;toggle(p)}
 update();focusCard()}

// ---- dialogs
function dialog(title,body,buttons){
 const was=document.activeElement,d=h("dialog",{"aria-label":title});let chose=false;
 d.append(h("h3",{},title),body,h("div",{class:"dlgfoot"},buttons.map(b=>h("button",{class:b.primary?"primary":b.danger?"danger":null,autofocus:b.focus||null,"data-key":b.key||null,onclick:e=>{if(b.stay)return b.run(e,d);chose=!!b.run;d.close();if(b.run)b.run()}},b.t))));
 d.addEventListener("close",()=>{d.remove();if(!chose){if(was&&was.isConnected&&was!==document.body)was.focus();else focusCard()}});
 document.body.appendChild(d);d.showModal();queueMicrotask(()=>window.placeToast&&window.placeToast());return d}
function newRoom(use){
 const input=h("input",{"aria-label":"New room name",maxlength:"40",autofocus:true});let d=null;
 const ok=()=>{const v=input.value.trim().toLowerCase().replace(/\s+/g," ");if(!v)return focusCard();use(D.rooms.find(x=>norm(x)===norm(v))||v)};
 input.addEventListener("keydown",e=>{if(e.key==="Enter"){e.preventDefault();e.stopPropagation();d.close();ok()}});
 d=dialog("New room",input,[{t:"Cancel"},{t:"Use this room",primary:true,run:ok}])}
function asideDialog(){
 const o=outing();if(!o||!o.aside.length)return;const n=o.aside.length;
 const thumbs=h("div",{class:"thumbs"},o.aside.map(p=>h("figure",{},h("img",{loading:"lazy",alt:p.why,src:src({state:"aside",path:p.path})}),h("figcaption",{},p.why||"set aside"))));
 const gone=ids(o.aside);
 dialog("Set aside: "+plural(n,"picture"),h("div",{class:"col"},thumbs,h("p",{class:"muted small"},"They are not added to training and do not count as waiting.")),
  [{t:"Keep them aside",focus:true},{t:"Delete them",danger:true,run:()=>dialog("Delete "+plural(n,"set-aside picture")+"?",h("p",{},n===1?"It goes to the Trash, where you can restore it.":"They go to the Trash, where you can restore them."),
    [{t:"Cancel",focus:true},{t:"Delete "+plural(n,"picture"),danger:true,run:()=>{const now=outing();now.aside=[];update();focusCard();
      act("delete",gone,"delete",{ids:gone},got=>plural(got.count,"set-aside picture")+" moved to Trash."+notDeleted(got))}}])}])}
async function review(){
 const o=outing(),m=mem(cur),oid=cur;if(!o||m.done||document.querySelector("dialog[open]"))return;
 if(!o.pictures.some(p=>p.state!=="unnamed"))return toast("Nothing to confirm yet.");
 await chain;let r;
 try{r=await api("/api/label/review?outing="+encodeURIComponent(oid))}catch(e){return toast(failed(e))}
 if(!alive()||cur!==oid||document.querySelector("dialog[open]"))return;
 let room=r.room,go_=null;
 const roomLine=h("p",{},"Room: ",h("b",{},room||"⚠ not set"));
 const pick=v=>{setRoom(v);room=v;roomLine.replaceChildren("Room: ",h("b",{},v));if(chips)chips.querySelectorAll("button").forEach(b=>b.setAttribute("aria-pressed",String(b.textContent===v)));go_.textContent="Confirm";go_.focus()};
 const chips=room?null:h("div",{class:"chips",role:"group","aria-label":"Which room was this"},D.rooms.map((v,i)=>h("button",{autofocus:i===0||null,onclick:()=>pick(v)},v)),h("button",{autofocus:!D.rooms.length||null,onclick:()=>newRoom(pick)},"+ new"));
 const body=h("div",{class:"col"},
  chips?h("div",{class:"ask"},h("b",{},"⚠ Which room was this?"),chips):null,
  r.filter?h("p",{class:"warnline",role:"alert"},r.filter):null,
  h("p",{class:"big"},plural(r.add,"picture")+" will be added to training"),
  r.names.length?h("table",{},h("tr",{},h("th",{},"Name"),h("th",{},"Pictures"),h("th",{},"In training now")),r.names.map(x=>h("tr",{},h("td",{},x.name+(x.new?" (new name)":"")),h("td",{},x.n),h("td",{},x.already)))):null,
  r.names.length?h("p",{class:"muted small"},"“In training now” also counts older pictures that are no longer listed here."):null,
  r.not_added.length?h("p",{class:"warnline"},plural(r.not_added.length,"named picture")+" will not be added: "+r.not_added.map(x=>x.name+" ("+x.why+")").join(", ")+"."):null,
  roomLine,h("p",{},"Kept out of training: "+plural(r.person,"person picture")+". In Trash: "+r.deleted+". Still waiting: "+r.waiting+"."),
  h("p",{class:"muted small"},"Nothing joins training until you press Confirm."));
 const d=dialog("Add to training?",body,[{t:"Go back",key:"back"},{t:room?"Confirm":"Confirm without a room",primary:true,focus:!!room,key:"yes",run:()=>confirmNow(oid,r)}]);
 go_=d.querySelector("[data-key=yes]")}
function confirmNow(oid,r){
 const m=mem(oid);if(m.confirming)return;m.confirming=true;
 toast("Confirming…");
 const job=send(()=>post("confirm",{outing:oid,ids:r.ids}));
 job.then(got=>{m.confirming=false;m.undo=[];m.sel.clear();m.cur=null;m.done={...got,words:got.batch?null:[]};toastBox.style.display="none";
   chain.then(()=>{if(alive()&&cur===oid){draw();const b=parts.main.querySelector(".done button")||parts.main.querySelector("button");if(b)b.focus()}});
   if(got.batch)api("/api/label/gallery",{batch:got.batch}).catch(()=>({words:["G2’s answer could not be read. The pictures are in training on this Mac, and G2 gets them with the next sync."]}))
     .then(x=>{m.done&&(m.done.words=x.words);if(alive()&&cur===oid&&m.done)draw()})},
  ()=>{m.confirming=false})}
function nextOuting(){const i=D.outings.findIndex(o=>o.id===cur);for(let k=1;k<D.outings.length;k++){const o=D.outings[(i+k)%D.outings.length];if(o.waiting)return o}return null}
function drawDone(o,m){
 const d=m.done,next=nextOuting(),left=o.waiting,had=parts.main.contains(document.activeElement)?document.activeElement.dataset.key:null;
 parts.id=null;cards.clear();
 const names=Object.entries(d.names).map(([k,v])=>v+" "+k).join(", ");
 parts.main.replaceChildren(h("div",{class:"panel done",role:"status"},
  window.g2Face?window.g2Face("large","ok"):null,
  h("p",{class:"big"},tick(d),d.added?" "+plural(d.added,"picture")+" added to training":" Confirmed. No pictures were added to training"),
  h("p",{},(names?names+". ":"")+plural(d.person,"person picture")+" kept out, "+d.deleted+" in Trash, "+left+" still waiting here."),
  d.not_added.length?h("p",{class:"warnline"},"Not added: "+d.not_added.map(x=>x.name+" ("+x.why+")").join(", ")+"."):null,
  d.failed.length?h("p",{class:"bad",role:"alert"},plural(d.failed.length,"picture")+" could not be added and "+(d.failed.length===1?"is":"are")+" still waiting: "+d.failed.map(x=>x.name+" ("+x.why+")").join(", ")+"."):null,
  d.words===null?h("p",{class:"muted"},"Telling G2…"):d.words.map(w=>h("p",{},w)),
  h("p",{class:"muted"},plural(d.counts.to_label,"picture")+" left to label in all."),
  h("div",{class:"b-row center"},
   next?h("button",{class:"primary","data-key":"next",onclick:()=>open(next.id)},"Next outing: "+(next.start?day(next.start)+", ":"")+plural(next.waiting,"picture")+" ",kbd("↩")):h("b",{},"All outings are done."),
   left?h("button",{"data-key":"finish",onclick:()=>{m.done=null;draw();focusCard()}},"Finish the "+left+" left here"):null,
   h("button",{"data-key":"later",onclick:()=>go("bridge")},"Done for now"))));
 if(had){const b=[...parts.main.querySelectorAll("button")].find(x=>x.dataset.key===had);if(b)b.focus()}}

// ---- keys (tools/g2_views_ui.js hands them over while this view is open and no dialog is)
function key(e){
 if(!alive()||!D||!cur||!parts)return false;
 const m=mem(cur),active=document.activeElement,typing=/^(INPUT|TEXTAREA|SELECT)$/.test((active||{}).tagName||"");
 if(typing||e.altKey)return false;
 if(gate.held(()=>key(e)))return true;
 const k=e.key,low=k.toLowerCase();
 if((k==="["||k==="]")&&!e.metaKey&&!e.ctrlKey){const i=D.outings.findIndex(o=>o.id===cur),o=D.outings[i+(k==="]"?1:-1)];if(o)open(o.id);return true}
 if(m.done||parts.id!==cur)return false;
 if((e.metaKey||e.ctrlKey)&&k==="Enter"){if(!e.repeat)review();return true}
 if((e.metaKey||e.ctrlKey)&&low==="z"){undo();return true}
 if(e.metaKey||e.ctrlKey)return false;
 if(parts.rooms.contains(active)){const b=[...parts.rooms.children],i=b.indexOf(active);
  if(k==="ArrowRight"||k==="ArrowDown"){b[(i+1)%b.length].focus();return true}
  if(k==="ArrowLeft"||k==="ArrowUp"){b[(i+b.length-1)%b.length].focus();return true}
  if(k==="Escape"){focusCard();return true}}
 const onCard=active===document.body||parts.grid.contains(active)&&active.classList.contains("pic");
 const l=list(),cols=getComputedStyle(parts.grid).gridTemplateColumns.split(" ").length,step={ArrowLeft:-1,ArrowRight:1,ArrowUp:-cols,ArrowDown:cols}[k];
 if(step&&onCard){const to=l[Math.max(0,Math.min(l.length-1,index()+step))].id;
  if(e.shiftKey){m.cur=to;range(m.anchor,to)}else{m.cur=to;m.anchor=to}update();focusCard();return true}
 if(k===" "&&onCard){toggle(at());m.anchor=m.cur;update();focusCard();return true}
 if(k==="Enter"&&onCard){if(!e.repeat){if(at().state==="gone")restore(at());else parts.input.focus()}return true}
 if(low==="a"){selectAll();return true}
 if(low==="v"){if(!e.repeat)enlarge(at().id);return true}
 if(low==="n"){parts.input.focus();return true}
 if(low==="r"){(parts.rooms.querySelector("[aria-pressed=true]")||parts.rooms.firstChild).focus();return true}
 if(low==="s"){asideDialog();return true}
 if(low==="z"){if(!e.repeat)undo();return true}
 if(k==="Backspace"||k==="Delete"){if(!e.repeat)remove();return true}
 if(low==="g"){if(!e.repeat)acceptGuess(at());return true}
 if(low==="p"){if(!e.repeat)person();return true}
 if(/^[1-9]$/.test(k)){const n=quickNames()[+k-1];if(n&&!e.repeat)name(n);return true}
 if(k==="Escape"&&m.sel.size){m.sel.clear();update();focusCard();return true}
 return false}
window.addEventListener("mouseup",()=>{if(drag&&drag.moved){dragEnded=true;setTimeout(()=>{dragEnded=false},0)}drag=null});
window.labelView={show,key};
window.labelParts={norm,suggest,suggestButtons,clock,viewer};
})();
