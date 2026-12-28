/* The shared part of the page's motion (inserted into tools/g2_review.py's page before every other script). Motion is only ever a way of showing something: it is skipped in a tab that is not
   looked at and when the Mac asks for reduced motion, and what is on the page afterwards is the same as without it. Callers work without this file (window.motion&&...). */
(function(){
const used=new Set(),shown=new Map(),counting=new WeakMap();
const hidden=()=>document.visibilityState==="hidden";
function on(){return !hidden()&&!(window.matchMedia&&window.matchMedia("(prefers-reduced-motion: reduce)").matches)}
// an element is never left as the last frame drew it: a fill that holds after the end is taken off
function play(el,frames,opts){if(!on()||!el||typeof el.animate!=="function")return null;
 if(opts&&(opts.fill==="forwards"||opts.fill==="both"))opts={...opts,fill:opts.fill==="both"?"backwards":"none"};
 try{return el.animate(frames,opts)}catch(e){return null}}
function once(key){if(used.has(key)||hidden())return false;used.add(key);return true}
// the value shown before, when this one differs. A hidden tab remembers nothing, so the change is pointed out when the page is looked at again
function changed(key,value){if(hidden())return null;
 const had=shown.has(key),before=shown.get(key);shown.set(key,value);return had&&before!==value?before:null}
// The numbers run in a part a screen reader passes over; beside it, out of sight, the final text is there from the start
function count(el,from,to,ms,format){if(!el)return;
 const say=format||String,end=say(to),mine={};counting.set(el,mine);
 if(!on()||!(ms>0)||from===to||!Number.isFinite(from)||!Number.isFinite(to)||!window.requestAnimationFrame||!el.replaceChildren){el.textContent=end;return}
 const whole=Number.isInteger(from)&&Number.isInteger(to),at=v=>say(whole?Math.round(v):v);
 const run=document.createElement("span"),read=document.createElement("span");
 run.setAttribute("aria-hidden","true");run.textContent=at(from);read.textContent=end;
 read.style.cssText="position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap";
 el.replaceChildren(run,read);
 let start=null;
 const ours=()=>counting.get(el)===mine&&run.parentNode===el;          // not when another count, or a redraw, has taken the element over
 const finish=()=>{if(ours())el.textContent=end};
 const step=now=>{if(!ours())return;if(start===null)start=now;
  const part=Math.max(0,(now-start)/ms);if(part>=1||!on())return finish();
  run.textContent=at(from+(to-from)*(1-(1-part)*(1-part)));window.requestAnimationFrame(step)};
 window.requestAnimationFrame(step);
 setTimeout(finish,ms+100)}          // ends even where frames stop coming
// for a number that left the page: when it comes back it is new
const forget=key=>{shown.delete(key)};
window.motion={on,play,once,changed,count,forget};
})();
