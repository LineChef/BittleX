/* The Memory page (inserted into tools/g2_review.py's page at start-up): facts, then conversations and observations. The server does every change and works out the clean-up findings; a panel whose
   data cannot be read says so and the others still show. All text goes in as text. */
(function(){
const {h,add,plural,day}=window.dom;
const PAGE=20,NEWEST=8,OFTEN=20;
const IMPORTANCE=["rarely matters","minor","normal","important","essential"];
const SECTIONS={facts:"mem-facts",exchanges:"mem-talks",observations:"mem-obs"};

// ---- the rules of the lists
const used=r=>Math.max(r.declared||0,r.matched||0);
const given=r=>r.injected||0;
const rare=r=>given(r)>=OFTEN&&used(r)===0;          // shown to G2 often and never said: a fact just added has not been shown at all
// a turn of one or two words that is all filler, or that G2 could only answer with "say that again": a wake word that was not a call
const FILL=new Set(("a an the and or but so if as of to in on at by for with from up out off it its is are was be been am do does did have has had not no yes yeah yep nope ok okay i me my we us you your he she him her they them this that these those there here what why how who when where which while than then just like ah oh uh um er hm hmm huh mm mhm eh ha well right alright").split(" "));
const CLARIFY=/(only caught|didn.t (quite |really )?(catch|get|hear)|missed (part|the|some)|not sure what you mean|say that again|could you (say|repeat)|cut off|got a bit lost|didn.t follow|just says)/i;
const likelyFalse=r=>{const w=(r.user_text||"").toLowerCase().match(/[a-z']+/g)||[];if(!w.length)return true;if(w.length>2)return false;return w.every(x=>FILL.has(x))||CLARIFY.test(r.assistant_text||"")};
// one list of facts to look at, each once, with why: near-duplicates, dated facts, older "I look like", shown and never said, core beyond the limit
const better=(a,b)=>{const worth=r=>[r.core?1:0,r.importance||0,used(r),given(r),r.id],x=worth(a),y=worth(b);for(let i=0;i<x.length;i++)if(x[i]!==y[i])return x[i]>y[i];return false};
function suggestions(facts,tidy,coreMax,kept){
 const byId=new Map(facts.map(r=>[r.id,r])),out=new Map();
 const put=(r,why,act)=>{if(!r||out.has(r.id))return;act=act||(r.core?"uncore":"delete");if(!kept.has(act+":"+r.id))out.set(r.id,{fact:r,act,why})};
 for(const p of tidy.duplicates||[]){const a=byId.get(p.a.id),b=byId.get(p.b.id);if(!a||!b||out.has(a.id)||out.has(b.id))continue;const keep=better(a,b)?a:b;
  put(keep===a?b:a,"Says nearly the same as “"+keep.fact+"” ("+Math.round(p.score*100)+"% of the words match).")}
 for(const r of tidy.dated||[])put(byId.get(r.id),"Names a date or time: a fact should stay true, not log when something happened.");
 for(const r of (tidy.look_like||[]).map(r=>byId.get(r.id)).filter(Boolean).sort((a,b)=>b.id-a.id).slice(1))put(r,"An older “I look like…” description: only the newest one counts.");
 for(const r of facts)if(rare(r))put(r,"Rarely used: shown "+given(r)+" times, said 0.");
 for(const r of facts.filter(r=>r.core).sort(order).slice(coreMax))put(r,"More core facts than G2 is shown ("+coreMax+"): this one is beyond the limit.","uncore");
 return[...out.values()]}
const order=(a,b)=>(b.core?1:0)-(a.core?1:0)||b.importance-a.importance||String(b.ts).localeCompare(String(a.ts))||b.id-a.id;

// ---- what you chose to keep, remembered in this browser
const stored=key=>{try{return new Set(JSON.parse(localStorage.getItem(key)||"[]"))}catch(e){return new Set()}};
const remember=(key,values)=>{try{const s=stored(key);for(const v of values)s.add(v);localStorage.setItem(key,JSON.stringify([...s]))}catch(e){}};

// ---- the page
let view=-1,parts=null,D={},reads={},filters={q:"",chip:"all",talkQ:"",talks:PAGE,open:null,obsQ:"",obsAll:false},repaintDialog=null;
const alive=()=>window.viewSeq()===view;
async function show(){
 const opts=window.memoryOpts||{};view=window.viewSeq();D={};
 filters={q:opts.q||"",chip:"all",talkQ:"",talks:PAGE,open:null,obsQ:"",obsAll:false};
 build();await readAll();if(!alive())return;
 if(opts.add&&!D.facts[0].error&&!parts.addBtn.disabled)factDialog(null);
 else if(tab!=="facts")document.getElementById(SECTIONS[tab])?.scrollIntoView()}
const readAll=()=>Promise.all([readFacts(),readTalks(),readObs()]);
async function get(path){try{return await api(path)}catch(e){return{error:e.message}}}
// one part at a time; an answer for a screen that was left, or older than a later read, is dropped
async function read(name,paths,paint){
 const mine=reads[name]=(reads[name]||0)+1,at=view,got=await Promise.all(paths.map(get));
 if(at!==view||!alive()||reads[name]!==mine)return;
 D[name]=got;paint();if(repaintDialog)repaintDialog()}
const readFacts=()=>read("facts",["/api/list?kind=facts","/api/facts/info","/api/facts/tidy","/api/review/state"],drawFacts);
const readTalks=()=>read("talks",["/api/list?kind=exchanges"],drawTalks);
const readObs=()=>read("obs",["/api/list?kind=observations","/api/observations/tidy","/api/review/state"],drawObs);
const rows=name=>D[name]&&Array.isArray(D[name][0])?D[name][0]:[];
const info=()=>({core_max:12,max_facts:30,...(D.facts&&!D.facts[1].error?D.facts[1]:{})});
const pending=name=>{const s=D[name]&&D[name][name==="facts"?3:2];return(s&&s.pending)||[]};
const waitTag=(name,kind,text)=>pending(name).some(p=>p.kind===kind&&p.about===text)?h("span",{class:"tag warn"},"Waiting to send"):null;

function search(label,key,value,typed){const i=h("input",{type:"search",placeholder:label,"aria-label":label,"data-key":key,value});i.addEventListener("input",()=>typed(i.value));return i}
function build(){
 const P=parts={factTitle:h("h2",{},"Facts"),chips:h("div",{class:"chips",role:"group","aria-label":"Which facts"}),addBtn:h("button",{"data-key":"addfact",onclick:()=>factDialog(null)},"Add fact"),
  full:h("span",{class:"small muted"}),tidy:h("button",{"data-key":"tidy",hidden:true,onclick:factClean}),facts:h("div",{}),
  talkTitle:h("h2",{},"Conversations"),noise:h("button",{"data-key":"noise",hidden:true,onclick:falseWakes}),talks:h("div",{}),talkBar:h("div",{}),
  obsTitle:h("h2",{},"Observations"),obsTidy:h("button",{"data-key":"obstidy",hidden:true,onclick:obsClean}),obs:h("div",{}),obsBar:h("div",{}),obsFoot:h("div",{class:"b-row"})};
 P.search=search("Search facts","factq",filters.q,v=>{filters.q=v;drawFacts()});
 P.talkSearch=search("Filter conversations","talkq","",v=>{filters.talkQ=v;filters.talks=PAGE;drawTalks()});
 P.obsSearch=search("Filter observations","obsq","",v=>{filters.obsQ=v;drawObs()});
 P.talkBar.append(P.talkSearch);P.obsBar.append(P.obsSearch);
 const panel=(id,...kids)=>h("section",{class:"panel col",id},...kids);
 $("#list").replaceChildren(h("div",{class:"col memory"},h("h1",{class:"areatitle t-memory"},window.areaIcon?window.areaIcon("memory"):null,"Memory"),
  panel(SECTIONS.facts,h("div",{class:"col"},P.factTitle,h("div",{class:"b-row"},P.search,P.chips,P.addBtn,P.full,P.tidy)),P.facts),
  h("div",{class:"goalgrid"},panel(SECTIONS.exchanges,h("div",{class:"b-row between"},P.talkTitle,P.noise),P.talkBar,P.talks),
   panel(SECTIONS.observations,h("div",{class:"b-row between"},P.obsTitle,P.obsTidy),P.obsBar,P.obs,P.obsFoot))));
 for(const box of [P.facts,P.talks,P.obs])box.append(h("p",{class:"muted"},"Loading…"))}
// a redraw keeps the focus where it was, or gives it to what took its place
function redraw(box,...kids){
 const had=box.contains(document.activeElement)?document.activeElement:null,key=had&&had.dataset.key,keys=had?[...box.querySelectorAll("[data-key]")].map(x=>x.dataset.key):[];
 box.replaceChildren();add(box,kids);
 if(!had)return;
 const now=[...box.querySelectorAll("[data-key]")],kind=String(key).split("-")[0];
 const to=now.find(x=>x.dataset.key===key)||now.filter(x=>x.dataset.key.startsWith(kind+"-"))[keys.filter(k=>k.startsWith(kind+"-")).indexOf(key)]||now[now.length-1];
 if(to)to.focus({preventScroll:true})}
const cannot=(what,why)=>h("p",{class:"bad",role:"alert"},what+" could not be read. "+why.charAt(0).toUpperCase()+why.slice(1)+".");

// ---- facts
function drawFacts(){
 if(!D.facts)return;
 const P=parts,all=rows("facts"),n=info();
 if(D.facts[0].error){redraw(P.facts,cannot("Facts",D.facts[0].error));P.addBtn.disabled=true;return}
 P.factTitle.textContent="Facts · "+all.length+" of at most "+n.max_facts;
 redraw(P.chips,[["all","All"],["core","Core"],["rare","Rarely used"]].map(([k,t])=>h("button",{"data-key":"chip-"+k,"aria-pressed":String(filters.chip===k),onclick:()=>{filters.chip=k;drawFacts()}},t)));
 P.addBtn.disabled=all.length>=n.max_facts;
 P.full.textContent=P.addBtn.disabled?n.max_facts+" facts is the most G2 holds. Delete one to add another.":"";
 const sug=cleanable();P.tidy.hidden=!sug.length;P.tidy.textContent="Suggested clean-up · "+sug.length;
 const q=filters.q.trim().toLowerCase(),list=all.filter(r=>r.fact.toLowerCase().includes(q)&&(filters.chip==="all"||(filters.chip==="core"?r.core:rare(r)))).sort(order);
 const max=Math.max(1,...all.map(given));
 redraw(P.facts,!all.length?h("p",{class:"muted"},"No facts yet."):[h("div",{class:"fact muted small"},h("span",{},"Fact"),h("span",{},"Importance"),h("span",{},"Use"),h("span",{})),
  list.map(r=>factRow(r,max)),list.length?null:h("p",{class:"muted"},"No fact matches.")])}
function factRow(r,max){
 return h("div",{class:"fact"},
  h("span",{},r.core?h("span",{class:"tag"},"★ Core"):r.injected===0?h("span",{class:"tag"},"New"):null," ",r.fact," ",
   h("button",{class:"link small","data-key":"date-"+r.id,"aria-label":"Change the date, "+day(r.ts),onclick:()=>factDialog(r,"date")},day(r.ts)),waitTag("facts","facts",r.fact)),
  h("span",{role:"img","aria-label":"Importance "+r.importance+" of 5",title:"Importance "+r.importance+" of 5: "+IMPORTANCE[r.importance-1]},"●".repeat(r.importance)+"○".repeat(Math.max(0,5-r.importance))),
  h("span",{},h("span",{class:"usebar","aria-hidden":"true"},h("i",{style:"width:"+(100*given(r))/max+"%"})),h("span",{class:"small muted"},r.injected===undefined?"no use data":"shown "+given(r)+", said "+used(r))),
  h("span",{class:"b-row"},h("button",{"data-key":"edit-"+r.id,onclick:()=>factDialog(r)},"Edit"),h("button",{"data-key":"core-"+r.id,onclick:()=>setCore(r)},r.core?"Unmark core":"Core"),
   h("button",{"data-key":"del-"+r.id,onclick:()=>remove("facts",[r],"Fact moved to Trash.")},"Delete")))}
// one change: done, said with its Undo, and the panel read again
const again={facts:readFacts,exchanges:readTalks,observations:readObs};
async function change(kind,run,said,undo){
 try{await run()}catch(e){toast(failed(e));return}
 toast(said,undo&&(async()=>{await undo();await again[kind]();window.refreshHeader();return false}));
 window.refreshHeader();await again[kind]()}
function setCore(r){
 if(!r.core&&rows("facts").filter(x=>x.core).length>=info().core_max)return toast(info().core_max+" core facts already. Unmark one first.");
 change("facts",()=>api("/api/facts/edit",{id:r.id,core:!r.core,was:r}),r.core?"No longer core.":"Marked core.",()=>api("/api/facts/edit",{id:r.id,core:!!r.core,was:r}))}
// a change says which item it means: numbers are reused, so the row as it was shown goes with it
// records go to the Trash one by one; what could not go is said, and Undo brings back what went
async function remove(kind,list,said){
 const gone=[],not=[];
 for(const r of list){try{gone.push(await api("/api/delete",{kind,id:r.id,was:r}))}catch(e){not.push(e)}}
 const undo=async()=>{for(const g of gone)await api("/api/restore",{trash_id:g.trash_id,was:g.key});await again[kind]();window.refreshHeader();return false};
 toast(!gone.length?failed(not[0]):said+(not.length?" "+plural(not.length,"other")+" could not be deleted: "+not[0].message+".":""),gone.length?undo:null);
 window.refreshHeader();await again[kind]()}

// "Add fact" and "Edit fact" are one dialog. A fact that has not reached G2 keeps today's date: his side cannot set it when it is added.
const today=()=>{const d=new Date();return d.getFullYear()+"-"+String(d.getMonth()+1).padStart(2,"0")+"-"+String(d.getDate()).padStart(2,"0")};
function factDialog(r,focus){
 const d=window.dialogs.modal(r?"Edit fact":"Add a fact");
 const text=h("textarea",{rows:"3","aria-label":"Fact"}),date=h("input",{type:"date","aria-label":"Date"}),imp=h("select",{"aria-label":"Importance"},IMPORTANCE.map((w,i)=>h("option",{value:i+1},(i+1)+" — "+w)));
 text.value=r?r.fact:"";date.value=r?String(r.ts).slice(0,10):today();imp.value=String(r?r.importance:3);date.disabled=!r;
 const err=h("p",{class:"bad",role:"alert"});let busy=false;
 const save=h("button",{class:"primary",onclick:async()=>{
  const fact=text.value.trim();if(!fact){err.textContent="Write the fact first.";return}
  const body={id:r&&r.id,was:r},back={id:r&&r.id,was:r&&{...r,fact:fact.split(/\s+/).join(" ")}};
  if(r){if(fact!==r.fact){body.fact=fact;back.fact=r.fact}
   if(+imp.value!==r.importance){body.importance=+imp.value;back.importance=r.importance}
   if(date.value&&date.value!==String(r.ts).slice(0,10)){body.ts=date.value;back.ts=String(r.ts).slice(0,19)}
   if(Object.keys(body).length===2){d.close();return}}
  if(busy)return;busy=true;
  try{const got=r?await api("/api/facts/edit",body):await api("/api/facts/add",{fact,importance:+imp.value,core:false});d.close();
   toast(r?"Fact saved.":"Fact added.",async()=>{if(r)await api("/api/facts/edit",back);else await api("/api/delete",{kind:"facts",id:got.id,was:{fact:got.fact}});await readFacts();window.refreshHeader();return false});
   window.refreshHeader();await readFacts()}
  catch(e){err.textContent=failed(e);busy=false}}},r?"Save":"Add fact");
 add(d,[h("h3",{},r?"Edit fact":"Add a fact"),h("label",{class:"field"},"Fact",text),h("label",{class:"field"},"Date",date),r?null:h("p",{class:"small muted"},"Today. It can be changed once the fact has been sent to G2."),
  h("label",{class:"field"},"Importance",imp),err,h("div",{class:"dlgfoot"},h("button",{onclick:()=>d.close()},"Cancel"),save)]);
 (focus==="date"?date:text).focus()}

// ---- a list of suggestions in a dialog, each with why; it repaints when the lists behind it are read again, and closes on its own when none are left
function cleanDialog(title,items,row,foot){
 const body=h("div",{class:"col"}),bar=h("div",{class:"dlgfoot"});
 const d=window.dialogs.modal(title,null,()=>{repaintDialog=null});
 repaintDialog=()=>{const list=items();
  redraw(body,list.length?list.map(row):h("p",{},"✓ Nothing left to tidy."));
  redraw(bar,foot?foot(list):null,h("button",{"data-key":"close",onclick:()=>d.close()},"Close"));
  if(!d.contains(document.activeElement))bar.lastChild.focus()};
 add(d,[h("h3",{},title),body,bar]);repaintDialog();(body.querySelector("button")||bar.lastChild).focus()}
const sugRow=(key,head,why,keep,act,actWord)=>h("div",{class:"col sug"},h("b",{},head),h("span",{class:"small muted"},why),
 h("div",{class:"b-row"},h("button",{"data-key":"keep-"+key,onclick:keep},"Keep"),h("button",{"data-key":"act-"+key,onclick:act},actWord)));
const cleanable=()=>D.facts&&!D.facts[2].error&&!D.facts[0].error?suggestions(rows("facts"),D.facts[2],info().core_max,new Set([...stored("g2SuggestIgnore"),...[...stored("g2TidyIgnore")].filter(k=>k.startsWith("date:")).map(k=>"delete:"+k.slice(5))])):[];
function factClean(){
 cleanDialog("Suggested clean-up",cleanable,s=>sugRow(s.fact.id,s.fact.fact,s.why,()=>{remember("g2SuggestIgnore",[s.act+":"+s.fact.id]);drawFacts();repaintDialog()},
  ()=>s.act==="delete"?remove("facts",[s.fact],"Fact moved to Trash."):setCore(s.fact),s.act==="delete"?"Move to Trash":"Make not core"))}

// ---- conversations
const when=ts=>{const d=new Date(String(ts).replace(" ","T"));return isNaN(d)?String(ts):day(String(ts))+", "+(d.getHours()%12||12)+":"+String(d.getMinutes()).padStart(2,"0")+" "+(d.getHours()<12?"AM":"PM")};
const wakes=()=>{const kept=stored("g2KeepExchanges");return rows("talks").filter(r=>likelyFalse(r)&&!kept.has(String(r.id))&&!kept.has(r.id))};
function drawTalks(){
 const P=parts;if(!D.talks)return;
 if(D.talks[0].error){P.talkBar.hidden=true;P.noise.hidden=true;redraw(P.talks,cannot("Conversations",D.talks[0].error));return}
 const all=rows("talks").slice().sort((a,b)=>String(b.ts).localeCompare(String(a.ts))||b.id-a.id),q=filters.talkQ.trim().toLowerCase();
 const list=all.filter(r=>!q||[r.user_text,r.assistant_text,r.actions].join(" ").toLowerCase().includes(q)),n=wakes().length;
 P.talkTitle.textContent="Conversations · "+all.length;P.talkBar.hidden=!all.length;
 P.noise.hidden=!n;P.noise.textContent=plural(n,"possible false wake-up");
 redraw(P.talks,!all.length?h("p",{class:"muted"},"No conversations yet."):list.slice(0,filters.talks).map(talk),
  all.length&&!list.length?h("p",{class:"muted"},"No conversation matches."):null,
  list.length>filters.talks?h("button",{"data-key":"more",onclick:()=>{filters.talks+=PAGE;drawTalks()}},"Show "+Math.min(PAGE,list.length-filters.talks)+" more"):null)}
function talk(r){
 const d=h("details",{open:filters.open===r.id},h("summary",{"data-key":"talk-"+r.id},h("span",{class:"muted"},day(String(r.ts))+" · "),r.user_text||"(nothing)"),
  h("div",{class:"col tight said"},h("p",{},"You: "+(r.user_text||"(nothing)")),h("p",{},"G2: "+(r.assistant_text||"(no reply)")),
   h("p",{class:"small muted"},when(r.ts)+(r.actions?" · "+r.actions:"")),h("div",{},h("button",{"data-key":"tdel-"+r.id,onclick:()=>remove("exchanges",[r],"Conversation moved to Trash.")},"Delete"))));
 d.addEventListener("toggle",()=>{if(d.open)filters.open=r.id;else if(filters.open===r.id)filters.open=null});return d}
function falseWakes(){
 const list=wakes().sort((a,b)=>String(b.ts).localeCompare(String(a.ts))||b.id-a.id),off=new Set(),d=window.dialogs.modal("False wake-ups");
 const go=h("button",{class:"danger",onclick:()=>{const yes=list.filter(r=>!off.has(r.id));d.close();
  window.dialogs.ask("Delete "+plural(yes.length,"conversation")+"?","They go to the Trash, where you can restore them.","Delete "+plural(yes.length,"conversation"),()=>{
   remember("g2KeepExchanges",[...off]);remove("exchanges",yes,plural(yes.length,"conversation")+" moved to Trash.")})}});
 const cancel=h("button",{autofocus:true,onclick:()=>d.close()},"Cancel");
 const count=()=>{const n=list.length-off.size;go.textContent="Delete "+plural(n,"conversation");go.disabled=!n};
 add(d,[h("h3",{},"False wake-ups"),h("p",{class:"small muted"},"One or two filler words, or something G2 could only answer by asking again. Untick any to keep."),
  h("div",{class:"col tight"},list.map(r=>{const box=h("input",{type:"checkbox",checked:true});box.addEventListener("change",()=>{if(box.checked)off.delete(r.id);else off.add(r.id);count()});
   return h("label",{class:"check"},box,h("span",{},h("span",{class:"muted"},when(r.ts)+" · "),"“"+(r.user_text||"")+"” → "+(r.assistant_text||"(no reply)")))})),
  h("div",{class:"dlgfoot"},cancel,go)]);count();cancel.focus()}

// ---- observations
const obsSuggestions=()=>{if(!D.obs||D.obs[1].error)return[];const kept=stored("g2ObsKeep"),by=new Map(rows("obs").map(r=>[r.id,r]));
 return D.obs[1].suggestions.filter(s=>by.has(s.id)&&!kept.has(String(s.id))&&!kept.has(s.id))};
function drawObs(){
 const P=parts;if(!D.obs)return;
 if(D.obs[0].error){P.obsBar.hidden=true;P.obsTidy.hidden=true;redraw(P.obsFoot);redraw(P.obs,cannot("Observations",D.obs[0].error));return}
 const all=rows("obs").slice().sort((a,b)=>String(b.ts).localeCompare(String(a.ts))||b.id-a.id),q=filters.obsQ.trim().toLowerCase(),n=obsSuggestions().length;
 const list=filters.obsAll?all.filter(r=>!q||(r.caption+" "+(r.labels||"")).toLowerCase().includes(q)):all.slice(0,NEWEST);
 P.obsTitle.textContent="Observations · "+all.length;P.obsBar.hidden=!filters.obsAll;
 P.obsTidy.hidden=!n;P.obsTidy.textContent="Suggested clean-up · "+n;
 redraw(P.obs,!all.length?h("p",{class:"muted"},"No observations yet."):h("div",{class:"wide-table"},h("table",{},list.map(r=>h("tr",{},h("td",{class:"muted"},day(String(r.ts))),
   h("td",{},r.caption,r.labels?h("div",{class:"small muted"},"sees: "+r.labels):null,waitTag("obs","observations",r.caption)),
   h("td",{},h("div",{class:"b-row acts"},h("button",{"data-key":"oedit-"+r.id,onclick:()=>obsDialog(r)},"Edit"),h("button",{"data-key":"odel-"+r.id,onclick:()=>remove("observations",[r],"Observation moved to Trash.")},"Delete"))))))),
  all.length&&!list.length?h("p",{class:"muted"},"No observation matches."):null);
 redraw(P.obsFoot,all.length>NEWEST?h("button",{"data-key":"all",onclick:()=>{filters.obsAll=!filters.obsAll;filters.obsQ="";P.obsSearch.value="";drawObs()}},filters.obsAll?"Show newest "+NEWEST:"All "+all.length):null)}
function obsDialog(r){
 const d=window.dialogs.modal("Edit observation"),text=h("textarea",{rows:"3","aria-label":"What G2 saw",autofocus:true}),labels=h("input",{type:"text","aria-label":"Detector labels"}),err=h("p",{class:"bad",role:"alert"});
 text.value=r.caption;labels.value=r.labels||"";
 const save=h("button",{class:"primary",onclick:async()=>{
  const caption=text.value.trim();if(!caption){err.textContent="Write what G2 saw first.";return}
  if(caption===r.caption&&labels.value.trim()===(r.labels||""))return d.close();
  try{await api("/api/observations/edit",{id:r.id,caption,labels:labels.value,was:r})}catch(e){err.textContent=failed(e);return}
  d.close();toast("Observation saved.",async()=>{await api("/api/observations/edit",{id:r.id,caption:r.caption,labels:r.labels||"",was:{...r,caption:caption.split(/\s+/).join(" "),labels:labels.value.trim()}});await readObs();window.refreshHeader();return false});
  window.refreshHeader();await readObs()}},"Save");
 add(d,[h("h3",{},"Edit observation"),h("label",{},"What G2 saw",text),h("label",{},"Detector labels (comma separated)",labels),err,h("div",{class:"dlgfoot"},h("button",{onclick:()=>d.close()},"Cancel"),save)]);
 text.focus()}
function obsClean(){
 cleanDialog("Suggested clean-up",obsSuggestions,s=>sugRow(s.id,day(String((rows("obs").find(r=>r.id===s.id)||{}).ts))+" · "+s.caption,s.why.charAt(0).toUpperCase()+s.why.slice(1).replace(/#(\d+), which is kept/,(x,id)=>"“"+((rows("obs").find(r=>r.id===+id)||{}).caption||"")+"”, which is kept")+".",
   ()=>{remember("g2ObsKeep",[s.id]);drawObs();repaintDialog()},()=>remove("observations",[rows("obs").find(r=>r.id===s.id)],"Observation moved to Trash."),"Delete"),
  list=>list.length?h("button",{class:"danger","data-key":"delall",onclick:()=>window.dialogs.ask("Delete "+plural(list.length,"observation")+"?","They go to the Trash, where you can restore them.","Delete "+plural(list.length,"observation"),()=>remove("observations",list.map(s=>rows("obs").find(r=>r.id===s.id)),plural(list.length,"observation")+" moved to Trash."))},"Delete all "+list.length):null)}

window.memoryView={show,_logic:{suggestions,likelyFalse,order,rare}};
})();
