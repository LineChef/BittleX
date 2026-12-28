"""The review page's HTML, with the scripts and styles from tools/g2_*_ui.js and .css put in (tools/g2_review.py serves it)."""
from __future__ import annotations

from pathlib import Path


PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>G2 Review · Bridge</title>
<style>
:root{--bg:#080d18;--surface:#101a2d;--ink:#ebf1ff;--ink2:#cdd8ef;--muted:#a9b8d6;--line:#2b3d61;--accent:#62d4ff;--x:#ff9b94;--xbg:#3b1a17;--ok:#6fe3a4;color-scheme:dark}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
.wrap{max-width:980px;margin:0 auto;padding:20px 16px 80px}
button{font:inherit;cursor:pointer}
.btn{border:1px solid var(--line);background:var(--surface);color:var(--ink);border-radius:6px;padding:6px 12px}
@keyframes syncpulse{0%,100%{opacity:.45}50%{opacity:1}}.syncpulse{animation:syncpulse 1.1s ease-in-out infinite}.toast{z-index:30;position:fixed;left:50%;bottom:10px;transform:translateX(-50%);background:var(--ink);color:var(--bg);padding:10px 16px;border-radius:10px;font-weight:600;display:none;gap:12px;align-items:center;width:max-content;max-width:min(620px,90vw);box-sizing:border-box}
/* the message never lies over a button: in a dialog it takes its own line at the end, and on a page there is room to scroll everything above it */
dialog .toast{position:static;transform:none;margin:12px auto 0;max-width:100%}body:has(>.toast[style*=flex]){padding-bottom:96px}
.toast button{font:inherit;cursor:pointer;background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:8px;padding:6px 12px}
.toast .tline{position:absolute;left:10px;right:10px;bottom:2px;height:3px;border-radius:2px;background:var(--bg);opacity:.6;transform:scaleX(0);transform-origin:left;pointer-events:none}
/*BRIDGE_CSS*/
/*LABEL_CSS*/
/*RECOG_CSS*/
</style></head><body><header class="top" id="top"></header><main id="bridge"></main><div class="wrap" id="view" hidden>
<div id="list"></div></div>
<div class="toast" id="toast"><span id="toastmsg"></span><button id="undo">Undo</button><i class="tline" aria-hidden="true"></i></div>
<script>
/*MOTION_UI*/
const TOKEN="__TOKEN__";const TABS=[["facts","Facts"],["exchanges","Conversations"],["observations","Observations"],["goals","Goals"],["sync","Sync"],["trash","Trash"],["recognition","Recognition"],["label","Label new pictures"],["wlabel","Label wall pictures"]];
let data=[],undoFn=null,timer=null;
let tab="bridge";      // startViews reads the address
const $=s=>document.querySelector(s);
async function api(path,body){const o=body===undefined?{headers:{"X-G2-Token":TOKEN}}:{method:"POST",headers:{"X-G2-Token":TOKEN,"Content-Type":"application/json"},body:JSON.stringify(body)};
 const r=await fetch(path,o);const raw=await r.text();let j;try{j=JSON.parse(raw)}catch(e){if(r.status===403||/bad token/i.test(raw)){setTimeout(()=>location.reload(),1500);throw new Error("this page is out of date (the review server was restarted): reloading")}throw new Error(raw.slice(0,120)||r.statusText)}
 if(!r.ok||j.error)throw Object.assign(new Error(j.error||r.statusText),{plain:j.plain});return j}
// the page's own refusals are whole sentences; anything else is marked as a failure
function failed(e){const m=String(e.message||e);return e.plain?m.charAt(0).toUpperCase()+m.slice(1):"Failed: "+m}
// after a delete: the pictures that stayed, by name, and why
function notDeleted(got){const r=got.refused||[],n=r.length,left=got.failed||0;
 return(n?" Not deleted: "+r.join(", ")+". "+(n===1?"An older picture with the same name is":"Older pictures with the same names are")+" already in the Trash. To delete "+(n===1?"this one":"these")+", the Trash has to be emptied first, which erases everything in it for good.":"")+
  (left?" "+left+(left===1?" picture":" pictures")+" could not be moved and "+(left===1?"is":"are")+" still here.":"")}
function el(tag,cls,text){const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e}
function toast(msg,undo){clearTimeout(window.ct);window.ct=setTimeout(()=>window.refreshHeader(),1500);toastBox.querySelector("#toastmsg").textContent=msg;undoFn=undo||null;toastBox.querySelector("#undo").style.display=undo?"":"none";toastBox.style.display="flex";placeToast();clearTimeout(timer);showToast(!!undo)}
const toastBox=$("#toast");
// a new message rises in, with a line that runs out as long as Undo stays. Started here and nowhere else: a message that is only moved does not play again
let toastMoves=[];
function showToast(undo){for(const a of toastMoves)a.cancel();const m=window.motion;
 toastMoves=m?[m.play(toastBox,[{opacity:0,translate:"0 8px"},{opacity:1,translate:"0 0"}],180),undo?m.play(toastBox.querySelector(".tline"),[{transform:"scaleX(1)"},{transform:"scaleX(0)"}],9000):null].filter(Boolean):[];
 timer=setTimeout(leaveToast,9000)}
function leaveToast(){const gone=()=>{toastBox.style.display="none"};const a=window.motion&&window.motion.play(toastBox,[{opacity:1},{opacity:0}],120);
 if(!a)return gone();toastMoves.push(a);a.onfinish=gone;timer=setTimeout(gone,150)}
// an open dialog makes everything outside it dim and out of reach: the message with Undo moves into the dialog on top, and back when it closes
function placeToast(){const host=[...document.querySelectorAll("dialog[open]")].pop()||document.body;const foot=host.querySelector(':scope>.dlgfoot');if(toastBox.parentNode!==host||foot&&toastBox.nextElementSibling!==foot)host.insertBefore(toastBox,foot)}
document.addEventListener("close",placeToast,true);
new MutationObserver(()=>{if(!toastBox.isConnected)placeToast()}).observe(document.body,{childList:true,subtree:true});     // a dialog that redraws itself takes the message out with it: it goes straight back
let undoFrom=null;toastBox.addEventListener("focusin",e=>{if(e.relatedTarget&&!toastBox.contains(e.relatedTarget))undoFrom=e.relatedTarget.dataset.key||null});
// Undo keeps the page where it was and gives the focus back to what had it. An undo that has already redrawn what it changed returns false.
$("#undo").onclick=async()=>{if(!undoFn)return;const y=window.scrollY,was=document.activeElement,key=was&&was!==document.body&&!toastBox.contains(was)?was.dataset.key:undoFrom;let again=true;
 try{const r=await undoFn();again=r!==false&&typeof r!=="string";toast(typeof r==="string"?r:"Restored")}catch(e){toast("Could not restore: "+e.message)}
 if(again){await load();window.scrollTo(0,y)}
 const back=key&&[...document.querySelectorAll("[data-key]")].find(x=>x.dataset.key===key);if(back)back.focus({preventScroll:true})};
const TAB=Math.random().toString(36).slice(2);const beat=()=>{api("/api/hb",{id:TAB}).catch(()=>{})};beat();setInterval(beat,5000);       // tells the server this tab is open; closing the tab stops the server
addEventListener("pageshow",beat);addEventListener("pagehide",()=>{try{navigator.sendBeacon("/api/bye?t="+encodeURIComponent(TOKEN)+"&id="+TAB)}catch(e){}});
async function showMic(){try{window.micInfo=await api("/api/mic",{on:false});if(window.drawHead)drawHead()}catch(e){}}
async function micOn(){try{await api("/api/mic",{on:true});toast("Wake word back on");showMic()}catch(e){toast(failed(e))}}
/*VIEWS_UI*/
/*BRIDGE_UI*/
/*GOALS_SERIES*/
/*GOALS_UI*/
/*MEMORY_UI*/
/*SYNC_UI*/
/*LABEL_UI*/
/*RECOG_UI*/
/*WALL_UI*/
function render(){if(!loadedIs(tab))return;if(tab==="goals")renderGoals($("#list"))}
startViews();showMic();setInterval(showMic,60000);
</script></body></html>"""
PAGE = PAGE.replace("/*GOALS_SERIES*/", (Path(__file__).resolve().parent / "g2_goals_series.js").read_text())          # the success-since-the-start numbers and chart, before the Goals tab code that uses them
PAGE = PAGE.replace("/*GOALS_UI*/", (Path(__file__).resolve().parent / "g2_goals_ui.js").read_text())          # the Goals area's drawing code lives in its own file
PAGE = PAGE.replace("/*MEMORY_UI*/", (Path(__file__).resolve().parent / "g2_memory_ui.js").read_text())          # the Memory page
PAGE = PAGE.replace("/*SYNC_UI*/", (Path(__file__).resolve().parent / "g2_sync_ui.js").read_text())              # the Sync and Trash dialogs


for _mark, _file in (("/*MOTION_UI*/", "g2_motion_ui.js"), ("/*BRIDGE_CSS*/", "g2_bridge_ui.css"), ("/*VIEWS_UI*/", "g2_views_ui.js"), ("/*BRIDGE_UI*/", "g2_bridge_ui.js"), ("/*LABEL_CSS*/", "g2_label_ui.css"), ("/*LABEL_UI*/", "g2_label_ui.js"),
                     ("/*RECOG_CSS*/", "g2_recog_ui.css"), ("/*RECOG_UI*/", "g2_recog_ui.js"), ("/*WALL_UI*/", "g2_wall_ui.js")):          # the first screen, and moving between it and the views
    PAGE = PAGE.replace(_mark, (Path(__file__).resolve().parent / _file).read_text())
