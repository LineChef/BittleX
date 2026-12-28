/* The Sync and Trash dialogs, which open over whatever view is shown (inserted into tools/g2_review.py's page at start-up). Sync shows each step of the copy from G2 and the edits waiting to be
   sent; Trash restores, and is the only place anything is erased for good. The server does every change. All text goes in as text. */
(function(){
const {h,add,plural,day}=window.dom;
const STEP={goals:"Goals",pictures:"Pictures",walklogs:"Walking logs",walls:"Wall pictures",memorydb:"Memory",logs:"Logs",groom:"Tidying",charts:"Charts",gallery:"Object gallery",edits:"Waiting edits"};
const stepName=k=>Object.hasOwn(STEP,k)?STEP[k]:k;
const G2=text=>String(text||"").replace(/\bthe Pi\b/g,"G2").replace(/\bThe Pi\b/g,"G2").replace(/\bPi\b/g,"G2");
const age=hours=>hours<1?"under an hour ago":hours<48?plural(Math.round(hours),"hour")+" ago":plural(Math.round(hours/24),"day")+" ago";
let open={};

function dialog(name,title){
 if(open[name])return null;
 const d=window.dialogs.modal(title,name==="trash"?"wide":null,()=>{open[name]=null;window.closedDialog&&window.closedDialog()});open[name]=d;return d}
// the view behind, the header and the counts read again after something changed
function behind(){window.refreshHeader();if(tab==="bridge")window.bridge.show();else load()}

// ---- Sync
function openSync(){
 const d=dialog("sync","Sync");if(!d)return;
 const line=h("p",{}),tried=h("p",{class:"bad"}),storage=h("p",{class:"warn"}),progress=h("div",{"aria-live":"polite"}),rows=h("tbody",{}),edits=h("div",{class:"col"});
 const send=h("button",{"data-key":"send",hidden:true,onclick:()=>sendNow()},"Send now"),sync=h("button",{class:"primary","data-key":"sync-now",onclick:()=>syncNow()},"Sync from G2");
 const close=h("button",{autofocus:true,"data-key":"close",onclick:()=>d.close()},"Close");
 add(d,[h("h3",{},"Sync"),line,tried,storage,progress,h("table",{class:"steps"},h("thead",{},h("tr",{},h("th",{},"Step"),h("th",{},"Last worked"),h("th",{class:"secs"},"Seconds"),h("th",{},"State"))),rows),edits,
  h("div",{class:"dlgfoot"},close,send,sync)]);close.focus();
 const cells=new Map();let bar=null;let timer=null,running=false,waiting=0,sending=false,seq=0,before;       // before: the time on the last run's record while none runs
 const here=()=>open.sync===d;
 const buttons=()=>{send.hidden=!waiting;send.disabled=running||sending;sync.disabled=running||sending};

 function drawSteps(got){
  for(const t of got.tasks){
   let c=cells.get(t.task);
   if(!c){c=[h("td",{},stepName(t.task)),h("td",{}),h("td",{class:"secs"}),h("td",{})];cells.set(t.task,c);rows.appendChild(h("tr",{},c))}
   const secs=(got.times||{})[t.task];
   c[1].textContent=t.last_ok;c[2].textContent=secs===undefined?"—":secs<1?"under 1":String(Math.round(secs));
   c[3].textContent=t.failed?"■ Failed"+(t.why?": "+G2(t.why):""):t.stale?"▲ Old":"✓ OK";c[3].className=t.failed?"bad":t.stale?"warn":"good"}
  storage.textContent=got.storage?"Pictures use "+got.storage.mb+" of "+got.storage.budget_mb+" MB":"";storage.hidden=!got.storage;
  const p=got.progress;
  drawBar(p,got.running);
  const now=p&&cells.get(p.step);if(now){now[3].textContent="Copying…";now[3].className="copying"}
  const last=got.last;
  tried.textContent=last&&last.outcome!=="ok"&&!got.running?"Last try "+last.when+": "+G2(last.message):"";tried.hidden=!tried.textContent}
 // the bar is kept while a sync runs, so that it slides to the next step instead of being made again
 function drawBar(p,busy){
  if(!p){bar=null;progress.replaceChildren(...(busy?[h("div",{},"Starting…")]:[]));return}
  if(!bar){bar={text:h("div",{}),box:h("div",{class:"progress",role:"progressbar","aria-valuemin":"0"}),fill:h("i",{class:"syncpulse"})};bar.box.appendChild(bar.fill);progress.replaceChildren(bar.text,bar.box)}
  const to=(100*p.index)/Math.max(1,p.total),text="Step "+p.index+" of "+p.total+": "+stepName(p.step);
  if(bar.text.textContent!==text)bar.text.textContent=text;
  bar.box.setAttribute("aria-valuemax",String(p.total));bar.box.setAttribute("aria-valuenow",String(p.done.length));
  bar.fill.style.width=to+"%";
  if(bar.at!==undefined&&bar.at!==to&&window.motion)window.motion.play(bar.fill,[{width:bar.at+"%"},{width:to+"%"}],{duration:400,easing:"ease"});
  bar.at=to}
 function drawTop(status,got){
  const y=status.sync,last=got.last,failedTry=last&&last.outcome!=="ok"&&!got.running;       // said on its own line, so not a second time in the headline
  const problems=(y.problems||[]).filter(t=>!(failedTry&&t.startsWith("Last sync: "))).map(G2);
  line.replaceChildren();
  add(line,[h("span",{class:"lamp "+(y.error?"warn":y.level),"aria-hidden":"true"},{ok:"●",warn:"▲",bad:"■"}[y.error?"warn":y.level]),
   y.error?"The sync state could not be read.":got.running||got.progress?"Copying from G2…":y.new?"Nothing copied from G2 yet.":problems.length?problems.join(". ")+".":
    "Copied from G2 "+age(y.age_h)+(failedTry?".":". All "+got.tasks.length+" steps worked.")])}

 function drawEdits(state,goal,area){
  // a record's own words are shown as they are; only what the page wrote says "the Pi" the other way
  const mem=((state&&state.pending)||[]).map(p=>({...p,words:()=>p.text})),goals=((goal&&goal.goals)||[]).map(p=>({...p,words:()=>area&&window.goalArea?window.goalArea.line(p,area):G2(p.text)}));waiting=mem.length+goals.length;
  const sent=[...((state&&state.history)||[]).map(x=>({time:x.time,text:x.text})),...((goal&&goal.goal_history)||[]).map(x=>({time:x.time,text:x.text+(x.ok?"":" (failed)")}))]
   .sort((a,b)=>String(b.time).localeCompare(String(a.time))).slice(0,5);
  const had=edits.contains(document.activeElement)?[...edits.querySelectorAll("button")].indexOf(document.activeElement):-1;
  const group=(title,list,cancel)=>list.length?[h("h4",{},title),list.map(p=>h("div",{class:"b-row between edit"},
    h("span",{class:"grow"},p.words(),p.error?h("div",{class:"small bad"},"Last try failed: "+G2(p.error)):null,p.note?h("div",{class:"small muted"},p.note):null),
    p.cancellable===false?null:h("button",{"data-key":"cancel-"+p.id,"aria-label":"Cancel: "+p.words(),onclick:()=>cancelEdit(cancel,p)},"Cancel")))]:null;
  edits.replaceChildren();
  add(edits,[group("Memory and pictures",mem,"/api/review/cancel"),group("Goals",goals,"/api/goals/cancel"),waiting?null:h("p",{class:"muted small"},"No edits waiting to send."),
   sent.length?[h("h4",{},"Last sent"),sent.map(x=>h("div",{class:"small muted"},G2(x.text)+" ("+x.time+")"))]:null]);
  if(had>=0){const b=edits.querySelectorAll("button");(b[Math.min(had,b.length-1)]||sync).focus()}}

 async function read(){
  clearTimeout(timer);const mine=++seq;
  let got,status,state=null,goal=null,area=null;
  try{[got,status]=await Promise.all([api("/api/sync"),api("/api/overview/status")])}
  catch(e){if(here()&&mine===seq){line.textContent="The sync state could not be read. "+G2(e.message);timer=setTimeout(read,4000)}return}
  let why="";
  try{[state,goal]=await Promise.all([api("/api/review/state"),api("/api/waiting")])}catch(e){why=e.message}
  if(goal&&goal.goals.length)area=await api("/api/goals").catch(()=>null);          // goals and settings by name
  if(!here()||mine!==seq)return;
  const was=running;running=!!(got.running||got.progress);
  drawSteps(got);drawTop(status,got);
  if(why){edits.replaceChildren(h("p",{class:"bad",role:"alert"},"The edits waiting could not be read. "+G2(why)));waiting=0}else drawEdits(state,goal,area);
  buttons();
  const ran=got.last&&got.last.time,fresh=ran!==before;
  if(!running||before===undefined)before=ran;
  if(running)timer=setTimeout(read,2000);
  else if(was){const l=got.last;toast(!l||!fresh?"The sync stopped and left no record of what it did.":l.outcome==="ok"?"Sync done: "+G2(l.message):l.outcome==="partial"?"Sync finished with a problem: "+G2(l.message):"Sync did not run: "+G2(l.message));behind()}}
 async function syncNow(){
  if(running||sending)return;running=true;buttons();
  try{const r=await api("/api/sync",{start:true});toast(r.started?"Sync started. It takes a few minutes when G2 is on.":"A sync is already running.")}catch(e){running=false;toast(failed(e))}
  await read()}
 async function sendNow(){
  if(sending)return;sending=true;buttons();toast("Sending…");
  const said=[];
  try{const [state,goal]=await Promise.all([api("/api/review/state"),api("/api/waiting")]);
   if(state.pending.length)said.push((await api("/api/review/apply",{})).message);
   if(goal.goals.length)said.push((await api("/api/goals/apply",{})).message);
   toast(G2(said.join("; "))||"Sent.")}
  catch(e){toast(failed(e))}
  sending=false;await read();behind()}
 async function cancelEdit(path,p){
  try{await api(path,{id:p.id});toast("Cancelled: "+p.words())}catch(e){toast(G2(failed(e)))}
  await read();behind()}
 read()}

// ---- Trash
const KIND={facts:"Fact",exchanges:"Conversation",observations:"Observation"};
const BACK={unconfirmed:"Restored. It is waiting again and needs Confirm before it joins training.",person:"Restored. It is marked as a person and stays out of training.",training:"Restored, with its training copy.",out:"Restored. It is not in training."};
const itemText=t=>t.row.fact||t.row.caption||t.row.user_text||"(nothing)";
const shortDay=at=>{const d=new Date(at*1000);return day(d.getFullYear()+"-"+String(d.getMonth()+1).padStart(2,"0")+"-"+String(d.getDate()).padStart(2,"0"))};
const picUrl=p=>(p.wall?"/wtimg/":"/timg/")+p.path.split("/").map(encodeURIComponent).join("/")+"?t="+TOKEN;
function openTrash(){
 const d=dialog("trash","Trash");if(!d)return;
 const head=h("p",{}),grid=h("div",{class:"thumbs trash"}),morePics=h("div",{}),memory=h("div",{class:"col tight"}),moreMem=h("div",{});
 const empty=h("button",{class:"danger","data-key":"empty",hidden:true,onclick:()=>emptyTrash()},"Empty trash…"),close=h("button",{autofocus:true,"data-key":"close",onclick:()=>d.close()},"Close");
 add(d,[h("h3",{},"Trash"),head,grid,morePics,memory,moreMem,h("div",{class:"dlgfoot"},empty,close)]);close.focus();
 let got=null,pics=[],items=[],shown=24,rows=20,seq=0,busy=false;
 const here=()=>open.trash===d;
 const counted=(p,m)=>[p?plural(p,"picture"):"",m?plural(m,"memory item"):""].filter(Boolean).join(" and ");
 const restores=()=>[...grid.querySelectorAll("[data-key^='rp-']"),...memory.querySelectorAll("button")];
 function enlarge(p,label,gone){
  const big=window.dialogs.modal("Deleted picture","wide"),close=h("button",{onclick:()=>big.close()},"Close");
  add(big,[h("h3",{},label),h("img",{class:"big-img",src:picUrl(p),alt:label}),h("p",{class:"muted"},gone),h("div",{class:"dlgfoot"},close)]);close.focus()}
 function paint(){
  pics=[...got.pictures,...got.walls.map(w=>({...w,wall:true}))].sort((a,b)=>(b.at||0)-(a.at||0));
  items=[...got.memory].sort((a,b)=>String(b.deleted_at).localeCompare(String(a.deleted_at))||b.trash_id-a.trash_id);
  head.textContent=pics.length||items.length?counted(pics.length,items.length)+". Newest first.":"Trash is empty.";
  empty.hidden=!pics.length&&!items.length;
  grid.replaceChildren(...pics.slice(0,shown).map((p,i)=>{const name=p.path.split("/").slice(-2,-1)[0]||"wall";
   const label=p.wall?"Wall picture":p.path.startsWith("named/")?name:p.path.startsWith("looks/")?"Look picture":"New picture";
   const gone=p.at?"deleted "+shortDay(p.at):"";
   return h("figure",{},h("button",{class:"thumb","data-key":"big-"+p.path,"aria-label":"Enlarge: "+label+", "+p.path.split("/").pop(),onclick:()=>enlarge(p,label,gone)},h("img",{loading:"lazy",alt:"",src:picUrl(p)})),
    h("figcaption",{},label),h("div",{class:"small muted"},gone),h("button",{"data-key":"rp-"+p.path,"aria-label":"Restore "+label+", "+p.path.split("/").pop(),onclick:()=>restorePicture(p,i)},"Restore"))}));
  memory.replaceChildren(...items.slice(0,rows).map((t,i)=>h("div",{class:"b-row between memrow"},h("span",{class:"grow"},KIND[t.kind]+": "+itemText(t)+" · deleted "+day(String(t.deleted_at))),
   h("button",{"data-key":"rm-"+t.trash_id,"aria-label":"Restore "+KIND[t.kind]+": "+itemText(t),onclick:()=>restoreItem(t,i)},"Restore"))));
  const more=(box,total,have,step,go)=>box.replaceChildren(...(total>have?[h("button",{onclick:go},"Show "+Math.min(step,total-have)+" more")]:[]));
  more(morePics,pics.length,shown,24,()=>{const first=shown;shown+=24;paint();grid.querySelectorAll("[data-key^='rp-']")[first]?.focus()});
  more(moreMem,items.length,rows,20,()=>{const first=rows;rows+=20;paint();memory.querySelectorAll("button")[first]?.focus()})}
 async function read(){
  const mine=++seq;
  try{const t=await api("/api/trash");if(!here()||mine!==seq)return false;got=t;paint();return true}
  catch(e){if(here()&&mine===seq){head.textContent="The Trash could not be read. "+e.message;head.className="bad";empty.hidden=true}return false}}
 // one restore at a time; the focus goes to the Restore that took its place
 async function restore(run,said,list,at){
  if(busy)return;busy=true;
  try{const r=await run();toast(said(r))}catch(e){toast(failed(e))}
  busy=false;if(!await read())return;
  const b=list().querySelectorAll("[data-key^='r']");(b[Math.min(at,b.length-1)]||restores()[0]||close).focus();behind()}
 const restorePicture=(p,i)=>restore(()=>api(p.wall?"/api/walls/restore":"/api/pictures/restore",{paths:[p.path]}),r=>p.wall?"Restored.":r.state==="out"&&!p.path.startsWith("named/")?"Restored. It is waiting to be labeled again.":BACK[r.state]||"Restored.",()=>grid,i);
 const restoreItem=(t,i)=>restore(()=>api("/api/restore",{trash_id:t.trash_id,was:t.key}),()=>KIND[t.kind]+" restored.",()=>memory,i);
 // asked twice, about exactly what is counted: that list goes with the request, and anything added since stays
 function emptyTrash(){
  const seen={memory:got.memory.map(t=>t.key),pictures:got.pictures.map(p=>p.path),walls:got.walls.map(p=>p.path)};
  const p=seen.pictures.length+seen.walls.length,m=seen.memory.length,n=p+m;
  window.dialogs.ask("Empty the Trash?",counted(p,m)+" will be erased. This cannot be undone.","Erase…",()=>
   window.dialogs.ask("Erase "+plural(n,"item")+" for good?","There is no way to get them back.","Yes, erase "+plural(n,"item"),async()=>{
    try{const r=await api("/api/empty-trash",{seen});const newer=r.kept||0;
     toast("Erased for good: "+counted(r.pictures.removed+((r.walls||{}).removed||0),r.memory.removed)+"."+(newer?" "+plural(newer,"item")+" added since you asked "+(newer===1?"stays":"stay")+" in the Trash.":""))}
    catch(e){toast(failed(e))}
    await read();behind();if(here())close.focus()}))}
 head.textContent="Loading…";read()}

window.syncView={sync:openSync,trash:openTrash};
})();
