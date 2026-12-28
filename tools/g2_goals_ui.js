/* The goal views of the review page (inserted into tools/g2_review.py's page at start-up): the list of goals, one goal, all its attempts, and the dialogs for attempts, settings, pins, lessons, the lesson
   review, G2's suggestion and the goal's setup. Every edit is queued on this Mac (/api/goals/edit), shows "Waiting to send" where it was made, can be taken back there, and is applied to G2 later.
   All text goes in through textContent. */
(function(){
const {h,s,add,plural,pct}=window.dom,word=window.words.outcome,ended=window.words.ended;
let D=null,wantKey=null,changedSince=false;
const dialogs=[];                                   // the open dialogs, lowest first: {d, paint, error}
const filters={},openSettings=new Set(),SESSIONS=10;

// ---- the data
const goals=()=>(D&&D.goals)||[];
const goalOf=id=>goals().find(g=>g.id===id);
const shortName=g=>window.bridge.short(g);
const nameOf=id=>shortName(goalOf(id)||{id,title:id});
const pending=()=>(D&&D.pending)||[];
const waitingFor=pred=>pending().filter(pred);
const knobsOf=g=>(g.definition&&g.definition.knobs)||[];
const knobOf=(g,k)=>knobsOf(g).find(x=>x.name===k)||{name:k};
const NAMES={punt_max_in:"Farthest punch distance",nudge_max_in:"Farthest nudge",nudges_before_punt:"Nudges before punching",nudge_step_s:"Nudge step",nudge_gait:"Small-step gait",walk_aim_in:"Walk aim distance",
 punt_align_deg:"Straightness before punching",punch_lunge_s:"Lunge time",punch_hold_s:"Punch hold",lost_looks:"Looks before searching",nudge_proportional:"Nudge timed to the gap",walk_max_fraction:"Longest walk share",
 directed_look:"Directed look",post_punt_watch:"Watch after punting",search_walk:"Walk after a full search",max_seconds:"Attempt time limit",back_up_s:"Back-up time",stuck_punts:"Punts before backing up",
 back_up_budget_s:"Back-up budget",when_vanished:"If the ball vanishes",search_order:"Search order",search_step_deg:"Search turn",scan_turn_deg:"Turn between claw looks",claw_look_pan_deg:"Claw look reach",
 claw_look_lift_deg:"Claw lift while looking",claw_pan_sign:"Claw pan direction",align_pulse_min_s:"Shortest line-up step",align_tries:"Line-up tries",when_misaligned:"If still off line",between_moves:"Wait between moves",
 wall_turn_in:"Start turning at",wall_stop_in:"Stop distance",wall_turn_deg:"Turn angle",leg_margin_in:"Leg margin",near_look_in:"Look closer within",chase_wall_in:"Wall distance while chasing",roam_s:"Roaming time",
 peek_every_s:"Look for new every",fallback_s:"Picture anyway after",relax_s:"Less picky after",standoff_in:"Standoff distance",aim_offset_deg:"Aim offset",pick_undershoot_in:"Pick-up undershoot",
 blind_step_in:"Blind step",dist_tol_in:"Distance tolerance",align_tol_deg:"Aim tolerance"};
const cap=t=>t.charAt(0).toUpperCase()+t.slice(1);
const has=(o,k)=>Object.hasOwn(o||{},k);
const knobName=(g,k)=>{if(has(NAMES,k))return NAMES[k];const l=knobOf(g,k).label;return cap(l?l.replace(/^(a|an|the) | (of|at)$/g,""):String(k).replace(/_/g," "))};
const low=(g,k)=>{const n=knobName(g,k);return n.charAt(0).toLowerCase()+n.slice(1)};      // a setting's name in the middle of a sentence
function knobVal(g,k,v){
 if(v===null||v===undefined||v==="")return"—";
 if(v===true||v==="true"||v==="True")return"on";if(v===false||v==="false"||v==="False")return"off";
 const u=String(knobOf(g,k).unit||"").split(" ")[0],n=typeof v==="number"||/^-?\d+(\.\d+)?$/.test(v);
 return n?v+(u==="deg"?"°":u?" "+u:""):String(v).replace(/_/g," ")}
const atVal=(g,k,v)=>{const t=knobVal(g,k,v);return t==="on"||t==="off"?" "+t:" at "+t};      // "pinned at 3 s", but "pinned off"
const unit=k=>{const u=String(k.unit||"").split(" ")[0];return u==="deg"?"°":u?" "+u:""};
const unread=()=>(D&&D.unread)||[];
const stateLost=()=>unread().includes("G2's suggestions and learned settings");
const pinsLost=()=>unread().includes("your pins and limits");
const unreadNotes=()=>unread().map(x=>h("p",{class:"bad",role:"alert"},x.charAt(0).toUpperCase()+x.slice(1)+" could not be read."));
const newSetup=()=>!D.pulled&&!goals().some(g=>g.attempts.length);
const counted=g=>g.attempts.filter(a=>a.counted).slice().sort((a,b)=>String(a.raw_time||"").localeCompare(String(b.raw_time||"")));
const condOf=c=>[c.attachment,c.floor,c.hw].map(x=>x||"").join("|");
const scopeOf=a=>Object.entries(a.conditions||{}).map(([k,v])=>k+"="+v).join("|");
const scopeWords=v=>!v||v==="all"?"Everywhere":cap(window.conditionWords(Object.fromEntries(v.split("|").map(x=>x.split("=")))))||v;
const attemptKey=a=>[a.session,a.raw_time,a.number].join("|");
const verdictsFor=(g,a)=>a.number?waitingFor(p=>p.op==="verdict"&&p.goal===g.id&&Number(p.number)===a.number&&(p.scope||"all")===(scopeOf(a)||"all")):[];

// ---- editing: everything goes through the queue
function say(msg){const top=dialogs[dialogs.length-1];if(top){top.error=msg;if(!top.fixed)paintOne(top)}else toast(msg)}
async function takeBack(id){try{const r=await api("/api/goals/cancel",{id});D.pending=r.pending;changedSince=true;redraw()}catch(e){say("Not taken back: "+e.message)}}
// the toast's Undo: only what waits is drawn again, so the page keeps its place (false: nothing needs to be read again)
async function undone(id){const r=await api("/api/goals/cancel",{id});if(D)D.pending=r.pending;if(data&&data.pending)data.pending=r.pending;changedSince=true;redraw();
 if(!dialogs.length){changedSince=false;if(tab==="bridge")window.bridge.show();else window.refreshHeader()}return false}
async function queue(op,what){
 try{const r=await api("/api/goals/edit",op);D.pending=r.pending;changedSince=true;redraw();toast("Queued: "+what+" (applies on the next sync)",()=>undone(r.id));return true}
 catch(e){say("Not queued: "+e.message);return false}}
function redraw(){if(tab==="goals"&&loadedIs("goals"))render();else paintDialogs()}
// a waiting edit in plain words: names of goals and settings, not their codes
const SET_WORDS={title:"name",attempts:"attempts per session",minutes:"minutes per session",min_pack_pct:"pack needed (%)",target_successes:"end early after",rest_between_s:"rest between attempts (s)"};
function editWords(p){
 const g=goalOf(p.goal)||{id:p.goal,title:p.goal,attempts:[]},name=p.knob?low(g,p.knob):"",val=v=>knobVal(g,p.knob,v),where=p.scope&&p.scope!=="all"?" ("+scopeWords(p.scope).toLowerCase()+")":"";
 if(p.unusable)return(p.op==="lesson_edit"?"Rewrite a lesson: "+p.text_new:"Delete a lesson")+". Its number was lost, so it cannot be sent. Cancel it and make the change again";
 switch(p.op){
  case"set":return"Change "+[...Object.entries(SET_WORDS).filter(([k])=>p[k]!==undefined&&p[k]!==null).map(([k,t])=>t+" to "+p[k]),...Object.entries(p.controls||{}).map(([k,v])=>"who changes "+low(g,k)+" to "+(has(CONTROL,v)?CONTROL[v]:v)),
    ...(p.start_words?["start phrases to "+p.start_words.join(", ")]:[])].join("; ");
  case"pin":return"Pin "+name+atVal(g,p.knob,p.value)+where;
  case"limit":return"Limit "+name+" to "+p.lo+" to "+val(p.hi)+where;
  case"unpin":return"Remove the pin on "+name+where;
  case"unlimit":return"Remove the limit on "+name+where;
  case"unban":return"Allow "+val(p.value)+" again for "+name+where;
  case"undo":return"Undo what he chose for "+name;
  case"forget":return"Forget what was learned for "+name;
  case"verdict":return"Scored "+p.verdict+(p.note?": "+p.note:"");
  case"confirm":return"Confirm the suggestion for "+name;
  case"cancel":return"Dismiss the suggestion for "+name;
  case"priority":return"Goal order: "+(p.order||[]).map(id=>nameOf(id)).join(", ");
  case"reset":return"Forget what it learned";
  case"lesson_add":return"New lesson: "+p.text_new;
  case"lesson_edit":return"Rewrite lesson #"+p.lesson+": "+p.text_new;
  case"lesson_delete":return"Delete lesson #"+p.lesson}
 return p.text}
// the tag of an edit that waits, with what it is and the way to take it back; `named` adds the goal where the list is not one goal's
const waiting=(rows,named)=>rows.map(p=>{const what=(named&&p.goal&&goalOf(p.goal)?shortName(goalOf(p.goal))+": ":"")+editWords(p);return h("div",{class:"waiting"},p.unusable?null:h("span",{class:"tag"},"Waiting to send"),h("span",{class:"small muted"},what),
 p.unusable?h("span",{class:"small bad"},"Cannot be sent."):p.error?h("span",{class:"small bad"},"Last try failed: "+p.error):null,
 h("button",{"data-key":"tb-"+p.id,"aria-label":(p.unusable?"Cancel: ":"Take back: ")+what,onclick:()=>takeBack(p.id)},p.unusable?"Cancel":"Take back"))});

// ---- dialogs
const inside=(box,key)=>key?[...box.querySelectorAll("[data-key]")].find(x=>x.dataset.key===key):null;
// paint() -> {title, body, foot} or null (close); a fixed dialog (a form) is painted once, so that what was typed stays
function openDialog(paint,opts){
 opts=opts||{};const was=document.activeElement,key=was&&was.dataset?was.dataset.key:null;
 const d=h("dialog",{class:opts.wide?"wide":null}),entry={d,paint,fixed:opts.fixed,error:""};
 d.addEventListener("close",()=>{
  const at=dialogs.indexOf(entry);if(at>=0)dialogs.splice(at,1);d.remove();
  const top=dialogs[dialogs.length-1],back=was&&was.isConnected?was:inside(top?top.d:document,key);if(back)back.focus();
  if(!dialogs.length&&changedSince){changedSince=false;if(tab==="bridge")window.bridge.show();else window.refreshHeader()}});
 document.body.appendChild(d);dialogs.push(entry);
 if(paintOne(entry)===false)return null;
 d.showModal();window.placeToast?.();const first=d.querySelector("[autofocus]")||d.querySelector("input,select,textarea,button");if(first)first.focus();
 return entry}
function paintOne(entry){
 const d=entry.d,had=document.activeElement&&d.contains(document.activeElement)?document.activeElement.dataset.key:null,top=d.scrollTop;
 const got=entry.paint();
 if(!got){if(d.open)d.close();else{dialogs.splice(dialogs.indexOf(entry),1);d.remove()}return false}
 d.setAttribute("aria-label",got.title);d.replaceChildren();
 add(d,[h("h3",{},got.title),entry.error?h("p",{class:"bad",role:"alert"},entry.error):null,got.body,h("div",{class:"dlgfoot"},got.foot||closer())]);
 window.placeToast?.();
 if(d.open){d.scrollTop=top;const b=inside(d,had)||(!d.contains(document.activeElement)&&d.querySelector("button"));if(b)b.focus({preventScroll:true})}
 return true}
const paintDialogs=()=>{for(const e of dialogs.slice())if(!e.fixed)paintOne(e)};
const closeTop=()=>{const top=dialogs[dialogs.length-1];if(top)top.d.close()};
const closer=()=>h("button",{"data-key":"close",onclick:closeTop},"Close");

// a question before something is removed
function confirmDialog(title,text,yes,run){openDialog(()=>({title,body:h("p",{},text),
 foot:[h("button",{autofocus:true,onclick:closeTop},"Cancel"),h("button",{class:"danger",onclick:()=>{closeTop();run()}},yes)]}),{fixed:true})}
// fields: [{key, label, type, value, options, hint, min, max, step}]; submit(values) queues and resolves true when it is taken
function formDialog(title,fields,okText,submit){openDialog(()=>{
 const ins={},err=h("p",{class:"bad",role:"alert",hidden:true});
 const form=h("form",{novalidate:true},fields.map((f,n)=>{let i;
  if(f.type==="select"){i=h("select",{},f.options.map(o=>h("option",{value:o.value!==undefined?o.value:o},o.label!==undefined?o.label:String(o))));i.value=String(f.value)}
  else if(f.type==="textarea"){i=h("textarea",{rows:3});i.value=f.value||""}
  else{i=h("input",{type:f.type||"text",min:f.min,max:f.max,step:f.step});i.value=f.value===undefined||f.value===null?"":f.value}
  if(!n)i.setAttribute("autofocus","");ins[f.key]=i;return[h("label",{},f.label,i),f.hint?h("div",{class:"small muted"},f.hint):null]}),err,
  h("div",{class:"dlgfoot"},h("button",{type:"button",onclick:closeTop},"Cancel"),h("button",{type:"submit",class:"primary"},okText)));
 form.addEventListener("submit",async e=>{e.preventDefault();
  const out={};for(const f of fields){const v=ins[f.key].value;out[f.key]=f.type==="number"?(v===""?null:Number(v)):v}
  const entry=dialogs[dialogs.length-1];entry.error="";err.hidden=true;
  const taken=await submit(out);
  if(taken===true){entry.d.close();return}
  err.textContent=taken||entry.error;err.hidden=!err.textContent});
 return{title,body:form,foot:[]}},{fixed:true})}

// ---- one attempt, and rescoring it
function attemptDialog(goalId,key){openDialog(()=>{
 const g=goalOf(goalId),a=g&&g.attempts.find(x=>attemptKey(x)===key);if(!a)return null;
 const q=verdictsFor(g,a),set=Object.entries(a.settings||{}),note=h("input",{"data-key":"why","aria-label":"Why it was scored wrong (optional)"});
 const sc=scopeOf(a)||undefined,canWrong=a.number&&!a.retracted&&!q.length,canRight=a.number&&a.retracted&&!a.retired&&!q.length;
 const rescore=(verdict,why)=>queue({op:"verdict",goal:g.id,number:a.number,verdict,note:why||undefined,scope:sc},"attempt "+a.time+" was scored "+verdict);
 return{title:shortName(g)+", "+a.time,body:h("div",{class:"col"},
  h("p",{},h("b",{},!a.counted||a.retracted?"– ":a.success?"✓ Succeeded: ":"✕ Did not succeed: ",a.outcome?word(a.outcome):ended(a.ended)||word()),h("br"),a.seconds?"Took "+Math.round(a.seconds)+" s":null,
   a.ended&&a.ended!==a.outcome?[h("br"),"Ended: "+ended(a.ended)]:null),
  a.retracted?h("p",{class:"warn"},"Retracted: it was scored wrong and is not counted."):a.counted?null:h("p",{class:"warn"},"Not counted."),
  a.text?h("p",{class:"muted"},"G2 wrote: "+a.text.replace(/\s*\(confirm by eye.*\)$/,"")):null,
  a.notes?h("p",{class:"muted"},"Note: "+a.notes):null,
  h("div",{class:"muted small"},"Floor and hardware: "+(window.conditionWords(a.conditions)||"not recorded")),
  set.length?h("details",{},h("summary",{"data-key":"used"},"Settings used ("+set.length+")"),h("table",{},set.map(([k,v])=>h("tr",{},h("td",{},knobName(g,k)),h("td",{},knobVal(g,k,v)))))):h("div",{class:"muted small"},"Settings used: not recorded"),
  waiting(q),
  canWrong?h("label",{},"Why (optional)",note):null,
  a.number?null:h("p",{class:"muted small"},"This attempt has no number, so it cannot be scored again.")),
  foot:[h("button",{autofocus:true,"data-key":"close",onclick:closeTop},"Close"),
   canWrong?h("button",{"data-key":"wrong",onclick:()=>rescore("wrong",note.value.trim())},"Scored wrong"):null,
   canRight?h("button",{"data-key":"right",onclick:()=>rescore("right")},"Scored right after all"):null]}})}

// ---- the suggestion
const answersTo=sug=>waitingFor(p=>(p.op==="confirm"||p.op==="cancel")&&p.goal===sug.goal&&p.knob===sug.knob);
function suggestionDialog(goalId,knob){openDialog(()=>{
 const sug=(D.suggestions||[]).find(x=>(!goalId||x.goal===goalId)&&(!knob||x.knob===knob)),g=sug&&goalOf(sug.goal);
 if(!g)return{title:"Suggestion from G2",body:h("p",{},"No suggestion waiting.")};
 const q=answersTo(sug),name=low(g,sug.knob),pin=sug.pin;
 const answer=(op,what)=>queue({op,goal:sug.goal,knob:sug.knob},what).then(ok=>{if(ok)closeTop()});
 return{title:"Suggestion from G2: "+shortName(g).toLowerCase(),body:h("div",{class:"col"},
  sug.new===undefined||sug.new===null?h("p",{},sug.text):h("p",{},"After practising, G2 suggests a ",h("b",{},name+" of "+knobVal(g,sug.knob,sug.new)),sug.old===undefined||sug.old===null?".":" instead of "+knobVal(g,sug.knob,sug.old)+"."),
  sug.because?h("p",{class:"muted"},"Why, in G2's words: “"+cap(sug.because).replace(/\bi\b/g,"I")+"”"):null,
  pin?h("div",{class:"banner",role:"alert"},h("div",{},h("b",{},"⚠ Your pin overrides this."),
   " You pinned "+name+atVal(g,sug.knob,pin.value)+", so confirming should change nothing while the pin is there.")):null,
  waiting(q)),
  foot:q.length?closer():[h("button",{autofocus:true,"data-key":"later",onclick:closeTop},"Decide later"),
   h("button",{"data-key":"dismiss",onclick:()=>answer("cancel","dismiss the suggestion for "+name)},"Dismiss suggestion"),
   h("button",{"data-key":"confirm",onclick:()=>answer("confirm","confirm "+name)},pin?"Confirm anyway":"Confirm")]}})}

// ---- settings, pins and limits
const rowsFor=(g,k)=>(g.override_rows||[]).filter(o=>o.knob===k);
const knobWaiting=(g,k)=>waitingFor(p=>p.goal===g.id&&(p.knob===k||has(p.controls,k)));
const inValues=g=>{const now=Object.assign(Object.create(null),g.settings_now||{});for(const k of g.learned||[])if(k.now!==undefined&&k.now!==null)now[k.setting]=k.now;return now};
const CONTROL={free:"G2 (free)",ask:"You, G2 suggests (ask)",fixed:"You (fixed)"};
function scopes(g){const out=new Set(["all"]);for(const c of g.conditions_seen||[]){const o=JSON.parse(c);if(o.attachment&&o.floor)out.add("attachment="+o.attachment+"|floor="+o.floor);if(o.floor)out.add("floor="+o.floor);if(o.attachment)out.add("attachment="+o.attachment)}
 return [...out].map(v=>({value:v,label:scopeWords(v)}))}
// the goal as one set of learned settings has it (the one G2 would use now, or another picked in Settings to look at); without sets, the goal as it is
const pickedSet={};
const setOf=g=>(g.sets||[]).find(x=>x.key===pickedSet[g.id]&&!x.damaged)||(g.sets||[]).find(x=>x.shown);
const asSet=(g,x)=>x?{...g,learned:x.learned,own_now:x.own_now,pins_now:x.pins_now,settings_now:x.now}:g;
const setCount=g=>(g.sets||[]).length;
const everySet=g=>"on every floor and hardware ("+setCount(g)+" sets), not only the one on screen";
// a pin that holds under the current floor and hardware is the value G2 uses; a pin for other conditions is only named in its tag
const pinNow=(g,k)=>has(g.pins_now,k)?g.pins_now[k]:null;
const pinTag=(g,k,o)=>"Pinned "+knobVal(g,k,o.value)+(!o.scope||o.scope==="all"?"":(o.scope.startsWith("floor=")?" on ":" for ")+scopeWords(o.scope).toLowerCase())+(o.ignored?", outside the allowed range":"");
function pinTags(g,k){const on=pinNow(g,k),pins=rowsFor(g,k).filter(o=>o.kind==="pin");
 return[on&&!on.ignored?h("span",{class:"tag"},"Pinned"):null,pins.filter(o=>!on||o.ignored||(o.scope||"all")!==(on.scope||"all")).map(o=>h("span",{class:"tag"},pinTag(g,k,o)))]}
function withoutPin(g,k){const on=pinNow(g,k);if(!on||!has(g.own_now,k))return null;
 const own=knobVal(g,k,g.own_now[k]);return own===knobVal(g,k,on.value)?null:h("p",{class:"muted small"},"Without your pin, G2 would use "+own+".")}
const scopeField=(g,value)=>({key:"scope",label:"Applies to",type:"select",options:scopes(g),value:value||"all"});
const range=k=>"Allowed: "+k.lo+" to "+k.hi+unit(k);
// why a number cannot be taken for a setting, in words, or nothing (the server checks the same before it queues)
function refuse(k,name,v){
 if(typeof v!=="number"||!Number.isFinite(v))return name+" must be a number.";
 if(k.lo!==null&&k.lo!==undefined&&v<k.lo-1e-9||k.hi!==null&&k.hi!==undefined&&v>k.hi+1e-9)return name+" must be from "+k.lo+" to "+k.hi+unit(k)+".";
 if(k.kind==="int"&&!Number.isInteger(v))return name+" must be a whole number.";
 return""}
function valueField(k,value){
 if(k.kind==="choice")return{key:"value",label:"Value",type:"select",options:k.options.map(o=>({value:o,label:String(o).replace(/_/g," ")})),value:value===undefined||value===null?k.options[0]:value};
 if(k.kind==="bool")return{key:"value",label:"Value",type:"select",options:[{value:"true",label:"on"},{value:"false",label:"off"}],value:String(value)};
 return{key:"value",label:"Value",type:"number",value,min:k.lo,max:k.hi,step:k.step||"any",hint:range(k)}}
function pinForm(g,k){const pin=pinNow(g,k.name)||rowsFor(g,k.name).find(o=>o.kind==="pin"),name=low(g,k.name);
 formDialog("Pin "+name,[valueField(k,pin?pin.value:inValues(g)[k.name]),scopeField(g,pin&&pin.scope)],"Queue pin",v=>{
   const no=k.kind==="float"||k.kind==="int"?refuse(k,knobName(g,k.name),v.value):"";
   return no?Promise.resolve(no):queue({op:"pin",goal:g.id,knob:k.name,value:v.value,scope:v.scope},"pin "+name+atVal(g,k.name,v.value))})}
function limitForm(g,k){const lim=rowsFor(g,k.name).find(o=>o.kind==="limit"),name=low(g,k.name),end=(key,label,value)=>({key,label,type:"number",value,min:k.lo,max:k.hi,step:k.step||"any"});
 formDialog("Limit "+name,[end("lo","Lowest G2 may use",lim?lim.lo:k.lo),{...end("hi","Highest G2 may use",lim?lim.hi:k.hi),hint:range(k)},scopeField(g,lim&&lim.scope)],"Queue limit",
  v=>{const no=refuse(k,"The lowest "+name,v.lo)||refuse(k,"The highest "+name,v.hi)||(v.lo>v.hi?"The lowest "+name+" must not be above the highest.":"");
   return no?Promise.resolve(no):queue({op:"limit",goal:g.id,knob:k.name,lo:v.lo,hi:v.hi,scope:v.scope},"limit "+name)})}

function settingRow(g,k){
 const L=(g.learned||[]).find(x=>x.setting===k.name),rows=rowsFor(g,k.name),pin=rows.find(o=>o.kind==="pin"),lim=rows.find(o=>o.kind==="limit"),q=knobWaiting(g,k.name);
 const id=g.id+"/"+k.name,open=openSettings.has(id),on=pinNow(g,k.name),now=on?on.value:inValues(g)[k.name],name=knobName(g,k.name),mid=low(g,k.name);
 const pc=q.find(p=>has(p.controls,k.name));
 // a setting G2 no longer has: the robot refuses to pin, limit, undo, forget or hand over a setting that is not in the goal's definition, so none of that is offered
 const who=k.gone?null:h("select",{"data-key":"who-"+k.name,"aria-label":"Who changes "+mid},Object.entries(CONTROL).map(([v,t])=>h("option",{value:v},on&&!on.ignored?"Without the pin: "+t:t)));
 if(who){who.value=pc?pc.controls[k.name]:k.control;
  who.addEventListener("change",()=>queue({op:"set",goal:g.id,controls:{[k.name]:who.value}},mid+" is changed by "+CONTROL[who.value]))}
 const head=h("div",{class:"setting"},h("button",{class:"grow","data-key":"set-"+k.name,"aria-expanded":String(open),onclick:()=>{if(open)openSettings.delete(id);else openSettings.add(id);paintDialogs()}},
   h("span",{},(open?"▾ ":"▸ ")+(L&&L.focus?"★ ":"")+name),h("span",{class:"muted"},knobVal(g,k.name,now)),
   pinTags(g,k.name),lim?h("span",{class:"tag"},"Limit "+lim.lo+" to "+knobVal(g,k.name,lim.hi)):null),who);
 if(!open)return h("div",{},head,waiting(q));
 const tries=L?L.tried:[];
 return h("div",{class:"opened"},head,waiting(q),
  withoutPin(g,k.name),
  tries.length?tries.map(t=>h("div",{class:"hbar tried"},h("span",{},knobVal(g,k.name,t.value)),h("span",{class:"t","aria-hidden":"true"},h("span",{class:"f",style:"width:"+(t.tries?100*t.good/t.tries:0)+"%"})),h("span",{class:"small"},t.good+" of "+t.tries+" succeeded"))):k.gone?null:h("p",{class:"muted small"},stateLost()?"What he tried could not be read.":"Not tried yet."),
  k.gone?h("p",{class:"muted small"},"G2 no longer has this setting, so it cannot be pinned, limited, undone or forgotten. “Forget what it learned” in Goal setup still clears it."):[
  h("div",{class:"b-row"},h("button",{"data-key":"pin-"+k.name,onclick:()=>pinForm(g,k)},pin?"Change pin":"Pin"),
   k.kind==="float"||k.kind==="int"?h("button",{"data-key":"lim-"+k.name,onclick:()=>limitForm(g,k)},lim?"Change limit":"Limit"):null),
  tries.length?h("div",{class:"b-row apart"},h("button",{"data-key":"undo-"+k.name,onclick:()=>confirmDialog("Undo what he chose",setCount(g)>1?"Ban the value G2 settled on for “"+mid+"” in every set? This covers every floor and hardware ("+setCount(g)+" sets), not only the one on screen. In each set he goes back to the next best, and a banned value is not used on any of them.":"Ban the value G2 settled on for “"+mid+"” and go back to the next best?","Undo it",()=>queue({op:"undo",goal:g.id,knob:k.name},"undo the learned value of "+mid))},"Undo what he chose"),
   h("button",{class:"danger","data-key":"forget-"+k.name,onclick:()=>confirmDialog("Forget "+mid,setCount(g)>1?"Forget everything G2 learned about “"+mid+"” "+everySet(g)+"? It goes back to your value.":"Forget everything G2 learned about “"+mid+"” ("+plural(tries.length,"value")+" tried)? It goes back to your value.","Forget",()=>queue({op:"forget",goal:g.id,knob:k.name},"forget what was learned for "+mid))},"Forget")):null])}
// which set the settings are from, and the way to look at the others
function setPicker(goal,x){
 if(!x)return goal.set_note?h("p",{class:"bad",role:"alert"},goal.set_note):null;
 const sel=setCount(goal)>1?h("select",{"data-key":"learnset","aria-label":"Show what was learned on"},goal.sets.map(o=>h("option",{value:o.key,disabled:o.damaged||null},cap(o.words)+(o.damaged?" (could not be read)":o.shown&&!goal.set_note?" (latest session)":"")))):null;
 if(sel){sel.value=x.key;sel.addEventListener("change",()=>{pickedSet[goal.id]=sel.value;paintDialogs()})}
 return h("div",{class:"col"},h("div",{class:"b-row between"},h("b",{},"Learned on "+x.words),sel),
  x.shown?goal.set_note?h("p",{class:"warn"},goal.set_note):null:h("p",{class:"muted small"},"You are looking at another set. A pin or limit applies where it says, and undo and forget cover every set."))}
function settingsDialog(goalId){delete pickedSet[goalId];openDialog(()=>{
 const goal=goalOf(goalId);if(!goal)return null;
 const x=setOf(goal),g=asSet(goal,x);
 const focus=k=>(g.learned||[]).some(x=>x.setting===k.name&&x.focus),first=k=>focus(k)||rowsFor(g,k.name).length>0||knobWaiting(g,k.name).length>0;
 const all=knobsOf(g).slice();
 if(all.length)for(const x of g.learned||[])if(x.focus&&!all.some(k=>k.name===x.setting))all.push({name:x.setting,gone:true});
 const top=all.filter(first).sort((a,b)=>focus(b)-focus(a)||knobName(g,a.name).localeCompare(knobName(g,b.name))),rest=all.filter(k=>!first(k)).sort((a,b)=>knobName(g,a.name).localeCompare(knobName(g,b.name)));
 const more=openSettings.has(g.id+"/*other"),det=h("details",{open:more},h("summary",{"data-key":"other"},"Other settings ("+rest.length+")"),rest.map(k=>settingRow(g,k)));
 det.addEventListener("toggle",()=>{if(det.open)openSettings.add(g.id+"/*other");else openSettings.delete(g.id+"/*other")});
 return{title:"Settings, "+shortName(g),body:h("div",{class:"col"},unreadNotes(),setPicker(goal,x),h("h4",{},"Working on and pinned"),top.length?top.map(k=>settingRow(g,k)):h("p",{class:"muted"},"None."),rest.length?det:null)}},{wide:true})}

const OVERRIDE={pin:["unpin","the pin on","Remove"],limit:["unlimit","the limit on","Remove"],banned:["unban","","Allow again"]};
function pinsDialog(goalId){openDialog(()=>{
 const g=goalOf(goalId);if(!g)return null;
 const rows=(g.override_rows||[]).map(o=>{
  const [op,what,label]=OVERRIDE[o.kind],name=knobName(g,o.knob),mid=low(g,o.knob),gone=knobsOf(g).length&&!knobsOf(g).some(k=>k.name===o.knob),q=waitingFor(p=>p.goal===g.id&&p.knob===o.knob&&(p.scope||"all")===(o.scope||"all")&&["pin","unpin","limit","unlimit","unban"].includes(p.op)&&(o.kind==="pin"?/pin$/.test(p.op):o.kind==="limit"?/limit$/.test(p.op):p.op==="unban"&&String(p.value)===String(o.value)));
  const says=o.kind==="pin"?"Pinned"+atVal(g,o.knob,o.value)+(o.ignored?" (outside the allowed range, so G2 ignores it)":""):o.kind==="limit"?"Kept between "+o.lo+" and "+knobVal(g,o.knob,o.hi):"Will not use "+knobVal(g,o.knob,o.value);
  const run=()=>queue({op,goal:g.id,knob:o.knob,value:o.kind==="banned"?o.value:undefined,scope:o.scope},label.toLowerCase()+" "+mid);
  return h("tr",{},h("td",{},name),h("td",{},says,waiting(q)),h("td",{},scopeWords(o.scope)),h("td",{},gone?h("span",{class:"muted small"},"G2 no longer has this setting."):q.length?null:h("button",{"data-key":"rm-"+o.kind+"-"+o.knob+"-"+o.scope+"-"+(o.value??""),"aria-label":label+": "+mid,
    onclick:()=>o.kind==="banned"?run():confirmDialog("Remove "+what+" "+mid,"Remove "+what+" "+mid+" ("+says.toLowerCase()+", "+scopeWords(o.scope).toLowerCase()+")?","Remove",run)},label)))});
 const fresh=waitingFor(p=>p.goal===g.id&&(p.op==="pin"||p.op==="limit")&&!(g.override_rows||[]).some(o=>o.knob===p.knob&&o.kind===p.op&&(o.scope||"all")===(p.scope||"all")));
 return{title:"Your pins and limits, "+shortName(g),body:h("div",{class:"col"},unreadNotes(),rows.length?h("table",{},h("tr",{},["Setting","What you chose","Applies to",""].map(t=>h("th",{},t))),rows):pinsLost()?null:h("p",{class:"muted"},"No pins or limits."),waiting(fresh))}},{wide:true})}

// ---- lessons
const lessonWaiting=id=>waitingFor(p=>(p.op==="lesson_edit"||p.op==="lesson_delete")&&p.lesson===id);
const lostLessons=()=>waitingFor(p=>p.unusable);
const titled=(g,text)=>text.startsWith(g.title+":")?text:g.title+": "+text;
const deleteLesson=id=>confirmDialog("Delete lesson #"+id,"Delete lesson #"+id+"? It moves to the review Trash on G2, so it can be put back.","Delete",()=>queue({op:"lesson_delete",lesson:id},"delete lesson #"+id));
function lessonsDialog(goalId){const box={q:""};openDialog(()=>{
 const g=goalOf(goalId);if(!g)return null;
 const added=waitingFor(p=>p.op==="lesson_add"&&String(p.text_new).startsWith(g.title+":"));
 const list=h("div",{class:"col"});
 const paint=()=>{const q=box.q.trim().toLowerCase(),rows=g.lessons.filter(l=>!q||l.text.toLowerCase().includes(q));
  list.replaceChildren();add(list,[rows.length?rows.map(l=>{const w=lessonWaiting(l.id);return h("div",{class:"lesson"},
    h("div",{class:"grow"},h("div",{},l.text),h("div",{class:"muted small"},"#"+l.id+" · "+l.time),l.flag?h("div",{class:"bad small"},"Flagged: "+l.flag):null,waiting(w)),
    w.length?null:h("div",{class:"b-row"},h("button",{"data-key":"le-"+l.id,"aria-label":"Edit lesson #"+l.id,onclick:()=>formDialog("Edit lesson #"+l.id,[{key:"text",label:"What G2 should remember",type:"textarea",value:l.text}],"Queue edit",
       v=>v.text.trim()?queue({op:"lesson_edit",lesson:l.id,text:titled(g,v.text.trim())},"rewrite lesson #"+l.id):Promise.resolve("Write the lesson first."))},"Edit"),
      h("button",{class:"danger","data-key":"ld-"+l.id,"aria-label":"Delete lesson #"+l.id,onclick:()=>deleteLesson(l.id)},"Delete")))}):h("p",{class:"muted"},g.lessons.length?"No lesson matches.":"No lessons saved yet.")])};
 const filter=h("input",{type:"search","data-key":"lfilter",placeholder:"Filter lessons","aria-label":"Filter lessons"});filter.value=box.q;filter.addEventListener("input",()=>{box.q=filter.value;paint()});
 paint();
 return{title:"What G2 learned, "+shortName(g),body:h("div",{class:"col"},
  h("div",{class:"b-row"},h("button",{"data-key":"ladd",onclick:()=>formDialog("Add a lesson",[{key:"text",label:"What G2 should remember",type:"textarea",hint:"Write it the way the saved ones read. A note naming a date or time is refused."}],"Queue lesson",
    v=>v.text.trim()?queue({op:"lesson_add",text:titled(g,v.text.trim())},"a new lesson"):Promise.resolve("Write the lesson first."))},"Add a lesson")),
  g.lessons.length>5?filter:null,waiting(added),waiting(lostLessons()),list)}},{wide:true})}

function reviewRows(g){const ids=g?new Set(g.lessons.map(l=>l.id)):null,kept=window.lessonKeeps.all();
 const rows=(D.lesson_review||[]).filter(r=>!ids||ids.has(r.id));
 const queued=r=>lessonWaiting(r.id).some(p=>p.op==="lesson_delete");
 return{rows,del:rows.filter(r=>r.verdict==="delete"&&!kept.has(r.id)),open:rows.filter(r=>r.verdict==="delete"&&!kept.has(r.id)&&!queued(r)),keep:rows.filter(r=>r.verdict==="keep"),unsure:rows.filter(r=>r.verdict==="unsure")}}
function reviewDialog(goalId){const folds={};openDialog(()=>{
 const g=goalId?goalOf(goalId):null;if(goalId&&!g)return null;
 const r=reviewRows(g);
 const item=(x,keep)=>{const w=lessonWaiting(x.id);return h("div",{class:"lesson"},h("div",{class:"grow"},h("div",{},x.text),h("div",{class:"muted small"},"#"+x.id+" · "+x.goal+" · "+x.why),waiting(w)),
   w.length?null:h("div",{class:"b-row"},keep?h("button",{"data-key":"keep-"+x.id,"aria-label":"Keep lesson #"+x.id,onclick:()=>{window.lessonKeeps.add(x.id);changedSince=true;redraw()}},"Keep"):null,
    h("button",{class:"danger","data-key":"rd-"+x.id,"aria-label":"Delete lesson #"+x.id,onclick:()=>deleteLesson(x.id)},"Delete")))};
 const fold=(name,title,rows)=>{const d=h("details",{open:!!folds[name]},h("summary",{"data-key":"fold-"+name},title+" ("+rows.length+")"),rows.map(x=>item(x,false)));d.addEventListener("toggle",()=>{folds[name]=d.open});return d};
 const all=()=>confirmDialog("Delete "+plural(r.open.length,"lesson"),"Delete the "+plural(r.open.length,"lesson")+" the data does not support? They move to the review Trash on G2 at the next sync.","Delete "+r.open.length,async()=>{
   for(const x of r.open)if(!await queue({op:"lesson_delete",lesson:x.id},"delete lesson #"+x.id))break});
 return{title:"Lesson review"+(g?", "+shortName(g):""),body:h("div",{class:"col"},
  h("p",{class:"muted small"},"Each lesson was written after only a few attempts. Here it is judged again on every attempt on record now, for the same setting, floor and hardware."),
  h("h4",{},"To delete ("+r.open.length+")"),r.del.length?r.del.map(x=>item(x,true)):h("p",{class:"muted"},"Nothing to delete."),
  r.open.length>1?h("div",{class:"b-row"},h("button",{class:"danger","data-key":"delall",onclick:all},"Delete all "+r.open.length+" unsupported")):null,
  waiting(lostLessons()),fold("keep","Supported",r.keep),fold("unsure","Unsure",r.unsure))}},{wide:true})}

// ---- goal setup
const setWaiting=g=>Object.assign({},...waitingFor(p=>p.op==="set"&&p.goal===g.id).map(p=>Object.fromEntries(["title","attempts","minutes","min_pack_pct","target_successes","rest_between_s","start_words"].filter(k=>p[k]!==undefined&&p[k]!==null).map(k=>[k,p[k]]))));
const NUMBERS={attempts:["Attempts per session",1,100,true],minutes:["The time limit",.5,240,false],min_pack_pct:["The pack needed",0,100,true],
 target_successes:["End early after",0,100,true],rest_between_s:["The rest between attempts",0,600,false]};
function editGoal(g){const df={...g.definition,title:g.definition.title||g.title,...setWaiting(g)},words=(df.start_words||[]).join("\n");
 const num=(key,label,min,max,step,value)=>({key,label,type:"number",value:value===undefined?df[key]:value,min,max,step});
 formDialog("Edit "+shortName(g),[{key:"title",label:"Name",value:df.title},num("attempts","Attempts per session",1,100,1),num("minutes","Time limit per session (minutes)",.5,240,"any"),num("min_pack_pct","Pack needed to start an attempt (%)",0,100,1),
  num("target_successes","End early after this many successes (0 = use every attempt)",0,100,1,df.target_successes||0),num("rest_between_s","Rest between attempts (seconds)",0,600,"any"),
  {key:"start_words",label:"Start phrases (one per line, said after “G2,”)",type:"textarea",value:words}],"Queue changes",v=>{
   const op={op:"set",goal:g.id};
   for(const k of ["title","attempts","minutes","min_pack_pct","target_successes","rest_between_s"]){
    const was=k==="target_successes"?df[k]||0:df[k];
    if(String(v[k]===null?"":v[k])===String(was===undefined||was===null?"":was))continue;           // an unchanged value is not checked: a standing goal has 0 attempts
    if(has(NUMBERS,k)){const [label,min,max,whole]=NUMBERS[k],kind=whole?"int":"float",no=refuse({lo:min,hi:max,kind},label,v[k]);if(no)return Promise.resolve(no)}
    if(v[k]!=="")op[k]=v[k]}
   if(v.start_words.trim()!==words.trim())op.start_words=v.start_words.split("\n").map(x=>x.trim()).filter(Boolean);
   return Object.keys(op).length===2?Promise.resolve("Nothing changed."):queue(op,"change "+shortName(g))})}
function setupDialog(goalId){openDialog(()=>{
 const g=goalOf(goalId);if(!g)return null;
 const df=g.definition||{},show=(v,unit)=>v===undefined||v===null?"—":v+(unit||"");
 const rows=[["Attempts per session",show(df.attempts)],["Time limit",show(df.minutes," min")],["Starts only above",show(df.min_pack_pct,"% pack")],["Ends early after",df.target_successes?df.target_successes+" successes":"never (uses every attempt)"],
  ["Rest between attempts",show(df.rest_between_s," s")],["Start phrases",(df.start_words||[]).map(w=>"G2, "+w).join(" · ")||"(none)"]];
 const queued=waitingFor(p=>p.op==="priority").slice(-1)[0],order=(queued&&queued.order)||D.priority||[],resets=waitingFor(p=>p.op==="reset"&&p.goal===g.id);
 const move=(i,by)=>{const a=[...order];[a[i+by],a[i]]=[a[i],a[i+by]];queue({op:"priority",order:a},"goal order")};
 return{title:"Goal setup, "+shortName(g),body:h("div",{class:"col"},
  g.kind==="standing"?h("p",{class:"muted small"},"A standing goal has no start or end: every encounter in any activity counts as an attempt."):null,
  g.definition&&g.definition.id?[h("table",{},rows.map(([a,b])=>h("tr",{},h("td",{},a),h("td",{},b)))),h("div",{class:"b-row"},h("button",{"data-key":"edit",onclick:()=>editGoal(g)},"Edit goal")),
   waiting(waitingFor(p=>p.op==="set"&&p.goal===g.id))]:h("p",{class:"muted"},"This goal's definition could not be read."),
  order.length>1?[h("h4",{},"Goal order (highest first)"),h("ol",{},order.map((id,i)=>h("li",{},h("span",{class:"grow"},nameOf(id)),
    h("button",{"data-key":"up-"+id,"aria-label":"Move "+nameOf(id)+" up",disabled:i===0,onclick:()=>move(i,-1)},"↑"),h("button",{"data-key":"down-"+id,"aria-label":"Move "+nameOf(id)+" down",disabled:i===order.length-1,onclick:()=>move(i,1)},"↓")))),
   waiting(waitingFor(p=>p.op==="priority"))]:null,
  h("div",{class:"apart col"},h("p",{class:"muted small"},"The journal of attempts is kept; what it learned starts again."),
   resets.length?waiting(resets):h("div",{},h("button",{class:"danger","data-key":"reset",onclick:()=>confirmDialog("Forget what it learned","Forget everything “"+g.title+"” learned ("+(setCount(g)>1?"every floor and hardware, "+setCount(g)+" sets":plural((g.learned||[]).length,"setting")+" tried")+")? The attempt journal is kept; its learned values start again.","Forget",()=>queue({op:"reset",goal:g.id},"forget what "+g.title+" learned"))},"Forget what it learned"))))}})}

// ---- the list of goals
// "2026-12-25 12:04 AM EST" -> "Copied from G2 Dec 25, 12:04 AM"
function copiedAt(t){const m=/^(\d{4}-\d\d-\d\d) (\d{1,2}:\d\d [AP]M)/.exec(t||"");return m?"Copied from G2 "+window.dom.day(m[1])+", "+m[2]:t?"Copied from G2 "+t:"Goal data never copied from G2"}
function staleNote(){const age=D.pulled_age_h;
 return[unreadNotes(),!newSetup()&&(age===null||age>24)?h("div",{class:"banner"},age===null?"This copy has no date, so it may be old.":"This copy is "+Math.round(age)+" hours old; what you see may not match G2. It is refreshed when G2 is reachable."):null,
  D.memory&&D.memory.oom_kills?h("div",{class:"banner",role:"alert"},"⚠ G2 ran out of memory ("+plural(D.memory.oom_kills,"time")+")."):null]}
const fold=(key,title,rows)=>{const d=h("details",{class:"panel",open:!!filters[key]},h("summary",{"data-key":key},title),rows);d.addEventListener("toggle",()=>{filters[key]=d.open});return d};
function listView(){
 const r=reviewRows(null),notes=(D.curation||"").split("\n").filter(x=>x.startsWith("- ")),all=pending(),other=D.other_lessons||[],hist=D.edit_history||[];
 return h("div",{class:"col"},h("div",{},h("h1",{class:"areatitle t-goals"},window.areaIcon?window.areaIcon("goals"):null,"Goals"),h("div",{class:"muted small"},newSetup()?"No goal data copied from G2 yet.":copiedAt(D.pulled))),staleNote(),
  goals().length?h("div",{class:"dials goal-list"},goals().map(g=>window.bridge.dial({...g.numbers,title:shortName(g)},"g-"+g.id,()=>go("goals",{goal:g.id})))):newSetup()?null:h("p",{class:"muted"},"No goals."),
  r.rows.length?h("div",{class:"b-row"},h("button",{"data-key":"review",onclick:()=>reviewDialog()},r.open.length?"Lesson review · "+r.open.length+" to delete":"Lesson review")):null,
  all.length?fold("queued","Waiting to send ("+all.length+")",waiting(all,true)):null,
  notes.length?fold("notes","Curation notes ("+notes.length+")",notes.map(x=>h("div",{class:"small muted"},x.slice(2)))):null,
  other.length?fold("other","Other lessons ("+other.length+")",other.map(l=>h("div",{class:"small muted lesson"},"#"+l.id+" · "+l.time+": "+l.text))):null,
  hist.length?fold("sent","Edits sent to G2 ("+hist.length+")",hist.map(x=>h("div",{class:"small muted"},x.time+" · "+(x.ok?"done":"FAILED")+" · "+x.text+(x.ok?"":" — "+x.answer)))):null)}

// ---- one goal
const squares=(list,mini)=>h("div",{class:"squares",role:"img","aria-label":list.filter(a=>a.success).length+" of "+list.length+" succeeded, oldest first"},list.map(a=>h("span",{class:"sq"+(a.success?" ok":"")+(mini?" mini":""),"aria-hidden":"true"},a.success?"✓":"✕")));
function changeOf(n){const t=n.trend;return !t?null:{cls:t.points>0?"good":t.points<0?"bad":"muted",text:t.points===0?"= No change":(t.points>0?"▲ Up ":"▼ Down ")+Math.abs(t.points)+" points"}}
function leadPanel(g,a){
 const n=g.numbers,c=changeOf(n),box=h("section",{class:"panel"});
 if(!c)add(box,[h("h2",{},"No trend yet"),h("p",{class:"big"},n.counted?n.good+" of "+n.counted+" succeeded":"No counted attempts yet"),
  n.counted?h("p",{},"Too few attempts for a trend: "+n.counted+" counted, and two sets of 50 are needed."):null,
  n.counted?[squares(a,n.counted>20),h("p",{class:"muted small"},"Every counted attempt, oldest first.")]:null]);
 else add(box,[h("h2",{},"Last 50 attempts against the 50 before"),h("div",{class:"big change "+c.cls},c.text),
  h("div",{},[["Previous 50",n.prev50[0],"var(--muted)"],["Last 50",n.last50[0],"var(--accent)"]].map(([t,v,col])=>h("div",{class:"hbar against"},h("span",{},t),h("span",{class:"t","aria-hidden":"true"},h("span",{class:"f",style:"width:"+2*v+"%;background:"+col})),h("b",{},v+" of 50"))))]);
 if(n.counted){const k=n.prev10[1];
  add(box,[h("div",{class:"b-row last10"},h("b",{},"Last 10: "+n.last10[0]+" of "+n.last10[1]),squares(a.slice(-10))),
   h("p",{class:"muted small"},(k>=10&&n.counted>=20?"10 before: "+n.prev10[0]+" of "+k+" · ":k?"The "+k+" before: "+n.prev10[0]+" of "+k+" · ":"")+"all time: "+n.good+" of "+n.counted+" ("+pct(n.good,n.counted)+"%)")])}
 return box}
function chartPanel(g){
 if(g.numbers.counted<100)return null;
 const series=window.goalSeries(g.attempts),newest=counted(g).slice(-1)[0];
 // the chart is drawn again when its box changes width; only the drawing is replaced
 const chart=h("div",{class:"chartbox"}),marks=h("p",{class:"muted small"},"Dashed lines show changes: "+series.changes.map(x=>x.day+" "+x.words).join(" · ")+".");
 let wide=0;
 const draw=to=>{const W=Math.round(Math.max(300,Math.min(520,to||520)));if(W===wide)return;wide=W;const svg=window.goalChart(series,W);chart.replaceChildren(svg);marks.hidden=!svg.unlabeled};
 draw();if(window.ResizeObserver)new ResizeObserver(()=>draw(chart.clientWidth)).observe(chart);
 return h("section",{class:"panel"},h("h2",{},"All "+series.n+" counted attempts"),
  h("p",{class:"muted small"},"Oldest to newest, spaced by attempt, not by day. Line: share of the previous 50 that succeeded (dashed while there are fewer). Ticks: each attempt, high means it succeeded."),
  chart,
  h("p",{class:"muted small"},"Now: "+(window.conditionWords(newest.conditions)||"conditions not recorded")+"."),
  marks)}
function failPanel(g){
 const n=g.numbers,box=h("section",{class:"panel"});if(!n.counted)return add(box,[h("h2",{},"Why attempts failed"),h("p",{class:"muted"},"Nothing counted yet.")]);
 const key="all-"+g.id,all=!!filters[key]||n.counted<=50,rows=all?n.fails_all:n.fails50,max=Math.max(1,...rows.map(r=>r[1]));
 return add(box,[h("div",{class:"b-row between"},h("h2",{},"Why attempts failed, "+(all?"all time":"last 50")),
   n.counted>50?h("button",{"data-key":"failspan",onclick:()=>{filters[key]=!filters[key];render()}},all?"Show last 50":"Show all time"):null),
  rows.length?rows.map(([k,v])=>h("div",{class:"hbar why"},h("span",{},word(k)),h("span",{class:"t","aria-hidden":"true"},h("span",{class:"f",style:"width:"+100*v/max+"%"})),h("b",{},v))):h("p",{class:"muted"},"No failures.")])}
function tunePanel(g){
 const focus=(g.learned||[]).filter(k=>k.focus),ovr=g.override_rows||[],set=new Set(ovr.filter(o=>o.kind!=="banned").map(o=>o.knob)).size,banned=ovr.length-ovr.filter(o=>o.kind!=="banned").length;
 const queued=waitingFor(p=>p.goal===g.id&&(p.op==="pin"||p.op==="limit")).length,r=reviewRows(g),knobs=knobsOf(g).length;
 return h("section",{class:"panel col"},h("h2",{},"Settings"),
  g.set_note?h("div",{class:"warn small"},g.set_note):null,
  focus.length?h("div",{},"G2 is working on: ",focus.map((k,i)=>{const on=pinNow(g,k.setting);return[i?", ":null,h("b",{},knobName(g,k.setting)+" ("+knobVal(g,k.setting,on?on.value:k.now)+")"),pinTags(g,k.setting)]})):
   stateLost()||(g.sets||[]).some(x=>x.damaged)&&!setOf(g)?null:h("div",{class:"muted"},"G2 is not working on a setting right now."),
  set||banned||queued?h("div",{},h("button",{"data-key":"pins",onclick:()=>pinsDialog(g.id)},set?"You pinned or limited "+plural(set,"setting"):banned?"Values you turned down ("+banned+")":"Pins and limits waiting")):pinsLost()?null:h("div",{class:"muted"},"No pins or limits."),
  h("div",{class:"b-row"},knobs?h("button",{"data-key":"settings",onclick:()=>settingsDialog(g.id)},"All "+knobs+" settings"):null,
   h("button",{"data-key":"lessons",onclick:()=>lessonsDialog(g.id)},"What G2 learned ("+g.lessons.length+")"),
   r.rows.length?h("button",{"data-key":"review",onclick:()=>reviewDialog(g.id)},r.open.length?plural(r.open.length,"lesson")+" to review":"Lesson review"):null))}
const resultWords=a=>a.outcome?word(a.outcome):ended(a.ended)||word();
function attemptRow(g,a){
 const q=verdictsFor(g,a);
 return h("div",{},h("button",{class:"attempt"+(a.retracted?" gone":""),"data-key":"att-"+attemptKey(a),onclick:()=>attemptDialog(g.id,attemptKey(a))},
  h("span",{class:"sq"+(a.success&&a.counted?" ok":"")+(a.counted?"":" none"),role:"img","aria-label":!a.counted?"not counted":a.success?"succeeded":"did not succeed"},!a.counted?"–":a.success?"✓":"✕"),
  h("span",{class:"muted"},a.time),h("span",{},resultWords(a),a.retracted?h("span",{class:"tag"},"Retracted"):a.counted?null:h("span",{class:"tag"},"Not counted"))),waiting(q))}
function goalView(g){
 const a=counted(g),newest=g.attempts[0],n=g.numbers;
 const sugs=(D.suggestions||[]).filter(x=>x.goal===g.id);
 const mine=waitingFor(p=>p.op==="reset"&&p.goal===g.id||p.op==="set"&&p.goal===g.id);
 const chart=chartPanel(g),lead=leadPanel(g,a);
 return h("div",{class:"col"},
  h("div",{class:"b-row between"},h("div",{},h("h1",{class:"areatitle t-goals"},window.areaIcon?window.areaIcon("goals"):null,shortName(g)),h("div",{class:"muted small"},!newest?"No attempts yet":window.conditionWords(newest.conditions)?"Current conditions: "+window.conditionWords(newest.conditions):"Floor and hardware not recorded",g.kind==="standing"?" · always on":"")),
   h("button",{"data-key":"setup",onclick:()=>setupDialog(g.id)},"Goal setup")),
  staleNote(),
  sugs.map(x=>{const q=answersTo(x),name=low(g,x.knob);return h("div",{class:"banner"},h("div",{class:"grow"},
     h("b",{},x.new===undefined||x.new===null?"G2 suggests a change to "+name+".":"G2 suggests: "+name+" "+knobVal(g,x.knob,x.new)+(x.old===undefined||x.old===null?"":" instead of "+knobVal(g,x.knob,x.old))+"."),
     x.pin?" ⚠ You pinned it"+atVal(g,x.knob,x.pin.value)+".":null,waiting(q)),
    q.length?null:h("button",{class:"primary","data-key":"sugg-"+x.knob,onclick:()=>suggestionDialog(g.id,x.knob)},"Review suggestion"))}),
  waiting(mine),
  h("div",{class:chart?"goalgrid":"col"},lead,chart),
  h("div",{class:"goalgrid"},failPanel(g),tunePanel(g)),
  h("section",{class:"panel"},h("div",{class:"b-row between"},h("h2",{},"Recent attempts"),g.attempts.length?h("button",{"data-key":"all",onclick:()=>go("goals",{goal:g.id,all:true})},"All "+g.attempts.length+" attempts"):null),
   g.attempts.length?g.attempts.slice(0,10).map(x=>attemptRow(g,x)):h("p",{class:"muted"},"No attempts yet.")))}

// ---- all attempts of a goal, by session
const RESULTS=[["all","All",()=>true],["good","Succeeded",a=>a.counted&&a.success],["bad","Did not succeed",a=>a.counted&&!a.success],["uncounted","Not counted",a=>!a.counted]];
const conditionsOf=g=>[...new Map(g.attempts.map(a=>[condOf(a.conditions||{}),window.conditionWords(a.conditions)||"Not recorded"]))];
// the attempts that pass the filters, grouped by session, the newest session first
function sessionsOf(g,f){
 const result=RESULTS.find(r=>r[0]===f.result)[2],q=f.q.trim().toLowerCase(),out=new Map(),every=new Map();
 for(const a of g.attempts){const k=a.session;if(!every.has(k))every.set(k,[]);every.get(k).push(a);
  if(!result(a)||f.cond!=="all"&&condOf(a.conditions||{})!==f.cond)continue;
  if(q&&![a.time,resultWords(a),a.text,a.notes,window.conditionWords(a.conditions),...Object.entries(a.settings||{}).map(([n,v])=>knobName(g,n)+" "+knobVal(g,n,v))].join(" ").toLowerCase().includes(q))continue;
  if(!out.has(k))out.set(k,[]);out.get(k).push(a)}
 return [...out].map(([id,rows])=>({id,rows,all:every.get(id),end:(g.sessions||[]).find(x=>x.session===id)})).sort((a,b)=>String(b.all[0].raw_time||"").localeCompare(String(a.all[0].raw_time||"")))}
function sessionHead(x){
 const n=x.all.filter(a=>a.counted),e=x.end;
 return[e?e.time:x.all[0].time,n.length?n.filter(a=>a.success).length+" of "+n.length+" succeeded":"none counted",e&&e.minutes!==undefined&&e.minutes!==null?e.minutes.toFixed(1)+" min":null,e&&e.why?"ended: "+ended(e.why).replace(/^./,c=>c.toLowerCase())+(["target","owner_make"].includes(e.why)&&x.all.some(a=>a.retracted)?", before rescoring":""):null].filter(Boolean).join(" · ")}
function allView(g){
 const f=filters["f-"+g.id]=filters["f-"+g.id]||{result:"all",cond:"all",q:"",shown:SESSIONS};
 const results=h("div",{class:"col"}),chips=h("div",{class:"b-row",role:"group","aria-label":"Result"});
 const paint=()=>{const found=sessionsOf(g,f);results.replaceChildren();
  add(results,[found.length?found.slice(0,f.shown).map(x=>h("section",{class:"panel"},h("h2",{class:"session"},sessionHead(x)),x.rows.map(a=>attemptRow(g,a)))):h("p",{class:"muted"},"No attempts match."),
   found.length>f.shown?h("div",{},h("button",{"data-key":"older",onclick:()=>{const next=found[f.shown].rows[0];f.shown+=SESSIONS;paint();const b=inside(results,"att-"+attemptKey(next));if(b)b.focus()}},"Show older sessions")):null])};
 const set=patch=>{Object.assign(f,patch,{shown:SESSIONS});paintChips();paint()};
 const paintChips=()=>{const had=document.activeElement&&chips.contains(document.activeElement)?document.activeElement.dataset.key:null;
  chips.replaceChildren();add(chips,RESULTS.map(([k,t])=>h("button",{"data-key":"r-"+k,"aria-pressed":String(f.result===k),onclick:()=>set({result:k})},t)));const b=inside(chips,had);if(b)b.focus()};
 const cond=h("select",{"data-key":"cond","aria-label":"Floor and hardware"},h("option",{value:"all"},"All floors and hardware"),conditionsOf(g).map(([v,t])=>h("option",{value:v},t)));
 cond.value=f.cond;cond.addEventListener("change",()=>set({cond:cond.value}));
 const search=h("input",{type:"search","data-key":"afilter",placeholder:"Filter attempts","aria-label":"Filter attempts"});search.value=f.q;search.addEventListener("input",()=>set({q:search.value}));
 paintChips();paint();
 return h("div",{class:"col"},h("div",{class:"b-row between"},h("h1",{class:"areatitle t-goals"},window.areaIcon?window.areaIcon("goals"):null,"All attempts"),h("button",{"data-key":"up",onclick:()=>up()},"← "+shortName(g)+" ",window.dom.kbd("Esc"))),
  unreadNotes(),h("div",{class:"b-row"},chips,cond,search),results)}

// ---- drawing and moving
const route=()=>window.goalRoute||{};
function renderGoals(list){
 D=data;if(!D||!D.goals){list.replaceChildren(h("p",{class:"muted"},"No goal data."));return}
 const had=document.activeElement&&list.contains(document.activeElement)?document.activeElement.dataset.key:null;
 const r=route(),g=r.goal?goalOf(r.goal):null;
 list.replaceChildren();
 add(list,[r.goal&&!g?h("p",{class:"muted"},"That goal was not found. ",h("button",{class:"link",onclick:()=>go("goals")},"See all goals")):g?(r.all?allView(g):goalView(g)):listView()]);
 const back=inside(list,wantKey||had);wantKey=null;if(back&&!dialogs.length)back.focus();
 window.drawHead();paintDialogs();
 if(window.justOpened){window.justOpened=false;drawIn(list)}}
// the rings fill, the long chart is uncovered from the left and the two bars grow; the figures are there from the start
function drawIn(list){const m=window.motion;if(!m||!list.querySelectorAll)return;
 for(const c of list.querySelectorAll(".goal-list .dial circle[stroke-dasharray]")){const to=c.getAttribute("stroke-dasharray"),len=to.split(" ")[1];
  if(len&&c.getAttribute("stroke")==="var(--accent)")m.play(c,[{strokeDasharray:"0 "+len},{strokeDasharray:to}],{duration:400,easing:"ease-out"})}
 for(const b of list.querySelectorAll(".chartbox"))m.play(b,[{clipPath:"inset(0 100% 0 0)"},{clipPath:"inset(0 0 0 0)"}],{duration:500,easing:"ease-out"});
 for(const f of list.querySelectorAll(".hbar.against .f"))m.play(f,[{width:"0%"},{width:f.style.width}],{duration:400,easing:"ease-out"})}
function up(){const r=route();if(!r.goal||!r.all)return false;wantKey="all";go("goals",{goal:r.goal});return true}
function crumbs(){
 const r=route(),g=r.goal&&loadedIs("goals")?goalOf(r.goal):null;
 if(!r.goal)return[["Goals"]];
 const out=[["Goals",()=>{wantKey="g-"+r.goal;go("goals")}],[g?shortName(g):loadedIs("goals")?"Not found":window.bridge.short({id:r.goal,title:r.goal})]];
 if(r.all){out[1].push(()=>up());out.push(["All attempts"])}
 return out}
// a dialog asked for from anywhere: on a goal view its data is there; elsewhere it is read first, and a view that was left in the meantime gets nothing
async function fromAnywhere(open){
 if(dialogs.length)return;
 if(tab==="goals"&&loadedIs("goals")){D=data;open();return}
 const at=viewSeq();let got;try{got=await api("/api/goals")}catch(e){if(at===viewSeq())toast("Goals could not be read: "+e.message);return}
 if(at!==viewSeq()||dialogs.length)return;
 D=got;open()}

// a waiting edit as the list outside the goal's page says it: "Ball punt: change name to Nudge the ball"
const line=(p,got)=>{D=got;const w=editWords(p);return p.goal?nameOf(p.goal)+": "+w.charAt(0).toLowerCase()+w.slice(1):w};
window.goalArea={line,crumbs,back:up,openSuggestion:(goal,knob)=>fromAnywhere(()=>suggestionDialog(goal,knob)),openLessons:()=>fromAnywhere(()=>reviewDialog())};
window.renderGoals=renderGoals;
})();
