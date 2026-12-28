/* The first screen of the review page, the Bridge, with the header that stays on every view (inserted into tools/g2_review.py's page at start-up). The numbers come from /api/overview
   (tools/g2_overview.py), which changes nothing. All text goes in through textContent. */
(function(){
const SVGNS="http://www.w3.org/2000/svg";
function add(node,kids){for(const k of kids.flat(Infinity)){if(k===null||k===undefined||k===false)continue;node.appendChild(typeof k==="object"?k:document.createTextNode(String(k)))}return node}
function attrs(node,a){for(const [k,v] of Object.entries(a||{})){if(v===null||v===undefined||v===false)continue;if(k==="onclick"&&a["data-key"])node.addEventListener("click",ev=>{from(a["data-key"]);return v.call(node,ev)});else if(k.startsWith("on"))node.addEventListener(k.slice(2),v);else if(k==="text")node.textContent=v;else node.setAttribute(k,v===true?"":v)}return node}
const h=(tag,a,...kids)=>add(attrs(document.createElement(tag),a),kids);
const s=(tag,a,...kids)=>add(attrs(document.createElementNS(SVGNS,tag),a),kids);
const kbd=t=>h("kbd",{text:t});
const plural=(n,one,many)=>n+" "+(n===1?one:many||one+"s");
const pct=(a,b)=>b?Math.round(100*a/b):0;
const MONTHS=["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
const day=d=>MONTHS[+d.slice(5,7)-1]+" "+(+d.slice(8,10));
// a goal's short name stands for the title it came with; once it is renamed the new name is shown
const SHORT={ball_punt:["Punt the ball","Ball punt"],walls:["Turn away from walls","Walls"],discover_objects:["Identify new objects","New objects"],basket:["Throw the puck into the basket","Basket"],pickup:["Pick the puck up","Pickup"]};
const short=g=>{const s=Object.hasOwn(SHORT,g.id)?SHORT[g.id]:null;return s&&(!g.title||g.title===g.id||g.title===s[0])?s[1]:g.title};
/* What G2's codes mean, in words: how an attempt came out, and why an attempt or a session ended. Every view says them from here. A code that is not listed is shown with its underscores as spaces. */
const OUTCOME={missed_off_line:"Punched while off straight, missed",missed:"Missed",missed_vanished:"Missed, ball left sight",align_stuck:"Could not line up",could_not_align:"Could not line up",fell:"Fell over",never_punted:"Never took the punch",
 pushed_away:"Pushed the ball away",weak_hit:"Hit too weakly",never_found:"Never found the ball",never_reached:"Never got to the ball",align_overshoot:"Turned too far lining up",align_no_move:"Did not move while lining up",
 punt_unseen_camera:"Punted, the camera did not see it",punt_unseen:"Punted, ball left sight: unknown",hit:"Hit the ball",hit_unseen:"Hit, ball left sight",bumped:"Bumped the wall",turned_early:"Turned too early",turned_but_hit:"Turned, still hit it",turned_away:"Turned away in time",
 chase_left_ball:"Chased away from the ball",chase_turned_away:"Turned away while chasing",chase_turned_but_hit:"Turned while chasing, still hit it",chase_bumped:"Bumped the wall while chasing",chase_look:"Stopped to look while chasing",
 nothing_new:"Found nothing new",pictures_captured:"Took usable pictures",few_pictures:"Took only a few pictures",none_usable:"No usable pictures",made:"Puck went in",already_in:"Puck was already in",basket_not_found:"Could not find the basket",
 no_basket:"No basket found",too_near_the_basket:"Too near the basket",pick_failed:"Could not pick up",puck_not_found:"Could not find the puck",missed_short:"Threw short",missed_left:"Threw left",missed_right:"Threw right",missed_long:"Threw long",
 could_not_reach_puck:"Could not reach the puck",retrieved:"Picked it up",ball_by_wall:"Ball was against a wall",stopped:"Stopped",aborted:"Cut short",unknown:"No cause recorded"};
const ENDED={attempts:"All attempts used",target:"Reached the target",time:"Out of time",battery:"Battery low",punted:"Took the punch",interrupted:"Interrupted",board_silent:"The board stopped answering",circled_twice:"Circled twice",
 owner_make:"Marked as made by you",round_over:"Round over",ready:"Ready to throw",exploration:"Part of an exploration","ball chase":"Part of a ball chase","roam time limit":"Roaming time ran out",needs_attachment:"The attachment was not on"};
const plainCode=k=>{const t=String(k).replace(/_/g," ");return t.charAt(0).toUpperCase()+t.slice(1)};
const known=(table,k)=>Object.hasOwn(table,k)?table[k]:null;      // a code from the data must not find what every object carries
const word=k=>!k?OUTCOME.unknown:known(OUTCOME,k)||known(ENDED,k)||plainCode(k);
const ended=k=>!k?"":known(ENDED,k)||known(OUTCOME,k)||plainCode(k);
// lessons you chose to keep, remembered in this browser
const keptLessons=()=>{try{return new Set(JSON.parse(localStorage.getItem("g2KeptLessons")||"[]"))}catch(e){return new Set()}};
const keepLesson=id=>{try{const k=keptLessons();k.add(id);localStorage.setItem("g2KeptLessons",JSON.stringify([...k]))}catch(e){}};
const toReview=g=>{if(!g.review)return g.lessons;const k=keptLessons();return g.review.filter(id=>!k.has(id)).length};

let over=null,status=null,seq=0,headSeq=0,again=null,opener=null,back=null;
let stale=false;                             // another view was open since `over` was read: its counts are not shown as current
// coming back to the first screen puts the focus on what opened the view
const from=key=>{if(tab==="bridge")opener=key};
const returned=()=>{back=opener;opener=null};
function focusBack(){if(!back)return;const b=[$("#bridge"),$("#top")].flatMap(x=>[...x.querySelectorAll("[data-key]")]).find(x=>x.dataset.key===back);if(b){back=null;b.focus()}}

// ---- each area has its own icon (and colour, tools/g2_bridge_ui.css)
const ICONS={goals:[["circle",{cx:8,cy:8,r:6.2}],["circle",{cx:8,cy:8,r:2.4}]],
 recognition:[["path",{d:"M1.5 8S4 3.5 8 3.5 14.5 8 14.5 8 12 12.5 8 12.5 1.5 8 1.5 8Z"}],["circle",{cx:8,cy:8,r:2}]],
 memory:[["path",{d:"M8 2 14.5 5.2 8 8.4 1.5 5.2ZM1.5 8.2 8 11.4l6.5-3.2M1.5 11 8 14.2l6.5-3.2"}]]};
window.areaIcon=kind=>s("svg",{class:"areaicon "+kind,width:16,height:16,viewBox:"0 0 16 16",fill:"none",stroke:"currentColor","stroke-width":1.6,"stroke-linejoin":"round","aria-hidden":"true"},(ICONS[kind]||[]).map(([t,a])=>s(t,a)));

// ---- the drawing of G2, from the side: a small one before the name in the header and a large one for the quiet moments. It is decoration only, with fixed colours, and a new element on each call
const G2={
 header:[{class:"g2",viewBox:"0 0 48 36",fill:"none","stroke-linecap":"round","stroke-linejoin":"round"},[
  ["path",{d:"M18 7C18 -1 41 -2 42 17",stroke:"#93a3c2","stroke-width":1.400}],
  ["path",{d:"M6 21H27",stroke:"#8795bd","stroke-width":3.400}],
  ["path",{d:"M3.500 28 8 34.500M23.500 28 28 34.500",stroke:"#93a3c2","stroke-width":2.400}],
  ["path",{d:"M6 21.500 3.500 28M26 21.500 23.500 28",stroke:"#ffd000","stroke-width":3.600}],
  ["path",{d:"M3 6.500H27V18H5.500Z",fill:"#46536f",stroke:"#46536f","stroke-width":1.200}],
  ["path",{d:"M3 6.500H27",stroke:"#93a3c2","stroke-width":1.400}],
  ["path",{d:"M31 17 36.500 13.500 40.500 16.500 36 25",stroke:"#ffd000","stroke-width":3.600}],
  ["path",{d:"M42 18 39.700 25.500",stroke:"#e6efcf","stroke-width":4.200,"stroke-linecap":"butt"}],
  ["path",{d:"M46.500 29C43.500 26.500 38 26.500 36.500 29.500 37 33 41 35 44.500 34.200",stroke:"#ffd000","stroke-width":2.400}]]],
 large:[{class:"g2l",viewBox:"1 0 96 94",fill:"none","stroke-linecap":"round","stroke-linejoin":"round"},[
  ["g",{class:"leg fr",stroke:"#5d6c8a","stroke-width":3.4},[["g",{class:"shin"},[["path",{d:"M21 66 26 77"}]]],["path",{d:"M20 53 21 66"}]]],
  ["g",{class:"leg ff",stroke:"#5d6c8a","stroke-width":3.4},[["g",{class:"shin"},[["path",{d:"M57 68 63 79"}]]],["path",{d:"M56 56 57 68"}]]],
  ["path",{d:"M9 52 21 45 26 50.500H52L57 45 68 50.500 67 55 53 56H24Z",fill:"#8795bd"}],
  ["path",{d:"M23 41H55L57 46 52 51H26L21 46Z",fill:"#0a0e17",stroke:"#93a3c2","stroke-width":1}],
  ["g",{class:"leg nr"},[
   ["g",{class:"shin"},[
    ["path",{d:"M5 77 16 89",stroke:"#93a3c2","stroke-width":6.400}],
    ["circle",{cx:16.500,cy:89.500,r:4,fill:"#93a3c2"}],
    ["path",{d:"M5 77 16 89",stroke:"#0a0e17","stroke-width":4.600}],
    ["circle",{cx:16.500,cy:89.500,r:3.100,fill:"#0a0e17"}]]],
   ["path",{d:"M11 56 5.500 76",stroke:"#ffd000","stroke-width":7.500}],
   ["circle",{cx:11,cy:56.500,r:1.800,fill:"#0a0e17"}],
   ["circle",{cx:5.500,cy:75.500,r:2.200,fill:"#0a0e17"}]]],
  ["g",{class:"leg nf"},[
   ["g",{class:"shin"},[
    ["path",{d:"M58 77 67 88",stroke:"#93a3c2","stroke-width":6.400}],
    ["circle",{cx:67.500,cy:88.500,r:4,fill:"#93a3c2"}],
    ["path",{d:"M58 77 67 88",stroke:"#0a0e17","stroke-width":4.600}],
    ["circle",{cx:67.500,cy:88.500,r:3.100,fill:"#0a0e17"}]]],
   ["path",{d:"M64.500 56 58.500 76",stroke:"#ffd000","stroke-width":7.500}],
   ["circle",{cx:64.500,cy:56.500,r:1.800,fill:"#0a0e17"}],
   ["circle",{cx:58.500,cy:75.500,r:2.200,fill:"#0a0e17"}]]],
  ["path",{d:"M9 21.500 55 19.500V40.500H12.500Z",fill:"#0a0e17",stroke:"#93a3c2","stroke-width":1.300}],
  ["path",{d:"M10 26.500 55 25",stroke:"#93a3c2","stroke-width":1}],
  ["g",{fill:"#93a3c2"},[["circle",{cx:48,cy:31,r:".9"}],["circle",{cx:51,cy:31,r:".9"}],["circle",{cx:48,cy:34,r:".9"}],["circle",{cx:51,cy:34,r:".9"}]]],
  ["path",{d:"M66 60 76 62 74 71 66 68Z",fill:"#0a0e17",stroke:"#93a3c2","stroke-width":1}],
  ["path",{d:"M74 66C80 63 86 63 90 66M74 69C77 75 82 78 87 78",stroke:"#ffd000","stroke-width":4.500}],
  ["path",{d:"M88 65 93.500 69.500M85 78 91.500 76",stroke:"#93a3c2","stroke-width":5.500}],
  ["path",{d:"M88 65 93.500 69.500M85 78 91.500 76",stroke:"#0a0e17","stroke-width":3.700}],
  ["path",{d:"M58 37 71 29 85 37.500 82 44 74 43 71 60H66L68 45 60 43Z",fill:"#ffd000"}],
  ["path",{d:"M80 43.500 87 45.500 82 65 75 63Z",fill:"#e6efcf",stroke:"#e6efcf","stroke-width":2}],
  ["path",{d:"M77.500 39 72.500 55",stroke:"#93a3c2","stroke-width":6}],
  ["path",{d:"M77.500 39 72.500 55",stroke:"#0a0e17","stroke-width":4.400}],
  ["path",{d:"M42 19V13C42 5 47 2.500 53 2.500 57 2.500 59 4 61 6M77 7C84 11 87 22 87 32L84.500 43",stroke:"#93a3c2","stroke-width":2.200}],
  ["path",{d:"M62 4V10M65 4.200V10.500M68 4.500V11M71 4.800V11.300M74 5V11.600M77 5.500V11.800",stroke:"#93a3c2","stroke-width":2}],
  ["path",{d:"M42 20V15M85 42 86.500 36",stroke:"#c9d4ea","stroke-width":3.600,"stroke-linecap":"butt"}]]]};
const shape=([tag,a,kids])=>s(tag,a,(kids||[]).map(shape));
window.g2Face=size=>{const d=G2[size];return d?s("svg",{...d[0],"aria-hidden":"true"},d[1].map(shape)):null};

// ---- what needs you
// the next pictures to label, small, on the first tile; one that cannot be loaded leaves without a trace
// None are drawn on an old board, where a picture just marked as a person or deleted could show again: only their space is kept
function shots(){const list=(!over.pictures.error&&over.pictures.newest)||[];if(!list.length)return null;
 const box=h("span",{class:"shots"});
 if(stale)return add(box,[list.map(()=>h("i",{}))]);
 add(box,[list.map(p=>h("img",{src:"/img/"+p.split("/").map(encodeURIComponent).join("/")+"?t="+TOKEN,alt:"",onerror:e=>{e.target.remove();if(!box.querySelector("img"))box.remove()}}))]);
 return box}
function needs(){
 const out=[];if(!over||over.error)return out;
 const p=over.pictures,w=over.walls,g=over.goals,e=(status||over.status).edits;
 if(p.to_label)out.push({id:"label",n:p.to_label,title:p.named_waiting?(p.to_label===1?"picture to label or confirm":"pictures to label or confirm"):p.to_label===1?"new picture to label":"new pictures to label",
  sub:"In "+plural(p.outings,"outing")+(p.named_waiting?" · "+p.named_waiting+" named, not confirmed":"")+(p.set_aside?" · "+p.set_aside+" more set aside":""),act:()=>go("label")});
 if(!g.error){
  for(const x of g.suggestions)out.push({id:"sugg-"+x.goal+x.knob,n:1,title:"suggestion from G2",sub:short({id:x.goal,title:x.title})+" "+x.label+"."+(x.pinned?" A pin overrides it.":""),act:()=>window.goalArea?.openSuggestion(x.goal,x.knob)});
  const n=toReview(g);
  if(n)out.push({id:"lessons",n,title:n===1?"lesson to review":"lessons to review",sub:"What G2 thinks it learned",act:()=>window.goalArea?.openLessons()})}
 if(e.waiting)out.push({id:"edits",n:e.waiting,title:e.waiting===1?"edit waiting to send":"edits waiting to send",sub:"Kept on this Mac until G2 is reachable",act:()=>go("sync")});
 if(w.unlabeled)out.push({id:"wall",n:w.unlabeled,title:w.unlabeled===1?"wall picture to label":"wall pictures to label",sub:"Lower priority · from roams",low:true,act:()=>go("wlabel")});
 return out}
const broken=()=>!over||over.error?[]:[["Pictures",over.pictures],["Wall pictures",over.walls],["Goals",over.goals],["Memory",over.memory],["Rooms",over.rooms],["Edits waiting",(status||over.status).edits],["Trash",(status||over.status).trash]].filter(x=>x[1].error).concat(over.goals.unread||[]);
const newSetup=()=>{const y=status&&status.sync;return!!(y&&y.new)};
// "X could not be read", then why, in one more sentence that does not say it again
function failText(what,why){
 let w=String(why||"");const m=w.match(/^(.*?)(?: on this Mac)? could not be read$/);
 if(m)w=m[1]+" on this Mac "+(/(labels|limits|lessons|waiting)$/.test(m[1])?"are":"is")+" damaged";
 else if(what==="Memory"&&w.includes("Sync from G2"))w="Press Sync from G2 while G2 is on to copy it again";
 return what+" could not be read."+(w?" "+w.charAt(0).toUpperCase()+w.slice(1)+".":"")}
const failed=(what,part)=>h("p",{class:"bad",role:"alert"},failText(what,part.error));

/* Numbers that are pointed out when they differ from what was last seen: draw() lists them, and each time it shows current numbers the changed ones count over and their row or tile glows.
   A part that could not be read lists nothing, so its last good number stays remembered; a tile that left because nothing waits is forgotten. */
let figures=[],board=null,tiles=new Set();
const fig=(key,value,node,glow,format)=>{figures.push({key,value,node,glow:glow||node,format:format||String});return node};
const LIT="inset 0 0 0 999px rgba(98,212,255,.16), 0 0 0 1px var(--accent), 0 0 18px 2px rgba(98,212,255,.55)";
const GLOW=[{boxShadow:LIT,offset:0},{boxShadow:LIT,offset:.4}];
function pointOut(){const m=window.motion;if(!m)return;
 const unread=k=>k==="n-label"?over.pictures.error:k==="n-wall"?over.walls.error:k==="n-edits"?(status||over.status).edits.error:over.goals.error;
 const here=new Set(figures.map(f=>f.key).filter(k=>k.startsWith("n-")));
 for(const k of tiles)if(!here.has(k)){if(unread(k))here.add(k);else m.forget(k)}
 tiles=here;
 for(const f of figures){const old=m.changed(f.key,f.value);if(old===null)continue;m.count(f.node,old,f.value,400,f.format);m.play(f.glow,GLOW,{duration:1200,easing:"ease-out"})}}
/* G2 walks in each time "All caught up" is reached: the last current board that was looked at did not say it. A board that could not tell (something unreadable, a new setup) changes nothing */
let caught,wasCaught=false;                  // caught: the drawing on this board, false when something needs you, null when neither
/* The walk: diagonal pairs of legs take turns, `steps` in all. During a step the body moves `stride` on over the pair that stands, while the other pair lifts and swings forward; in the last step it
   slows down over half a stride and both pairs meet where they stand at rest. The angles are worked out from where each foot must be, so a foot on the floor stays there. */
const WALK={ms:1200,steps:6,stride:15,lift:6,crouch:2.5,parts:6};
const LEGS=[[".nr",0,[11,56.5],[5.5,75.5],[16.5,89.5]],[".ff",0,[56,56],[57,68],[63,79]],[".nf",1,[64.5,56.5],[58.5,75.5],[67.5,88.5]],[".fr",1,[20,53],[21,66],[26,77]]];          // pair, hip, knee, foot
function bend([hx,hy],[kx,ky],[fx,fy],x,y){          // how far the hip and the knee turn, in degrees, for the foot to be x, y away from where it rests
 const a=Math.hypot(kx-hx,ky-hy),b=Math.hypot(fx-kx,fy-ky),to=(x,y)=>{const d=Math.min(Math.hypot(x,y),a+b-.001);return[Math.atan2(y,x)+Math.acos((a*a+d*d-b*b)/(2*a*d)),Math.acos((a*a+b*b-d*d)/(2*a*b))]};
 const [h0,k0]=to(fx-hx,fy-hy),[h1,k1]=to(fx-hx+x,fy-hy+y),deg=180/Math.PI;return[(h1-h0)*deg,(k1-k0)*deg]}
function walk(){const {steps,stride,lift,crouch,parts}=WALK,body=[],out=[["",body]],legs=LEGS.map(l=>{const hip=[],knee=[];out.push([l[0],hip],[l[0]+" .shin",knee]);return[l,hip,knee]});
 for(let i=0;i<=steps*parts;i++){
  const n=Math.min(steps-1,Math.floor(i/parts)),u=i/parts-n,last=n===steps-1,offset=i/(steps*parts);
  const gone=last?u-u*u/2:u,x=last?stride*(gone-.5):stride*(n+gone-steps+.5),low=crouch*(last?1-u*u*(3-2*u):1)-(last?0:.8*Math.sin(Math.PI*u));
  body.push({offset,translate:x.toFixed(2)+"px "+low.toFixed(2)+"px",opacity:Math.min(1,offset*4)});
  for(const [[,pair,hip,knee,foot],turnHip,turnKnee] of legs){
   const stands=(n+pair+steps)%2===1,swing=u*u*(3-2*u);
   const at=stands?stride*(.5-gone):last?stride*(swing-.5-gone):stride*(2*swing-.5-gone);
   const [h,k]=bend(hip,knee,foot,at,-low-(stands?0:lift*Math.sin(Math.PI*u)));
   turnHip.push({offset,rotate:h.toFixed(2)+"deg"});turnKnee.push({offset,rotate:k.toFixed(2)+"deg"})}}
 return out}
function walkIn(){const m=window.motion;if(!m||caught===null||document.visibilityState==="hidden")return;
 if(caught&&!wasCaught)for(const [part,frames] of walk())m.play(part?caught.querySelector(part):caught,frames,{duration:WALK.ms});
 wasCaught=!!caught}
// the preview pictures, one after another; one that arrives late takes its turn while there is still one to take, and a failed one leaves as always
function fadeShots(m,nodes){const began=Date.now();
 [...nodes].forEach((img,i)=>{const turn=Math.min(i,5)*90,fade=delay=>m.play(img,[{opacity:0},{opacity:1}],{duration:250,delay,easing:"ease-out",fill:"backwards"});
  if(img.complete!==false)return fade(turn);
  img.addEventListener("load",()=>{const late=Date.now()-began;if(img.isConnected&&late<=2000)fade(Math.max(0,turn-late))})})}
// once per page load: the lines draw from the left and the bars grow, a row after the one above; the numbers and words are there from the start
function startUp(box){const m=window.motion;if(!m||!m.once("bridge-start"))return;
 const go=(nodes,row,from,to)=>[...nodes].forEach((n,i)=>m.play(n,[from,to],{duration:400,delay:Math.min(row(i),7)*40,easing:"ease-out",fill:"backwards"}));
 go(box.querySelectorAll(".trendline"),i=>i,{clipPath:"inset(-10px 100% -10px -10px)"},{clipPath:"inset(-10px -10px -10px -10px)"});
 const weeks=(over.goals.falls&&over.goals.falls.weeks.length)||1;
 go(box.querySelectorAll(".falls .fc i"),i=>Math.floor(i/weeks),{transform:"scaleY(0)"},{transform:"scaleY(1)"});
 go(box.querySelectorAll(".area-rec .hbar .f"),i=>i,{transform:"scaleX(0)"},{transform:"scaleX(1)"});
 fadeShots(m,box.querySelectorAll(".shots img"))}

function needPanel(){
 const rows=needs(),errs=[["Pictures",over.pictures],["Wall pictures",over.walls],["Suggestions and lessons",over.goals],["Edits waiting",(status||over.status).edits]].filter(x=>x[1].error);
 const unread=(over.goals.unread||[]).map(x=>h("p",{class:"bad",role:"alert"},x[0].toUpperCase()+x.slice(1)+" could not be read."));
 const tile=x=>{const count=h("span",{class:"count"},x.n),b=h("button",{class:"need"+(x.low?" low":x.id==="label"?" first":""),"data-key":"n-"+x.id,onclick:x.act},count,h("span",{class:"col tight"},h("b",{},x.title),h("span",{class:"small muted"},x.sub)),x.id==="label"?shots():null);
  fig("n-"+x.id,x.n,count,b);return b};
 const g2=rows.length||errs.length||unread.length||newSetup()?null:window.g2Face("large");
 caught=rows.length?false:g2;
 return h("section",{class:"panel col area-need","aria-label":"Needs you"},h("h2",{},"Needs you"),
  over.pictures.filter?h("p",{class:"warnline small",role:"alert"},over.pictures.filter):null,
  rows.map(tile),
  errs.map(x=>failed(x[0],x[1])),unread,
  rows.length||errs.length||unread.length?null:newSetup()?h("p",{},"Nothing has been copied from G2 yet. Sync, in the header, copies it."):h("div",{class:"caught"},g2,h("p",{},"✓ All caught up.")))}

// ---- the goals
function change(g){const t=g.trend;
 if(!g.counted)return{cls:"muted",text:"No trend"};
 if(!t)return{cls:"muted",text:"Too few for a trend"};
 return{cls:t.points>0?"good":t.points<0?"bad":"muted",text:t.points===0?"= No change":(t.points>0?"▲ Up ":"▼ Down ")+Math.abs(t.points)+" points"}}
const headline=g=>!g.counted?"No attempts yet":g.last50[1]>=50?g.last50[0]+" of last 50 succeeded":g.good+" of "+g.counted+" succeeded";
function ring(g,size){
 const few=!g.trend,good=few?g.good:g.last50[0],of=few?g.counted:g.last50[1],frac=of?good/of:0,r=size/2-7,len=2*Math.PI*r,c=size/2;
 return s("svg",{width:size,height:size,viewBox:"0 0 "+size+" "+size,role:"img","aria-label":g.title+": "+good+" of "+of+" succeeded"+(few?"":", all time "+pct(g.good,g.counted)+" percent")},
  s("circle",{cx:c,cy:c,r,fill:"none",stroke:"var(--line)","stroke-width":9,"stroke-dasharray":few?"3 4":null}),
  frac?s("circle",{cx:c,cy:c,r,fill:"none",stroke:"var(--accent)","stroke-width":9,"stroke-dasharray":len*frac+" "+len,transform:"rotate(-90 "+c+" "+c+")"}):null,
  s("text",{x:c,y:c+2,"text-anchor":"middle",class:"v",style:"font-size:"+size*0.21+"px"},!of?"–":few?good+"/"+of:pct(good,of)+"%"),
  of?s("text",{x:c,y:c+size*0.19,"text-anchor":"middle",style:"font-size:"+Math.max(10,size*0.11)+"px"},few?"succeeded":"all time "+pct(g.good,g.counted)+"%"):null)}
/* The share of the previous 50 attempts that succeeded, over time, from the 50th attempt on. A trend line runs from 0 to 100% for every goal so they compare honestly. */
function shares(series){let sum=0;return series.map((v,i)=>{sum+=v;if(i>=50)sum-=series[i-50];return sum/Math.min(50,i+1)}).slice(49)}
// the line in a goal's dial, only for a goal with a trend
function sparkline(g,W,H){
 if(!g.trend)return null;
 const p=shares(g.series);
 const x=i=>3+i/Math.max(1,p.length-1)*(W-6),y=q=>2+(1-q)*(H-4);
 return s("svg",{width:W,height:H,viewBox:"0 0 "+W+" "+H,role:"img","aria-label":"Trend: share of the previous 50 that succeeded went from "+Math.round(p[0]*100)+" to "+Math.round(p[p.length-1]*100)+" percent"},
  s("line",{x1:0,x2:W,y1:y(0.5),y2:y(0.5),stroke:"var(--line)","stroke-dasharray":"2 3"}),
  s("polyline",{points:p.map((q,i)=>x(i)+","+y(q)).join(" "),fill:"none",stroke:"var(--accent)","stroke-width":1.8,"stroke-linejoin":"round"}),
  s("circle",{cx:x(p.length-1),cy:y(p[p.length-1]),r:2.8,fill:"var(--accent)"}))}
const tall=()=>window.innerHeight>=860;
// one goal as a dial: its share of attempts that succeeded, the change, the trend line, the last 10 and the most common failure
function dial(x,key,onclick){const c=change(x);return h("button",{class:"dial","data-key":key,onclick},
   h("b",{},short(x)),ring(x,tall()?132:96),h("span",{class:"small"},headline(x)),h("span",{class:"small "+c.cls},c.text),
   h("span",{class:"trend"},sparkline(x,104,tall()?48:26)||h("span",{class:"small muted"},"no trend line yet")),
   h("span",{class:"small muted"},x.counted?"Last 10: "+x.last10[0]+" of "+x.last10[1]:""),h("span",{class:"small fail"},x.fail?"Most often: "+word(x.fail[0])+" ×"+x.fail[1]:x.counted?"No failures lately":""))}
// ---- the goals on the Bridge: one short row each, the same figure always in the same column (the Goals list draws the dials above)
const COLS=["Goal","Succeeded, last 50","Change from the 50 before","Trend","Last 10 succeeded","All time succeeded","Most common failure, last 50"];
function rowWords(g){
 const n=g.counted,t=g.trend,ok=g.good,last=g.last50[0],toGo=plural(100-n,"attempt")+" to go";
 return{figure:!n?"–":t?t.now+"%":last+" of "+g.last50[1],
  wide:!n?"no attempts yet":t?last+" of 50":n<50?"all so far":"no % yet",
  narrow:!n?"No attempts yet":t?last+" of last 50 succeeded":n>50?"succeeded, last 50":"succeeded so far",
  change:!t?"No trend yet":t.points===0?"= No change":(t.points>0?"▲ Up ":"▼ Down ")+plural(Math.abs(t.points),"point"),
  cls:!t?"muted none":t.points>0?"good":t.points<0?"bad":"muted",
  was:t?"was "+t.was+"%":toGo,wasNarrow:t?"from "+t.was+"% in the 50 before":toGo,
  ten:n?g.last10[0]+" of "+g.last10[1]:"–",
  all:!n?"–":t?pct(ok,n)+"%":ok+" of "+n,allSub:t?"of "+n.toLocaleString("en-US"):"",
  fail:!n?"–":g.fail?word(g.fail[0])+" ×"+g.fail[1]:"No failures"}}
// what a screen reader says for a whole row
function rowLabel(g,i){
 const n=g.counted,t=g.trend,last=g.last50[0],p=[short(g)];
 if(!n)p.push("No attempts yet","No trend yet, 100 attempts to go");
 else{
  p.push(t?"Succeeded in "+t.now+"% of the last 50 attempts, "+last+" of 50":"Succeeded "+plural(last,"time")+" in "+(n>50?"the last 50 attempts":plural(n,"attempt")));
  p.push(!t?"No trend yet, "+plural(100-n,"attempt")+" to go":(t.points?(t.points>0?"Up ":"Down ")+plural(Math.abs(t.points),"point")+" from "+t.was+"% in the 50 before":"No change from the 50 before, "+t.was+"%"));
  p.push("Last "+plural(g.last10[1],"attempt")+": "+g.last10[0]+" succeeded");
  p.push("All time: "+g.good+" of "+n+" succeeded");
  p.push(g.fail?"Most common failure in the last 50: "+word(g.fail[0])+", "+plural(g.fail[1],"time"):"No failures in the last 50")}
 if(t){const q=shares(g.series);p.push("Trend line, succeeded in the previous 50 attempts: from "+Math.round(100*q[0])+"% to "+Math.round(100*q[q.length-1])+"%")}
 return p.join(". ")+"."+(i<9?" Key "+(i+1)+".":"")}
// the line stretches to its column, so it needs no redrawing; the dot is a line of no length, which stays round
function rowLine(g){
 const p=shares(g.series),x=i=>i/Math.max(1,p.length-1)*100,y=q=>(1-q)*100,end={x1:x(p.length-1),x2:x(p.length-1),y1:y(p[p.length-1]),y2:y(p[p.length-1])};
 const keep={"vector-effect":"non-scaling-stroke",fill:"none"};
 const line=p.map((q,i)=>x(i)+","+y(q)).join(" "),id="under-"+g.id;
 return s("svg",{class:"trendline",viewBox:"0 0 100 100",preserveAspectRatio:"none","aria-hidden":"true"},
  s("defs",{},s("linearGradient",{id,x1:0,y1:0,x2:0,y2:1},s("stop",{offset:0,"stop-color":"var(--accent)","stop-opacity":.4}),s("stop",{offset:1,"stop-color":"var(--accent)","stop-opacity":0}))),
  s("polygon",{points:"0,100 "+line+" 100,100",fill:"url(#"+id+")"}),
  s("line",{x1:0,x2:100,y1:50,y2:50,stroke:"var(--line)","stroke-dasharray":"2 3",...keep}),
  s("polyline",{points:line,stroke:"var(--accent)","stroke-width":1.8,"stroke-linejoin":"round",...keep}),
  s("line",{class:"end",...end,stroke:"var(--accent)","stroke-width":5.6,"stroke-linecap":"round",...keep}))}
function goalRow(g,i){
 const w=rowWords(g),n=g.counted;
 const cell=(cls,label,...kids)=>h("span",{class:"c "+cls},label?h("span",{class:"lbl"},label+" "):null,kids);
 const sub=(wide,narrow)=>[h("span",{class:"sub wide"},wide),h("span",{class:"sub narrow"},narrow)];
 const figure=h("b",{class:"figure"+(g.trend?"":" few")},w.figure);
 const row=h("button",{class:"row","data-key":"g-"+g.id,"aria-label":rowLabel(g,i),onclick:()=>go("goals",{goal:g.id})},
  h("span",{class:"c name"},i<9?kbd(String(i+1)):null,h("b",{},short(g))),
  cell("rate",null,figure,sub(w.wide,w.narrow)),
  cell("chg",null,h("span",{class:"change "+w.cls},w.change),sub(w.was,w.wasNarrow)),
  h("span",{class:"c line"},g.trend?rowLine(g):h("span",{class:"sub"},"No line yet")),
  n?h("span",{class:"c tally"},h("span",{},h("span",{class:"lbl"},"Succeeded: "),g.last10[0]+" of last "+g.last10[1]+" · "+(g.trend?w.all:g.good)+" of all "+n.toLocaleString("en-US"))):null,
  cell("ten","Last 10 succeeded:",h("span",{},w.ten)),
  cell("all","All time succeeded:",h("span",{},w.all),w.allSub?h("span",{class:"sub"},w.allSub):null),
  n?cell("fail","Most common failure, last 50:",h("span",{},w.fail)):h("span",{class:"c fail none0"},"–"));
 if(g.trend)fig("g-"+g.id+"-pct",g.trend.now,figure,row,v=>v+"%");
 else if(n)fig("g-"+g.id+"-of",g.last50[0],figure,row,v=>v+" of "+g.last50[1]);
 return row}
function goalsPanel(){
 const g=over.goals,n=g.error?0:g.goals.length;
 return h("section",{class:"panel area-goals","aria-label":"Goals"},
  h("div",{class:"b-row between"},h("h2",{},areaIcon("goals"),"Goals"),n?h("span",{class:"small muted"},"keys ",kbd("1"),"–",kbd(String(Math.min(9,n)))):h("button",{"data-key":"goals",onclick:()=>go("goals")},"Open →")),
  g.error?failed("Goals",g):g.empty?h("p",{class:"muted"},"No goal data copied from G2 yet."):[
   h("div",{class:"rows"},h("div",{class:"cols","aria-hidden":"true"},COLS.map(c=>h("span",{},c))),g.goals.map(goalRow)),
   h("p",{class:"muted fnote"},"Succeeded: a counted attempt recorded as a success. Trend lines run from 0% to 100%; the dashed line is 50%.")])}

function fallsPanel(){
 const g=over.goals,box=h("section",{class:"panel area-falls","aria-label":"Falls by week"});
 if(g.error)return add(box,[h("h2",{},"Falls by week"),failed("Falls",g)]);
 if(g.empty)return add(box,[h("h2",{},"Falls by week"),h("p",{class:"muted"},"No goal data copied from G2 yet.")]);
 const f=g.falls,max=Math.max(1,...f.goals.flatMap(x=>x.by_week));
 const head=h("div",{class:"b-row between"},h("h2",{},"Falls by week"),h("span",{class:"small muted"},f.total+" in "+f.counted.toLocaleString("en-US")+" counted attempts"+(f.earlier?" · newest "+f.weeks.length+" weeks shown":"")));
 if(!f.goals.length||!f.weeks.length)return add(box,[head,h("p",{class:"muted"},f.total?plural(f.total,"fall")+" without a date.":"No falls recorded.")]);
 const newest=i=>i===f.weeks.length-1?" last":"",sums=f.by_week||[],most=Math.max(1,...sums);
 return add(box,[head,h("div",{class:"heat falls",role:"table","aria-label":"Falls by goal and week",style:"--weeks:"+f.weeks.length},
  h("span",{class:"muted small"},"Week of"),f.weeks.map((w,i)=>h("span",{class:"muted wk"+newest(i),"data-w":i},day(w),newest(i)?h("span",{class:"newest"},"newest"):null)),h("span",{class:"muted small right"},"All"),
  h("span",{class:"tot lab"},"All falls"),sums.map((v,i)=>h("div",{class:"tot"+newest(i),"data-w":i,title:"All goals, week of "+day(f.weeks[i])+": "+plural(v,"fall")},h("div",{class:"fc"},h("span",{},v||""),h("i",{class:v?null:"none",style:"--h:"+v/most})))),fig("f-all",f.total,h("b",{class:"tot right"},f.total)),h("div",{class:"rule"}),
  f.goals.map(x=>[h("button",{class:"link","data-key":"f-"+x.id,onclick:()=>go("goals",{goal:x.id})},short(x)),
   x.by_week.map((v,i)=>h("div",{class:"fc"+newest(i),"data-w":i,title:short(x)+", week of "+day(f.weeks[i])+": "+plural(v,"fall")},h("span",{},v||""),h("i",{style:"height:"+(v?Math.max(3,20*v/max):1)+"px"+(v?"":";background:var(--line)")}))),
   fig("f-"+x.id,x.all,h("b",{class:"right"},x.all))]))])}

function recognitionPanel(){
 const p=over.pictures;
 const box=h("section",{class:"panel col area-rec","aria-label":"Recognition"},h("div",{class:"b-row between"},h("h2",{},areaIcon("recognition"),"Recognition"),h("button",{"data-key":"recog",onclick:()=>go("recognition")},"Open →")));
 const w=[over.walls.error?failed("Wall pictures",over.walls):null,over.rooms.error?h("p",{class:"bad",role:"alert"},"Room names could not be read."):null];
 if(p.error)return add(box,[failed("Pictures",p),w]);
 const top=p.objects.slice(0,tall()?8:5);
 const names=h("span",{class:"big"},p.objects.length),done=h("span",{},p.labeled+" labeled"),left=h("span",{},p.to_label+" to label");
 const sum=h("div",{class:"b-row"},names,h("span",{class:"muted small"},p.objects.length===1?"object name":"object names",h("br"),done," · ",left));
 fig("r-names",p.objects.length,names,sum);fig("r-done",p.labeled,done,sum,v=>v+" labeled");fig("r-left",p.to_label,left,sum,v=>v+" to label");
 const bar=o=>{const n=h("b",{class:"small"},o.n),row=h("div",{class:"hbar objbar"},h("span",{class:"small"},o.name),h("span",{class:"t","aria-hidden":"true"},h("span",{class:"f",style:"width:"+Math.max(3,100*o.n/top[0].n)+"%"})),n);fig("r-o-"+o.folder,o.n,n,row);return row};
 return add(box,[sum,
  top.length?h("div",{},top.map(bar)):h("p",{class:"muted"},"No named pictures yet."),w])}

function memoryPanel(){
 const m=over.memory;
 const box=h("section",{class:"panel col area-mem","aria-label":"Memory"},h("div",{class:"b-row between"},h("h2",{},areaIcon("memory"),"Memory"),h("button",{"data-key":"memory",onclick:()=>go("facts")},"Open →")));
 if(m.error)return add(box,[failed("Memory",m)]);
 if(m.empty)return add(box,[h("p",{class:"muted"},"No memory copied from G2 yet.")]);
 return add(box,[h("div",{class:"b-row between stats"},[["facts",m.facts,m.facts===1?"fact":"facts"],["exchanges",m.conversations,m.conversations===1?"conversation":"conversations"],["observations",m.observations,m.observations===1?"observation":"observations"]].map(([view,n,t])=>
   {const big=h("span",{class:"big"},n),b=h("button",{class:"stat","data-key":"m-"+view,onclick:()=>go(view)},big,h("span",{class:"small muted"},t));fig("m-"+view,n,big,b);return b})),
  h("div",{class:"small muted"},plural(m.core,"core fact")+" · at most "+m.max_facts+" facts")])}

function draw(){
 const main=$("#bridge"),had=document.activeElement&&main.contains(document.activeElement)?document.activeElement.dataset.key:null;
 const needKeys=()=>[...main.querySelectorAll("[data-key]")].map(x=>x.dataset.key).filter(k=>k.startsWith("n-"));
 const at=had?needKeys().indexOf(had):-1;
 main.replaceChildren();figures=[];board=null;
 if(!over){main.append(h("p",{class:"muted"},"Loading…"));return}
 if(over.error){main.append(h("p",{class:"bad",role:"alert"},failText("The first screen",over.error)),h("button",{onclick:()=>show_()},"Try again"));return}
 // until the new answer is here the old board stays in place (and the focus with it), dimmed and said to be old
 if(stale)main.append(h("p",{class:"warnline updating",role:"status"},"Updating… the counts below are from before."));
 board=h("div",{class:stale?"board stale":"board","aria-busy":stale?"true":null},needPanel(),goalsPanel(),fallsPanel(),recognitionPanel(),memoryPanel());main.append(board);
 refocus(main,had);
 // the Needs you item that had the focus is gone: the one now in its place, else the one above, else the first goal
 const keys=[...main.querySelectorAll("[data-key]")].map(x=>x.dataset.key);
 if(at>=0&&!keys.includes(had)){const left=needKeys();refocus(main,left[Math.min(at,left.length-1)]||keys.find(k=>k.startsWith("g-")))}
 if(!stale){pointOut();walkIn()}}
function refocus(box,key){if(!key)return;const b=[...box.querySelectorAll("[data-key]")].find(x=>x.dataset.key===key);if(b)b.focus()}

async function show_(){
 const mine=++seq;draw();drawHead();focusBack();
 let got;try{got=await api("/api/overview")}catch(e){got={error:e instanceof TypeError?"the review page's server did not answer":e.message}}
 if(mine!==seq||tab!=="bridge")return;                                   // the answer for a screen that was left is dropped
 const dimmed=stale;
 over=got;stale=false;if(got.status){status=got.status;headSeq++}
 draw();drawHead();focusBack();back=null;watchSync();
 if(!board)return;
 if(dimmed&&window.motion)window.motion.play(board,[{opacity:.4},{opacity:1}],{duration:200});       // the board that was shown dimmed brightens
 startUp(board)}

// ---- the header, on every view
async function refreshHeader(){
 const mine=++headSeq;let got;try{got=await api("/api/overview/status")}catch(e){got={sync:{error:e.message},edits:{error:e.message},trash:{error:e.message}}}
 if(mine!==headSeq)return;
 status=got;drawHead();watchSync()}
function watchSync(){clearTimeout(again);if(status&&status.sync.running)again=setTimeout(()=>tab==="bridge"?show_():refreshHeader(),5000)}

const ago=hours=>hours===null||hours===undefined?"never":hours<1?"under an hour ago":hours<48?Math.round(hours)+" h ago":Math.round(hours/24)+" days ago";
const outOfMemory=()=>!!(over&&!over.error&&!over.goals.error&&over.goals.out_of_memory);
// The status lights. Shape and words carry the meaning; colour only repeats it. Calm only when every copy is current and everything could be read.
const lamp=level=>level?h("span",{class:"lamp "+level,"aria-hidden":"true"},{ok:"●",warn:"▲",bad:"■"}[level]):null;          // no level (still loading, a new setup): no light
// the header's sentence: the worst thing only, so that a failure is never cut off by a lesser problem
function state(){
 const y=status&&status.sync,problem=start=>((y&&y.problems)||[]).find(x=>x.startsWith(start));
 if(over&&over.error)return{level:"bad",text:"The data could not be read."};
 if(!y)return{level:null,text:"Checking the copies…"};
 if(!y.error&&y.level==="bad")return{level:"bad",text:(problem("Sync failed")||problem("Never copied")||y.problems[0])+"."};
 if(broken().length)return{level:"bad",text:"Some data could not be read."};
 if(y.error)return{level:"warn",text:"The sync state could not be read."};
 if(y.new)return{level:null,text:"Nothing copied from G2 yet."};
 if(y.level==="warn")return{level:"warn",text:problem("Last sync")?"The last sync had a problem.":y.old?"Some copies are old.":y.problems[0]+"."};
 if(outOfMemory())return{level:"warn",text:"G2 ran out of memory."};
 return{level:"ok",text:y.running?"Copying from G2…":"All copies current."}}

function syncWords(y){
 if(!y)return"Sync";
 if(y.error)return"Sync state unknown";
 if(y.running)return"Syncing…";
 if(y.new)return"Nothing copied yet";
 const age=ago(y.age_h);
 if(y.level==="bad")return y.age_h===null?"Never synced":"Sync failed";
 return y.old?"Old copy: "+age:"Synced "+age}
function headerTools(){
 const y=status&&status.sync,level=!y||y.new?null:y.error?"warn":y.level,t=status&&status.trash,e=status&&status.edits,m=window.micInfo;
 return[m&&m.paused?h("span",{class:"wake"},lamp("warn"),"Wake word off, "+Math.ceil(m.minutes_left)+" min left ",h("button",{"data-key":"mic",title:"Turn G2's wake word back on now",onclick:()=>micOn()},"Mic on")):null,
  h("button",{"data-key":"find",onclick:()=>window.bridge.search()},"Find",h("span",{class:"wide-only"}," anything")," ",kbd("⌘K")),
  outOfMemory()?h("button",{"data-key":"oom",class:"alert-warn",onclick:()=>go("goals")},lamp("warn"),"G2 ran out of memory"):null,
  h("button",{"data-key":"sync",class:level&&level!=="ok"?"alert-"+level:null,title:y&&y.problems&&y.problems.length?y.problems.join("\n"):"The copy from G2 and the edits waiting to be sent",onclick:()=>go("sync")},
   lamp(level),syncWords(y),e&&e.waiting?h("span",{class:"tag"},"↑ "+e.waiting+" to send"):null),
  h("button",{"data-key":"trash",onclick:()=>go("trash")},"Trash"+(t&&!t.error?" "+t.items:""))]}

/* The line under the header fills once in green when a sync that was seen running ends well. Any other readable end forgets it, seen or not, so it is never celebrated later */
let headStatus=null,sawSync=false,green=null;
const FILL=[{offset:0,opacity:1,transform:"scaleX(0)",easing:"ease-out"},{offset:.357,opacity:1,transform:"scaleX(1)",easing:"linear"},{offset:.714,opacity:1,transform:"scaleX(1)",easing:"ease-in"},{offset:1,opacity:0,transform:"scaleX(1)"}];
function syncEnd(head){const y=status&&status.sync;if(status===headStatus)return;headStatus=status;
 if(!y||y.error)return;
 if(y.running){sawSync=true;if(green){green.cancel();green=null}return}
 if(sawSync&&y.level==="ok"&&window.motion)green=window.motion.play(head,FILL,{duration:1400,pseudoElement:"::before"});
 sawSync=false}

window.drawHead=function(){
 const head=$("#top"),had=document.activeElement&&head.contains(document.activeElement)?document.activeElement.dataset.key:null;
 let where;
 if(tab==="bridge"&&stale)where=h("span",{class:"muted headline",role:"status"},lamp(null),"Checking the copies…");
 else if(tab==="bridge"){const st=state(),n=needs().length;where=h("span",{class:"muted headline",role:"status"},lamp(st.level),st.text+(over&&!over.error?" "+(n?plural(n,"thing needs","things need")+" you.":broken().length||newSetup()?"":"Nothing needs you."):""))}
 else{const [area]=areaOf(tab),name=(TABS.find(t=>t[0]===tab)||[tab,tab])[1];
  const trail=tab==="goals"&&window.goalArea?window.goalArea.crumbs():null;
  where=h("nav",{class:"b-row","aria-label":"Where you are"},h("button",{"data-key":"back",onclick:()=>go("bridge")},"← Bridge ",trail&&trail.length>2?null:kbd("Esc")),
   trail?trail.map(([text,act],i)=>[i?h("span",{class:"muted"},"/"):null,act?h("button",{class:"link","data-key":"crumb-"+i,onclick:act},text):h("span",{class:"muted"},text)]):h("span",{class:"muted"},area===name||area==="Memory"?area:area+" / "+name))}
 if(head.classList)head.classList[status&&status.sync.running?"add":"remove"]("syncing");
 syncEnd(head);
 head.replaceChildren();add(head,[h("span",{class:"brand"},window.g2Face("header"),"G2 · BRIDGE"),where,h("span",{class:"spacer"}),headerTools()]);
 refocus(head,had)};

// ---- Find anything: tasks, then areas, then views, then goals, objects and rooms
function index(){
 const out=[["Label new pictures","Task",()=>go("label")],["Wall pictures to label","Task",()=>go("wlabel")],
  ["G2's suggestion","Task",()=>window.goalArea?.openSuggestion()],["Lessons to review","Task",()=>window.goalArea?.openLessons()],
  ["Recognition: objects and rooms","Area",()=>go("recognition")],["Memory","Area",()=>go("facts")],["Sync","Status",()=>go("sync")],["Trash","Status",()=>go("trash")],["Add fact","Task",()=>go("facts",{add:true})],
  ["Browse walls","View",()=>go("recognition",{at:"walls"})],["Calibration pictures","View",()=>go("recognition",{at:"calibration"})],["Rooms","View",()=>go("recognition",{at:"rooms"})]];
 for(const [k,n] of TABS)if(!["trash","sync","label","wlabel","recognition"].includes(k))out.push([n,"View",()=>go(k)]);       // those are listed above
 out.push(["Bridge","View",()=>go("bridge")]);
 for(const f of factTexts)out.push([f.fact,"Fact",()=>go("facts",{q:f.fact})]);
 const data=stale&&listed||over;
 if(data&&!data.error){const over=data;
  if(!over.goals.error)for(const g of over.goals.goals)out.push([short(g),"Goal",()=>go("goals",{goal:g.id}),g.title]);
  if(!over.pictures.error)for(const o of over.pictures.objects)out.push([o.name,"Object",()=>go("recognition",{folder:o.folder,as:o.name})]);
  if(!over.rooms.error)for(const r of over.rooms.names)out.push([r,"Room",()=>go("recognition",{room:r,at:"rooms"})])}
 return out}

let factTexts=[],listed=null;
function search(){
 if(document.querySelector("dialog[open]"))return;
 factTexts=[];listed=null;
 const was=document.activeElement,key=(was&&was.dataset&&was.dataset.key)||"find";
 const input=h("input",{type:"search",placeholder:"Goal, object, room, fact, view or task","aria-label":"Find anything",autocomplete:"off",autofocus:true});
 const list=h("div",{class:"sugg"});let hi=0,found=[],picked=false;
 const d=h("dialog",{"aria-label":"Find anything"});
 const pick=i=>{const r=found[i];if(!r)return;picked=true;d.close();from(key);r[2]()};
 const paint=()=>{const q=input.value.trim().toLowerCase();found=index().filter(r=>!q||[r[0],r[1],r[3]||""].some(t=>t.toLowerCase().includes(q)));hi=Math.max(0,Math.min(hi,found.length-1));
  list.replaceChildren();add(list,[found.length?found.map((r,i)=>h("button",{"aria-selected":String(i===hi),tabindex:"-1",onclick:()=>pick(i)},h("span",{},r[0]),h("span",{class:"muted"},r[1]))):h("p",{class:"muted"},"Nothing matches.")]);
  const cur=found.length&&list.children&&list.children[hi];if(cur&&cur.scrollIntoView)cur.scrollIntoView({block:"nearest"})};
 input.addEventListener("input",()=>{hi=0;paint()});
 input.addEventListener("keydown",e=>{
  if(e.key==="ArrowDown"){hi=Math.min(found.length-1,hi+1);paint();e.preventDefault()}
  else if(e.key==="ArrowUp"){hi=Math.max(0,hi-1);paint();e.preventDefault()}
  else if(e.key==="Enter"){e.preventDefault();e.stopPropagation();pick(hi)}
  else if(e.key==="Escape"){e.preventDefault();e.stopPropagation();d.close()}});
 d.addEventListener("close",()=>{d.remove();if(!picked&&was&&was.isConnected)was.focus()});
 add(d,[h("h3",{},"Find anything"),input,list,h("p",{class:"muted small"},kbd("↑")," ",kbd("↓")," choose · ",kbd("Return")," open · ",kbd("Esc")," close"),h("div",{class:"dlgfoot"},h("button",{onclick:()=>d.close()},"Close"))]);
 document.body.appendChild(d);paint();d.showModal();input.focus();
 const repaint=change=>{const sel=found[hi];change();paint();
  const at=sel?found.findIndex(r=>r[0]===sel[0]&&r[1]===sel[1]):-1;if(at>0&&at!==hi){hi=at;paint()}};
 api("/api/list?kind=facts").then(got=>{if(d.isConnected&&Array.isArray(got))repaint(()=>{factTexts=got})}).catch(()=>{});
 api("/api/overview").then(got=>{if(!d.isConnected||got.error)return;repaint(()=>{if(stale)listed=got;else over=got})}).catch(()=>{})}

// the header's height, for what has to stay clear of it; none once it scrolls away with the page (narrow windows)
if(window.ResizeObserver)new ResizeObserver(()=>{const t=$("#top");document.documentElement.style.setProperty("--headh",getComputedStyle(t).position!=="sticky"?"0px":t.offsetHeight+"px")}).observe($("#top"));
window.refreshHeader=refreshHeader;
window.dom={h,s,add,kbd,plural,pct,day};window.words={outcome:word,ended};window.lessonKeeps={all:keptLessons,add:keepLesson};
window.bridge={show:show_,leave:()=>{stale=true},search,from,returned,dial,short,goalIds:()=>over&&!over.error&&!over.goals.error?over.goals.goals.map(g=>g.id):[]};
window.addEventListener("resize",()=>{clearTimeout(window.brt);window.brt=setTimeout(()=>{if(tab==="bridge"&&over)draw()},200)});
})();
