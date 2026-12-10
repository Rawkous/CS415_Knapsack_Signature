#!/usr/bin/env python3
"""Wine truck planner: the signature task's demonstration page.

    python3 signature/wine_web.py              serve http://127.0.0.1:8000 (Ctrl+C to stop)
    python3 signature/wine_web.py --port 8765  serve on a port of your choice
    python3 signature/wine_web.py --check      plan the default shipment and list the edge-case presets, then exit

The page has two steps:

  1. Shipment       choose the number of cases N and the one-way distance D, or fill them in from an
                    edge-case button: sizes where greedy needs another truck, and sizes whose outcome
                    changes with the distance (from the saved edge scans, narrowed to the miles where the outcome flips: EdgeCache.presets).
  2. Dispatch plan  all five project algorithms plan the delivery (wine_dispatch.py). The page leads
                    with the best dispatch: one panel when DP and greedy load the trucks the same, or
                    two when they differ (the fullest fill, and the greedy plan with the fewest
                    operations). Each shows the algorithm, its operations and table cells, the trucks
                    and a per-truck table. Below, the delivery results: one table for the DP methods
                    and one for greedy, sortable by operations or table cells.

The page sends inputs to /api/planner/* and draws what comes back; every number is computed in
Python. `make web-setup` builds ./p3 and the wine catalog and scans the edge cases ahead of time;
`make web` does that and starts this server. If port 8000 is busy and no --port was given, the
next free port is used.
"""
import errno
import json
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import wine_dispatch_config as cfg
from wine_dispatch import PlannerError, PlannerService, dollars, mix_words
from wine_edges import EdgeCache

HOST, PORT = "127.0.0.1", 8000
PORT_TRIES = 20  # ports tried after PORT when it is busy
IMAGES = Path(__file__).resolve().parent / "images"
IMAGE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Wine truck planner</title>
<style>
:root{color-scheme:light;
--bg:#f5eee2;--surface:#fffaf1;--ink:#2b171d;--muted:#75635f;--line:#e2d5c3;
--wine:#7b1e3a;--wine-soft:#b0506c;--gold:#c58a2a;--vine:#4d7a3a;--empty:#ece2d2;
--tab:#7b1e3a;--on-tab:#fff6ea;--steel:#3b272d;
--serif:"Iowan Old Style","Palatino Linotype",Palatino,"Book Antiqua",Georgia,serif;
--sans:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;
--bg:#160d11;--surface:#21141a;--ink:#f4eadf;--muted:#ad9b9c;--line:#3b2831;
--wine:#a8355a;--wine-soft:#cf6585;--gold:#dba24a;--vine:#8fbf70;--empty:#2c1c23;
--tab:#7f2445;--on-tab:#fbeee6;--steel:#8d7b7d}}
*{box-sizing:border-box}
[hidden]{display:none!important}
body{margin:0;font:15px/1.5 var(--sans);color:var(--ink);background:var(--bg)}
header.top{color:#fff6ea;background:#2a1118 center 40%/cover no-repeat;
background-image:linear-gradient(90deg,rgba(22,9,13,.94) 0%,rgba(22,9,13,.72) 55%,rgba(22,9,13,.4) 100%),url(/images/sonoma-road.jpg)}
header .in,main{width:min(1120px,100% - 2rem);margin:0 auto}
header .in{padding:22px 0 20px}
.eyebrow{margin:0;font-size:12px;letter-spacing:.16em;text-transform:uppercase;color:#f6c66d}
h1{font:600 clamp(26px,3.6vw,38px)/1.1 var(--serif);margin:4px 0 6px}
.lede{margin:0;max-width:76ch;color:rgba(255,246,234,.88)}
main{padding:18px 0 48px}
h2{font:600 clamp(18px,2.1vw,21px)/1.25 var(--serif);margin:0 0 12px}
h3{font:600 16px/1.3 var(--serif);margin:18px 0 6px}
.muted,.foot{color:var(--muted)}
.foot{font-size:13px;margin:10px 0 0;max-width:96ch}
code{font-size:.92em}
.steps{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-bottom:16px}
.steps button{font:inherit;text-align:left;cursor:pointer;color:var(--ink);background:var(--surface);
border:1px solid var(--line);border-top:4px solid var(--line);border-radius:4px 4px 12px 12px;padding:9px 12px 10px}
.steps button b{display:block;font:600 18px/1.2 var(--serif)}
.steps button small{display:block;font-size:12px;color:var(--muted)}
.steps button[aria-current=step]{background:var(--tab);border-color:var(--tab);color:var(--on-tab)}
.steps button[aria-current=step] small{color:inherit;opacity:.8}
.steps button.done{border-top-color:var(--vine)}
.steps button:disabled{cursor:not-allowed;opacity:.5}
.steps button:focus-visible,.btn:focus-visible,.preset:focus-visible,.sort:focus-visible{outline:2px solid var(--gold);outline-offset:2px}
.panel{background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:clamp(14px,2.2vw,22px);margin-bottom:14px}
.label{font-size:11.5px;letter-spacing:.1em;text-transform:uppercase;color:var(--muted);margin:0 0 6px}
.form{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(220px,100%),1fr));gap:12px 16px;align-items:end}
.form label{display:grid;gap:6px;font-size:13px;color:var(--muted)}
.form input{font:inherit;font-size:18px;font-variant-numeric:tabular-nums;color:var(--ink);background:var(--bg);
border:1px solid var(--line);border-radius:10px;padding:10px 12px;width:100%;min-width:0}
.form input:focus-visible{outline:2px solid var(--gold);outline-offset:1px}
.form input[aria-invalid=true]{border-color:var(--wine-soft);box-shadow:inset 0 0 0 1px var(--wine-soft)}
.btn{font:inherit;font-weight:600;cursor:pointer;border-radius:10px;padding:10px 16px;min-height:44px;
border:1px solid var(--line);background:var(--surface);color:var(--ink)}
.btn:hover:not(:disabled){border-color:var(--wine-soft)}
.btn.primary{background:var(--tab);border-color:var(--tab);color:var(--on-tab)}
.btn:disabled{opacity:.5;cursor:not-allowed}
.actions{display:flex;flex-wrap:wrap;gap:10px;margin:6px 0 4px}
.alert{background:var(--surface);border:1px solid var(--line);border-left:4px solid var(--wine-soft);border-radius:12px;
padding:12px 16px;margin:12px 0}
.alert.info{border-left-color:var(--gold)}
.alert p{margin:4px 0}
pre.cmd{margin:8px 0;padding:8px 12px;border-radius:10px;background:var(--bg);border:1px solid var(--line);overflow-x:auto}
.busy{display:flex;align-items:center;gap:12px;color:var(--muted);margin:12px 0 0}
.busy::before{content:"";width:18px;height:18px;border-radius:50%;border:2px solid var(--line);border-top-color:var(--wine);
animation:spin .8s linear infinite;flex:none}
@keyframes spin{to{transform:rotate(360deg)}}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 12px}
.chip{display:inline-flex;align-items:center;gap:6px;padding:3px 10px;border-radius:999px;border:1px solid var(--line);
background:var(--surface);font-size:13px;font-variant-numeric:tabular-nums}
.chip b{font-family:var(--serif);font-size:15px}
.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{padding:8px 9px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}
th{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);font-weight:500;vertical-align:bottom}
th:first-child,td:first-child,th.l,td.l{text-align:left}
tbody tr:last-child td{border-bottom:0}
tfoot td{font-weight:600;border-top:2px solid var(--line);border-bottom:0}
tr.win td{font-weight:600}tr.win td:first-child{box-shadow:inset 3px 0 0 var(--wine)}
td .sub{display:block;font-size:12px;color:var(--muted);font-weight:400}
.dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:7px;background:var(--wine)}
.dot.g{background:var(--gold)}
.sort{font:inherit;letter-spacing:inherit;text-transform:inherit;color:inherit;background:none;border:0;padding:0;cursor:pointer;
text-decoration:underline dotted;text-underline-offset:3px}
th[aria-sort=ascending]{color:var(--ink)}
/* Edge-case presets */
.presets{margin-top:16px;padding-top:14px;border-top:1px solid var(--line)}
.presets h3{margin-top:0}
.pgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(340px,100%),1fr));gap:12px 24px}
.pbtns{display:flex;flex-wrap:wrap;gap:6px}
.prow{display:grid;grid-template-columns:88px repeat(2,minmax(0,1fr));gap:6px;align-items:stretch;margin-bottom:6px}
.prow>span{align-self:center;font-weight:600;font-variant-numeric:tabular-nums;font-size:13.5px}
.preset{font:inherit;font-size:13px;line-height:1.3;text-align:left;cursor:pointer;color:var(--ink);background:var(--bg);
border:1px solid var(--line);border-radius:10px;padding:6px 10px}
.preset b{display:block;font-variant-numeric:tabular-nums}
.preset small{display:block;color:var(--muted);font-size:12px}
.preset:hover{border-color:var(--wine-soft)}
.preset[aria-pressed=true]{border-color:var(--wine);box-shadow:inset 0 0 0 1px var(--wine)}
/* Best dispatch */
.bests{display:grid;gap:0 14px}
.bests.two{grid-template-columns:repeat(auto-fit,minmax(min(520px,100%),1fr))}
.best th{white-space:normal}.best th,.best td{padding:7px}
.best{border-left:4px solid var(--vine)}
.best.g{border-left-color:var(--gold)}
.algo{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 16px;margin:-4px 0 12px}
.algo .name{font:600 clamp(19px,2.2vw,23px)/1.2 var(--serif)}
.algo .stat{font-size:13.5px;color:var(--muted);font-variant-numeric:tabular-nums}
.algo .stat b{color:var(--ink);font-weight:600}
.algo .unit{flex-basis:100%;font-size:12px;color:var(--muted)}
td .unit{display:block;font-size:11.5px;color:var(--muted);white-space:normal}
/* Small trucks: one per dispatch, drawn to their own size class; blocks are cargo groups. */
.fleet{display:flex;flex-wrap:wrap;gap:12px 16px;align-items:flex-end}
.best .fleet{margin:0 0 10px}
.mt{margin:0;display:flex;flex-direction:column;align-items:flex-start;min-width:0}
.mt svg{display:block;max-width:100%;height:auto;overflow:visible}
.mt figcaption{font-size:12px;line-height:1.3;color:var(--muted);margin-top:3px;font-variant-numeric:tabular-nums}
.mt figcaption b{color:var(--ink);font-weight:600}
td .fleet{gap:6px 10px;flex-wrap:nowrap}
.mt .bay{fill:var(--empty);stroke:var(--muted);stroke-width:1}
.mt .crate{fill:var(--wine)}.mt .crate.sp{fill:var(--gold)}.mt .crate:hover{fill:var(--wine-soft)}
.mt .free{fill:url(#hatch)}
.hatchline{stroke:var(--muted);stroke-width:1.3;opacity:.6}
.mt .cab{fill:var(--wine)}.mt .glass{fill:var(--surface);opacity:.85}
.mt .steel{fill:var(--steel)}.mt .hub{fill:var(--surface)}
.legend{display:flex;flex-wrap:wrap;gap:4px 16px;font-size:12.5px;color:var(--muted);margin:10px 0 0}
.sw{display:inline-block;width:11px;height:11px;border-radius:2px;margin-right:6px;vertical-align:-1px}
.sw.w{background:var(--wine)}.sw.o{background:var(--gold)}.sw.e{background:var(--empty);border:1px solid var(--muted)}
@media (max-width:820px){th,td{padding:7px 6px;font-size:13.5px}.steps button b{font-size:16px}}
@media (prefers-reduced-motion:reduce){*,*::before{animation:none!important}}
</style></head><body>
<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>
<pattern id="hatch" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
<line class="hatchline" x1="0" y1="0" x2="0" y2="5"/></pattern></defs></svg>
<header class="top"><div class="in">
<p class="eyebrow">CS415 &middot; Knapsack signature &middot; Wine truck planner</p>
<h1>Ship wine cases: which trucks, how full, at what cost?</h1>
<p class="lede">Enter a number of cases and a one-way distance. The project's five knapsack algorithms load the trucks
through our own <code>./p3</code>, and the page shows the best dispatch and how each algorithm did.</p>
</div></header>
<main>
<nav class="steps" id="steps" aria-label="Planner steps">
<button data-step="shipment"><b>1 &middot; Shipment</b><small id="note-shipment">Cases and distance</small></button>
<button data-step="results"><b>2 &middot; Dispatch plan</b><small id="note-results">Needs a shipment</small></button>
</nav>
<div id="alert"></div>

<section id="step-shipment">
<div class="panel"><h2>Shipment</h2>
<form id="shipForm" class="form" novalidate>
<label for="inCases">Wine cases to ship, N<input id="inCases" type="number" inputmode="numeric" min="1" step="1" required></label>
<label for="inMiles">One-way distance, D (miles)<input id="inMiles" type="number" inputmode="decimal" min="0" step="any" required></label>
<button class="btn primary" id="shipBtn" type="submit">Plan the shipment</button>
</form>
<div id="shipErr" role="alert"></div>
<p class="busy" id="shipBusy" role="status" hidden>Loading the trucks with all five algorithms&hellip;</p>
<div class="presets" id="presets" hidden></div>
</div>
<div class="panel"><h2>The fleet</h2><div class="fleet" id="fleet"></div></div>
</section>

<section id="step-results" hidden></section>

<p class="foot">The header picture is an AI-generated illustration, not a photograph. This page and its planner were
built with AI assistance as part of the signature extension; the five algorithms are the project's own C++ solvers,
unchanged. Truck figures are simulation parameters, not quotes.</p>
</main>
<script>
const $ = id => document.getElementById(id);
const fmt = x => Number(x).toLocaleString("en-US");
const esc = s => String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const cents = c => c == null ? "n/a" : (c < 0 ? "&minus;" : "") + "$" + (Math.abs(c) / 100).toLocaleString("en-US",
  {minimumFractionDigits:2, maximumFractionDigits:2});
const kg = x => fmt(x) + " kg";
const plural = (n, w, many) => `${fmt(n)} ${n === 1 ? w : (many || w + "s")}`;
const ORDER = ["semi", "large", "small", "van"];
const S = {setup:null, step:"shipment", plan:null, busy:false, seq:0, sort:{dp:"order", greedy:"order"}};
const vehicle = key => S.setup.config.vehicles.find(v => v.key === key);
const vehWord = (key, n) => { const w = vehicle(key).short.toLowerCase(); return n === 1 ? w : w + (w.endsWith("x") ? "es" : "s"); };
const mixText = c => ORDER.filter(k => c[k]).map(k => `${c[k]} ${vehWord(k, c[k])}`).join(" + ") || "no vehicle";
const greedy = m => m.startsWith("2");
const topOf = T => T.best && T.methods.find(r => r.method === T.best.method);
const opsOf = r => r.accounting.solver_ops_plan;     // the calls that loaded the plan's trucks
const cellsOf = r => r.accounting.cells_plan || 0;   // table cells those calls filled

async function api(path, body){
  let res, data = null;
  try {
    res = await fetch(path, body ? {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)} : {});
  } catch (e) {
    throw {message:"The planner server did not answer. Check that wine_web.py is still running, then try again."};
  }
  try { data = await res.json(); } catch (e) { data = null; }
  if (!res.ok || !data || data.error) throw (data && data.error) || {message:`The server answered ${res.status} without details.`};
  return data;
}
const alertBox = (err, title, retry) => `<div class="alert"><h3>${esc(title)}</h3><p>${esc(err.message || String(err))}</p>
  ${err.hint ? `<p class="muted">${esc(err.hint)}</p>` : ""}
  ${retry ? `<p><button class="btn" type="button" data-retry="${retry}">Try again</button></p>` : ""}</div>`;

// ------------------------------------------------------------------ small trucks
// One drawing per dispatch, at a fixed size per vehicle class so a semi reads bigger than a van.
// Blocks inside are cargo groups, as wide as their share of that vehicle's payload.
const SIZE = {van:{box:52, cab:22}, small:{box:78, cab:26}, large:{box:100, cab:28}, semi:{box:136, cab:32}};
function miniTruck(key, payload, orders, opts = {}){
  const s = SIZE[key], top = 3, bh = 26, x0 = 2, bw = s.box, scale = bw / payload;
  let x = x0, crates = "";
  orders.slice().sort((a, b) => b.kg - a.kg || (a.id < b.id ? -1 : 1)).forEach(o => {
    const w = o.kg * scale;
    crates += `<rect class="crate${o.cat === "sparkling" ? " sp" : ""}" x="${x.toFixed(2)}" y="${top}"
      width="${Math.max(w - (w > 2 ? .5 : 0), .4).toFixed(2)}" height="${bh}"><title>${esc(o.id)}: ${fmt(o.kg)} kg, ${o.cat}</title></rect>`;
    x += w;
  });
  const used = orders.reduce((t, o) => t + o.kg, 0), end = x0 + bw;
  // Any unused payload stays visible: at least a 1.5 px sliver, even when it is a few kg on a semi.
  const fx = used < payload ? Math.min(x, end - 1.5) : end;
  const free = end - fx > 0 ? `<rect class="free" x="${fx.toFixed(2)}" y="${top}" width="${(end - fx).toFixed(2)}" height="${bh}"/>` : "";
  const gap = key === "semi" ? 6 : 2, cx = end + gap, cw = s.cab, base = top + bh;
  const cab = `<path class="cab" d="M${cx} ${base + 1}V${top + 9}q0-4 4-4h${cw - 12}l${8} ${9}v${bh - 13}z"/>
    <path class="glass" d="M${cx + 3} ${top + 9}h${cw - 14}l${6} ${7}h${-(cw - 8)}z"/>`;
  const hitch = key === "semi" ? `<rect class="steel" x="${end - 2}" y="${base - 2}" width="${gap + 4}" height="3"/>` : "";
  const chassis = `<rect class="steel" x="${x0}" y="${base + 1}" width="${cx + cw - x0}" height="3" rx="1"/>`;
  const wheels = {van:[x0 + 10, cx + cw - 8], small:[x0 + 12, cx + cw - 9], large:[x0 + 12, x0 + 24, cx + cw - 9],
    semi:[end - 26, end - 14, cx + 9, cx + cw - 8]}[key];
  const W = cx + cw + 2, H = base + 12;
  const label = `${vehicle(key).short}: ${fmt(used)} of ${fmt(payload)} kg`;
  return `<figure class="mt"><svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img"
    aria-label="${esc(label)}"><rect class="bay" x="${x0 - .5}" y="${top - .5}" width="${bw + 1}" height="${bh + 1}" rx="2"/>
    ${crates}${free}${hitch}${cab}${chassis}${wheels.map(c => `<circle class="steel" cx="${c}" cy="${base + 6}" r="4.5"/>
    <circle class="hub" cx="${c}" cy="${base + 6}" r="1.6"/>`).join("")}<title>${esc(label)}</title></svg>
    <figcaption><b>${esc(vehicle(key).short)}</b> ${opts.caption != null ? opts.caption : pctText(used, payload)}</figcaption></figure>`;
}
// Same rule as wine_numbers.percent: 100% only when exactly full, 0% only when exactly empty
// (20,403 of 20,411 kg is 99.96%, shown as 99.9%; 1 kg of a 20,411 kg semi is shown as <0.1%).
function pctText(part, whole){
  if (part >= whole) return "100%";
  if (part <= 0) return "0%";
  const tenths = Math.round(1000 * part / whole);
  return tenths >= 1000 ? "99.9%" : tenths <= 0 ? "<0.1%" : `${(tenths / 10).toFixed(1)}%`;
}
const truckRow = (trips, info) => trips.map(t => miniTruck(t.vehicle, t.payload_kg, t.order_ids.map(info))).join("");
const legend = () => `<div class="legend"><span><i class="sw w"></i>still wine group</span>
  <span><i class="sw o"></i>sparkling group</span><span><i class="sw e"></i>unused payload</span></div>`;

// ------------------------------------------------------------------ steps
function canEnter(step){ return step === "shipment" || !!S.plan; }
function nav(step){ if (location.hash === "#" + step) show(step); else location.hash = step; }
function show(step){
  if (!["shipment", "results"].includes(step) || !canEnter(step)) step = "shipment";
  const moved = S.step !== step;
  S.step = step;
  ["shipment", "results"].forEach(k => { $("step-" + k).hidden = k !== step; });
  updateSteps();
  if (step === "results") renderResults();
  if (moved) window.scrollTo({top: 0});
}
function updateSteps(){
  const P = S.plan, sc = P && P.scenario, top = P && topOf(P.travel);
  const notes = {
    shipment: sc ? `${fmt(sc.cases)} cases &middot; ${fmt(+sc.miles)} mi` : "Cases and distance",
    results: S.busy ? "Planning&hellip;" : P ? (top ? `${cents(top.plan.cost_cents)} &middot; ${mixText(top.plan.counts)}` : "No plan") : "Needs a shipment",
  };
  document.querySelectorAll("#steps button").forEach(b => {
    const step = b.dataset.step;
    b.disabled = !canEnter(step);
    if (step === S.step) b.setAttribute("aria-current", "step"); else b.removeAttribute("aria-current");
    b.classList.toggle("done", !!P);
    $("note-" + step).innerHTML = notes[step];
  });
}
$("steps").onclick = e => { const b = e.target.closest("button"); if (b && !b.disabled) nav(b.dataset.step); };
addEventListener("hashchange", () => show(location.hash.slice(1) || "shipment"));
document.addEventListener("click", e => {
  const go = e.target.closest("[data-go]");
  if (go) { nav(go.dataset.go); return; }
  const retry = e.target.closest("[data-retry]");
  if (retry) { loadSetup(); return; }
  const sort = e.target.closest("[data-sort]");
  if (sort) { const [fam, key] = sort.dataset.sort.split(":"); S.sort[fam] = key; renderResults(); return; }
  const pre = e.target.closest("[data-preset]");
  if (pre) {
    $("inCases").value = pre.dataset.cases; $("inMiles").value = pre.dataset.miles;
    fieldError(null); markPreset(); $("shipBtn").focus();
  }
});

// ------------------------------------------------------------------ step 1: shipment
async function loadSetup(){
  $("alert").innerHTML = `<div class="panel"><p class="busy" role="status">Checking the wine catalog and the solver</p></div>`;
  try { S.setup = await api("/api/planner/setup"); }
  catch (err) { $("alert").innerHTML = alertBox(err, "The planner could not start", "setup"); return; }
  renderSetup();
}
const presetBtn = (p, head) => `<button type="button" class="preset" data-preset data-cases="${p.cases}" data-miles="${esc(p.miles)}"
  aria-pressed="false"><b>${head}</b><small>${esc(p.text)}</small></button>`;
function renderSetup(){
  const cat = S.setup.catalog, c = S.setup.config, lim = c.limits, P = S.setup.presets || {fill:[], distance:[]};
  if (!$("inCases").value) $("inCases").value = c.defaults.cases;
  if (!$("inMiles").value) $("inMiles").value = c.defaults.miles;
  $("inCases").max = lim.max_cases; $("inMiles").max = lim.max_miles;
  $("fleet").innerHTML = ORDER.map(k => { const v = vehicle(k);
    return miniTruck(k, v.payload_kg, [], {caption:`${kg(v.payload_kg)}<br>${v.mpg} mpg &middot; $${v.driver_per_hour}/h driver
      &middot; $${v.vehicle_per_mile.toFixed(2)}/mi &middot; $${v.fixed_per_dispatch} fixed`}); }).join("");
  $("presets").hidden = !(P.fill.length || P.distance.length);
  $("presets").innerHTML = `<h3>Edge cases</h3><div class="pgrid">
    ${P.fill.length ? `<div><p class="label">Truck filling: greedy needs another truck</p><div class="pbtns">
      ${P.fill.map(p => presetBtn(p, `${fmt(p.cases)} cases &middot; ${fmt(+p.miles)} mi`)).join("")}</div></div>` : ""}
    ${P.distance.length ? `<div><p class="label">Distance: same cases, different outcome</p>
      ${P.distance.map(g => `<div class="prow"><span>${fmt(g.cases)} cases</span>
        ${g.options.map(o => presetBtn({...o, cases:g.cases}, `${fmt(+o.miles)} mi`)).join("")}</div>`).join("")}</div>` : ""}
    </div>`;
  markPreset();
  $("alert").innerHTML = cat.ready ? "" : `<div class="alert info"><h3>Setup needed: build the wine catalog</h3>
    <p>The planner draws its cargo from <code>${esc(cat.path)}</code>, which is not ready (${esc(cat.message)}).
    From the project folder run:</p><pre class="cmd">make web-setup</pre>
    <p class="muted">or only the catalog step: <code>${esc(cat.command)}</code></p>
    <p><button class="btn" type="button" data-retry="setup">Check again</button></p></div>`;
  $("shipBtn").disabled = !cat.ready;
  updateSteps();
  show(location.hash.slice(1) || "shipment");
}
function markPreset(){
  const n = $("inCases").value.trim(), d = $("inMiles").value.trim();
  document.querySelectorAll("[data-preset]").forEach(b =>
    b.setAttribute("aria-pressed", String(b.dataset.cases === n && +b.dataset.miles === +d)));
}
function fieldError(err){
  ["inCases", "inMiles"].forEach(id => $(id).removeAttribute("aria-invalid"));
  $("shipErr").innerHTML = "";
  if (!err) return;
  if (err.field === "cases") $("inCases").setAttribute("aria-invalid", "true");
  if (err.field === "miles") $("inMiles").setAttribute("aria-invalid", "true");
  $("shipErr").innerHTML = alertBox(err, err.field ? "Check the shipment inputs" : "The plan did not finish");
}
["inCases", "inMiles"].forEach(id => $(id).addEventListener("input", () => { $(id).removeAttribute("aria-invalid"); markPreset(); }));
$("shipForm").onsubmit = async e => {
  e.preventDefault();
  const seq = ++S.seq, body = {cases:$("inCases").value.trim(), miles:$("inMiles").value.trim()};
  S.busy = true; $("shipBtn").disabled = true; $("shipBusy").hidden = false; fieldError(null); updateSteps();
  if (S.step !== "shipment") nav("shipment");
  try {
    const data = await api("/api/planner/plan", body);
    if (seq !== S.seq) return;   // a newer request owns the form
    S.plan = data;
    nav("results");
  } catch (err) {
    if (seq === S.seq) fieldError(err);
  } finally {
    if (seq === S.seq) { S.busy = false; $("shipBtn").disabled = !S.setup.catalog.ready; $("shipBusy").hidden = true; updateSteps(); }
  }
};

// ------------------------------------------------------------------ step 2: dispatch plan
function orderInfo(sc){
  const m = Object.fromEntries(sc.orders.map(o => [o.id, {id:o.id, kg:o.kg, cat:o.category}]));
  return id => m[id];
}
const loadsOf = r => r.plan.trips.map(t => `${t.vehicle}:${t.kg}`).join("|");

// Which plans head the page. `ranked` is the planner's order: lowest cost, then fullest trucks, then the
// fewest table cells, then task order. Op counts never decide: each method counts a different kind of step.
function bestPicks(ranked){
  const full = ranked[0], dp = ranked.find(r => !greedy(r.method)), lean = ranked.find(r => greedy(r.method));
  if (!dp || !lean) return [["Best dispatch", full]];
  if (loadsOf(dp) === loadsOf(lean)) return [["Best dispatch: DP and greedy optimal", full]];
  if (greedy(full.method)) return [["Best dispatch", full]];   // greedy packs fuller and with fewer operations
  return [["Best dispatch for filling trucks fully", full], ["Best dispatch for filling trucks with the fewest operations", lean]];
}

function bestPanel(title, r, sc, info, low){
  const p = r.plan, cap = p.trips.reduce((s, t) => s + t.payload_kg, 0), cases = p.trips.reduce((s, t) => s + t.cases, 0);
  const rows = p.trips.map((t, i) => `<tr><td class="l">${i + 1}. ${esc(vehicle(t.vehicle).short)}</td><td>${fmt(t.cases)}</td>
    <td>${pctText(t.kg, t.payload_kg)}</td><td>${fmt(t.kg)} / ${fmt(t.payload_kg)}</td><td>${cents(t.cost_cents)}</td></tr>`).join("");
  return `<section class="panel best${greedy(r.method) ? " g" : ""}"><h2>${esc(title)}</h2>
    <div class="algo"><span class="name"><i class="dot${greedy(r.method) ? " g" : ""}"></i>${r.method} ${esc(r.name)}</span>
      <span class="stat"><b>${fmt(opsOf(r))}</b> ops</span><span class="stat"><b>${fmt(cellsOf(r))}</b> table cells</span>
      <span class="unit">Ops counted as ${esc(r.ops_unit)}</span></div>
    <div class="fleet">${truckRow(p.trips, info)}</div>
    <div class="scroll"><table><thead><tr><th class="l">Truck</th><th>Cases</th><th>Fill</th><th>Payload, kg</th>
      <th>Round-trip cost @ ${fmt(+sc.miles)} mi</th></tr></thead><tbody>${rows}</tbody>
      <tfoot><tr><td class="l">${plural(p.dispatches, "dispatch", "dispatches")}</td><td>${fmt(cases)}</td><td>${pctText(p.kg, cap)}</td>
        <td>${fmt(p.kg)} / ${fmt(cap)}</td><td>${cents(p.cost_cents)}${p.cost_cents > low
          ? `<span class="sub">+${cents(p.cost_cents - low)}</span>` : ""}</td></tr></tfoot></table></div>
  </section>`;
}

function resultTable(fam, title, T, sc, info, low, featured){
  // Task order by default; the ops and cells headings sort for reading, the Algorithm heading restores it.
  const key = S.sort[fam];
  const val = {order: () => 0, ops: r => r.plan ? opsOf(r) : Infinity, cells: r => r.plan ? cellsOf(r) : Infinity};
  const rows = T.methods.filter(r => greedy(r.method) === (fam === "greedy"))
    .sort((a, b) => val[key](a) - val[key](b) || (a.method < b.method ? -1 : 1));
  const th = (k, text) => `<th aria-sort="${key === k ? "ascending" : "none"}"><button type="button" class="sort"
    data-sort="${fam}:${k}">${text}</button>${key === k ? " &#9650;" : ""}</th>`;
  const name = r => `<td class="l"><i class="dot${greedy(r.method) ? " g" : ""}"></i>${r.method} ${esc(r.name)}</td>`;
  return `<h3>${title}</h3><div class="scroll"><table><thead><tr><th class="l" aria-sort="${key === "order" ? "ascending" : "none"}"><button
    type="button" class="sort" data-sort="${fam}:order">Algorithm</button>${key === "order" ? " &#9650;" : ""}</th><th class="l">Trucks</th>
    ${th("ops", "Ops filling the trucks")}${th("cells", "Space used, table cells")}<th>Delivery cost @ ${fmt(+sc.miles)} mi</th></tr></thead><tbody>
    ${rows.map(r => !r.plan ? `<tr>${name(r)}<td class="l" colspan="4">${esc(r.error || r.status_label || "no plan")}</td></tr>`
      : `<tr class="${featured.has(r.method) ? "win" : ""}">${name(r)}<td class="l"><div class="fleet">${truckRow(r.plan.trips, info)}</div></td>
        <td>${fmt(opsOf(r))}<span class="unit">${esc(r.ops_unit)}</span></td><td>${fmt(cellsOf(r))}</td><td>${cents(r.plan.cost_cents)}${r.plan.cost_cents > low
          ? `<span class="sub">+${cents(r.plan.cost_cents - low)}</span>` : ""}</td></tr>`).join("")}</tbody></table></div>`;
}

function renderResults(){
  const box = $("step-results"), P = S.plan;
  if (!P) { box.innerHTML = ""; return; }
  const sc = P.scenario, T = P.travel;
  const head = `<div class="chips"><span class="chip"><b>${fmt(sc.cases)}</b> cases</span>
    <span class="chip"><b>${fmt(sc.order_count)}</b> cargo groups</span><span class="chip"><b>${fmt(sc.shipment_kg)}</b> kg packed</span>
    <span class="chip"><b>${fmt(+sc.miles)}</b> miles one way</span></div>`;
  const back = `<div class="actions"><button class="btn" type="button" data-go="shipment">Change the shipment</button></div>`;
  const ranked = T.methods.filter(r => r.plan).sort((a, b) => a.rank - b.rank);
  if (!ranked.length) {
    box.innerHTML = head + alertBox({message:"No algorithm returned a complete plan for this shipment."}, "No plan") + back;
    return;
  }
  const info = orderInfo(sc), low = ranked[0].plan.cost_cents, picks = bestPicks(ranked);
  const featured = new Set(picks.map(([, r]) => r.method));
  box.innerHTML = head
    + `<div class="bests${picks.length > 1 ? " two" : ""}">${picks.map(([title, r]) => bestPanel(title, r, sc, info, low)).join("")}</div>`
    + `<section class="panel"><h2>Delivery results</h2>
      ${resultTable("dp", "Dynamic programming", T, sc, info, low, featured)}
      ${resultTable("greedy", "Greedy", T, sc, info, low, featured)}${legend()}</section>` + back;
}

loadSetup();
</script></body></html>
"""


def render():
    return PAGE.encode()


def port_argument():
    """The port given with --port, or None when the default should be used."""
    if "--port" not in sys.argv:
        return None
    try:
        return int(sys.argv[sys.argv.index("--port") + 1])
    except (IndexError, ValueError):
        sys.exit("--port needs a number, for example: --port 8765")


class Server(ThreadingHTTPServer):
    # Threads, so a long plan does not hold up the page, its picture or other requests.
    daemon_threads = True


def bind(handler):
    """Listen on the requested port, or on the first free port from PORT upward."""
    requested = port_argument()
    ports = [requested] if requested is not None else range(PORT, PORT + PORT_TRIES)
    for port in ports:
        try:
            return Server((HOST, port), handler)
        except OSError as error:
            if error.errno != errno.EADDRINUSE:
                raise
    if requested is not None:
        sys.exit(f"Port {requested} is already in use. Pick another with --port.")
    sys.exit(f"Ports {PORT} to {PORT + PORT_TRIES - 1} are all in use. Pick one with --port.")


def load_images():
    """The pictures in signature/images/, keyed by the URL the page asks for.

    Requests are matched against these names only, so nothing else on disk can be served.
    """
    if not IMAGES.is_dir():
        return {}
    return {f"/images/{path.name}": (IMAGE_TYPES[path.suffix.lower()], path.read_bytes())
            for path in sorted(IMAGES.iterdir())
            if path.is_file() and path.suffix.lower() in IMAGE_TYPES}


MAX_REQUEST_BYTES = 16 * 1024


def planner_routes(planner):
    """POST endpoints. Each takes and returns a JSON object."""
    return {
        "/api/planner/plan": planner.plan,    # {cases, miles} -> the shipment and all five plans
    }


def make_handler(page, images, planner, edges=None):
    """The request handler. `page()` returns the current HTML bytes."""
    routes = planner_routes(planner)
    edges = edges or EdgeCache(catalog=planner.catalog, solve=planner.solve, limits=planner.limits)

    def setup():
        """Catalog status and model configuration, plus the edge-case buttons from the saved scans."""
        return {**planner.setup(), "presets": edges.presets()}

    class Handler(BaseHTTPRequestHandler):
        def send_body(self, status, content_type, body, extra=()):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            for name, value in extra:
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def send_json(self, status, payload):
            self.send_body(status, "application/json; charset=utf-8", json.dumps(payload).encode(),
                           [("Cache-Control", "no-store")])

        def send_problem(self, status, code, message):
            self.send_json(status, {"error": {"code": code, "message": message}})

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/api/planner/setup":
                self.send_json(200, setup())
                return
            if path in ("/", "/index.html"):
                content_type, body = "text/html; charset=utf-8", page()
            elif path in images:
                content_type, body = images[path]
            else:
                self.send_error(404)
                return
            self.send_body(200, content_type, body)

        def do_POST(self):
            path = self.path.split("?")[0]
            if path not in routes:
                self.send_problem(404, "not_found", f"No planner endpoint at {path}.")
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length < 0 or length > MAX_REQUEST_BYTES:
                self.send_problem(413 if length > 0 else 400, "bad_request", "The request body is missing or too large.")
                return
            try:
                payload = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                self.send_problem(400, "bad_json", "The request body is not valid JSON.")
                return
            try:
                self.send_json(200, routes[path](payload))
            except PlannerError as error:
                self.send_json(error.status, {"error": error.as_dict()})
            except Exception as error:  # keep serving; report the failure to the page
                traceback.print_exc()
                self.send_problem(500, "server_error", f"The planner hit an unexpected error: {error}")

        def log_message(self, *_):
            pass

    return Handler


def serve():
    planner = PlannerService()
    edges = EdgeCache(catalog=planner.catalog)
    server = bind(make_handler(render, load_images(), planner, edges))
    threading.Thread(target=edges.presets, daemon=True).start()   # narrow the distance buttons ahead of the first visit
    try:
        catalog = planner.catalog.status()
        if not catalog["ready"]:
            print(f"Setup needed ({catalog['message']}). Run `make web-setup`, or build the catalog with:\n"
                  f"  {catalog['command']}")
        print(f"Wine truck planner at http://{HOST}:{server.server_address[1]}  (Ctrl+C to stop)", flush=True)
        server.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        server.server_close()


def check():
    """Plan the default shipment and list the edge-case presets, without a server."""
    planner = PlannerService()
    status = planner.catalog.status()
    if not status["ready"]:
        sys.exit(f"check: setup needed ({status['message']}); run `make web-setup` or: {status['command']}")
    result = planner.plan({"cases": cfg.DEFAULT_CASES, "miles": cfg.DEFAULT_MILES})
    travel, scenario = result["travel"], result["scenario"]
    problems = [f"{r['method']}: {r['error']}" for r in travel["methods"] if not r["plan"]]
    if problems or not travel["best"]:
        sys.exit("check failed: " + "; ".join(problems or ["no plan"]))
    best = travel["best"]
    top = next(r for r in travel["methods"] if r["method"] == best["method"])
    bound = "reaches the lower bound" if top["proven_cheapest"] else "above the lower bound"
    print(f"plan: {scenario['cases']:,} cases, {scenario['order_count']} cargo groups, {scenario['shipment_kg']:,} kg at "
          f"{scenario['miles']} mi; {mix_words(top['plan']['counts'])}, {dollars(best['expenses']['total_cents'])} "
          f"({bound}), loads by {best['method']} {best['name']}")
    print(f"loads: {travel['loads']['text']}")
    edges = EdgeCache(catalog=planner.catalog).get(cfg.DEFAULT_MILES, progress=lambda t: print(t, flush=True))
    source = "from the cache" if edges["cached"] else f"scanned in {edges['seconds']} s"
    print(f"edges at {edges['miles']} mi: {edges['dp_edges']} where exact DP edges out greedy, "
          f"{edges['greedy_edges']} the other way ({source})")
    buttons = EdgeCache(catalog=planner.catalog).presets()
    for p in buttons["fill"]:
        print(f"preset, truck filling: {p['cases']:,} cases at {p['miles']} mi: {p['text']}")
    for g in buttons["distance"]:
        print(f"preset, distance: {g['cases']:,} cases: " + "; ".join(f"{o['miles']} mi {o['text']}" for o in g["options"]))
    print("CHECK PASSED")


def main():
    if "--check" in sys.argv:
        check()
    else:
        serve()


if __name__ == "__main__":
    main()
