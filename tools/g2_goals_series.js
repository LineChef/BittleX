/* The line over every counted attempt of a goal (inserted into tools/g2_review.py's page at start-up, before the goal views). goalSeries() is plain arithmetic on the attempts of one goal (also run in node
   by the tests); goalChart() draws it: the share of the previous 50 attempts that succeeded, a tick per attempt, and where the floor, the hardware or the attachment changed, in words. */
(function(){
const BLOCK=50;
const MONTHS=["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
const day=d=>d?MONTHS[+d.slice(5,7)-1]+" "+(+d.slice(8,10)):"";
const PARTS={attachment:v=>v==="none"?"no attachment":v.replace(/_/g," ")+" on",floor:v=>v+" floor",hw:v=>{const m=String(v).match(/\d{4}-\d\d-\d\d/);return"hardware set of "+(m?day(m[0]):v)}};
const conditionWords=c=>Object.keys(PARTS).filter(k=>c&&c[k]).map(k=>PARTS[k](c[k])).join(", ");
const changed=(was,now)=>Object.keys(PARTS).filter(k=>(was||{})[k]!==(now||{})[k]&&(now||{})[k]).map(k=>PARTS[k](now[k])).join(", ");

// attempts: the goal's attempts in any order (counted ones only are used), oldest first after sorting by raw_time.
function goalSeries(attempts){
 const a=(attempts||[]).filter(x=>x.counted).slice().sort((p,q)=>String(p.raw_time||"").localeCompare(String(q.raw_time||"")));
 let sum=0;const changes=[];
 const points=a.map((x,i)=>{
  sum+=x.success?1:0;if(i>=BLOCK)sum-=a[i-BLOCK].success?1:0;
  if(i){const words=changed(a[i-1].conditions,x.conditions);if(words)changes.push({at:i,day:day(x.raw_time),words})}
  return {success:!!x.success,share:sum/Math.min(BLOCK,i+1),raw_time:x.raw_time}});
 return {points,n:a.length,changes}}

// W: how wide the chart is drawn, in its own units; as wide as its box up to 520, so that the words are never smaller than 12px
let fills=0;
function goalChart(series,W=520){
 const H=224,L=38,R=46,T=12,B=46,p=series.points,N=series.n;
 const NS="http://www.w3.org/2000/svg";
 const mk=(tag,at,text)=>{const e=document.createElementNS(NS,tag);for(const k in at)e.setAttribute(k,at[k]);if(text!==undefined)e.textContent=text;return e};
 const x=i=>L+(i/Math.max(1,N-1))*(W-L-R),y=q=>T+(1-q)*(H-T-B),end=p[N-1].share,wide=Math.max(1,(W-L-R)/N);
 const svg=mk("svg",{viewBox:"0 0 "+W+" "+H,width:"100%",role:"img","aria-label":"All "+N+" counted attempts, "+day(p[0].raw_time)+" to "+day(p[N-1].raw_time)+": share of the previous 50 that succeeded, ending at "+Math.round(end*100)+" percent"});
 const put=(tag,at,text)=>svg.appendChild(mk(tag,at,text));
 // a soft fill under the line, drawn first so that the 50% line and the rest lie over it
 const fill="goalfill"+(++fills),fade=put("defs",{}).appendChild(mk("linearGradient",{id:fill,x1:0,y1:0,x2:0,y2:1}));
 for(const [at,o] of[[0,.4],[1,0]])fade.appendChild(mk("stop",{offset:at,"stop-color":"var(--accent)","stop-opacity":o}));
 put("polygon",{points:x(0)+","+y(0)+" "+p.map((pt,i)=>x(i)+","+y(pt.share)).join(" ")+" "+x(N-1)+","+y(0),fill:"url(#"+fill+")"});
 for(const q of [0,.25,.5,.75,1]){put("line",{x1:L,x2:W-R,y1:y(q),y2:y(q),stroke:"var(--line)"});put("text",{x:L-6,y:y(q)+4,"text-anchor":"end"},q*100+"%")}
 p.forEach((pt,i)=>put("rect",{x:x(i)-wide/2,y:pt.success?H-36:H-29,width:wide,height:7,fill:pt.success?"var(--good)":"var(--bad)"}));
 for(const [i,anchor] of[[0,"start"],[Math.floor(N/2),"middle"],[N-1,"end"]])if(W>=400||anchor!=="middle")put("text",{x:x(i),y:H-6,"text-anchor":anchor},day(p[i].raw_time));
 let labeled=-1e9;svg.unlabeled=0;                                                               // words on the chart only where they do not run into each other; all of them are listed under it
 for(const c of series.changes){const at=x(c.at);
  put("line",{x1:at,x2:at,y1:T,y2:H-B-18,stroke:"var(--warn)","stroke-dasharray":"4 4"}).appendChild(mk("title",{},c.day+": "+c.words));
  if(at-labeled>=170&&at<W-R-120){put("text",{x:at+5,y:H-B-5},c.words);labeled=at}else svg.unlabeled++}
 const line=(from,to)=>p.slice(from,to).map((pt,k)=>x(from+k)+","+y(pt.share)).join(" ");
 put("polyline",{points:line(0,BLOCK),fill:"none",stroke:"var(--accent)","stroke-width":1.5,"stroke-dasharray":"3 3"});
 if(N>=BLOCK)put("polyline",{points:line(BLOCK-1,N),fill:"none",stroke:"var(--accent)","stroke-width":2.5,"stroke-linejoin":"round"});
 put("circle",{cx:x(N-1),cy:y(end),r:4.5,fill:"var(--accent)"});
 put("text",{x:x(N-1)+8,y:y(end)+4,class:"v"},Math.round(end*100)+"%");
 return svg}

if(typeof window!=="undefined"){window.goalSeries=goalSeries;window.goalChart=goalChart;window.conditionWords=conditionWords}
if(typeof module!=="undefined")module.exports={goalSeries,conditionWords};
})();
