#!/usr/bin/env python3
"""Results page for the wine signature task.

    python3 signature/wine_web.py              serve http://127.0.0.1:8000 (Ctrl+C to stop)
    python3 signature/wine_web.py --port 8765  serve on a port of your choice
    python3 signature/wine_web.py --check      run every case once and exit
    python3 signature/wine_web.py --source sqlite   load the cases from another data source

The page shows the same numbers as `wine_signature.py --report`: for each wine case the
algorithm ranking, the truck as optimal and greedy load it, the orders where they disagree,
the 1c bucket-count sweep (./p3 N --sweep, run when the page starts), and three charts across
all cases. The browser loads nothing from the network: the page is one HTML document plus the
Sonoma County pictures in signature/images/ (swap in your own photos by keeping the file
names; without them the page still works on plain wine-coloured panels).
If port 8000 is busy and no --port was given, the next free port is used.
"""
import errno
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from wine_signature import analyse_all
from wine_sources import source_argument

HOST, PORT = "127.0.0.1", 8000
PORT_TRIES = 20  # ports tried after PORT when it is busy
IMAGES = Path(__file__).resolve().parent / "images"
IMAGE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Wine dispatch: which knapsack algorithm?</title>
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
body{margin:0;font:15px/1.55 var(--sans);color:var(--ink);background:var(--bg)}
main{width:min(1120px,100% - 2rem);margin:0 auto;padding:clamp(14px,2vw,24px) 0 56px}
h1,h2,.big,.tabs b{font-family:var(--serif);font-weight:600;letter-spacing:.005em}
h1{font-size:clamp(30px,5vw,54px);line-height:1.06;margin:6px 0 12px;text-wrap:balance;text-shadow:0 2px 20px rgba(0,0,0,.35)}
h1 em{font-style:italic;color:#f6c66d}
h2{font-size:clamp(18px,2.2vw,22px);margin:0 0 14px;display:flex;align-items:center;gap:12px}
h2::after{content:"";flex:1;height:1px;background:linear-gradient(90deg,var(--line),transparent)}
.muted,.foot,.note{color:var(--muted)}
/* Photo sections keep the same light-on-dark colours in both themes. If an image is missing, the wine-dark
   background and the gradient still carry the text. */
.hero,.band{position:relative;isolation:isolate;display:flex;align-items:flex-end;color:#fff6ea;
background:#2a1118 center/cover no-repeat}
.hero{min-height:clamp(340px,46vw,580px);background-position:center 60%;
background-image:linear-gradient(180deg,rgba(22,9,13,.12) 0%,rgba(22,9,13,.40) 45%,rgba(22,9,13,.88) 100%),url(/images/sonoma-hero.jpg)}
.hero .in{position:relative;z-index:2;width:min(1120px,100% - 2rem);margin:0 auto;
padding:clamp(28px,6vw,72px) 0 clamp(54px,8vw,110px)}
.hills{position:absolute;z-index:1;left:0;bottom:-1px;width:100%;height:clamp(26px,4.5vw,66px);fill:var(--bg)}
.eyebrow{margin:0;font-size:12px;letter-spacing:.16em;text-transform:uppercase;color:#f6c66d}
.lede{margin:0;max-width:64ch;color:rgba(255,246,234,.9);font-size:clamp(15px,1.5vw,17px)}
.lede b{color:#fff}
.band{min-height:clamp(150px,22vw,250px);margin:36px 0 16px;padding:clamp(16px,3vw,30px);border-radius:18px;overflow:hidden}
.band>div{max-width:66ch}
.band h2{display:block;margin:0;font-size:clamp(22px,3vw,32px);text-shadow:0 2px 16px rgba(0,0,0,.4)}
.band h2::after{display:none}
.band p{margin:4px 0 0;color:rgba(255,246,234,.9)}
.band.grapes{background-position:center 42%;
background-image:linear-gradient(180deg,rgba(22,9,13,.05) 15%,rgba(22,9,13,.86) 100%),url(/images/sonoma-grapes.jpg)}
.band.road{background-position:center 34%;
background-image:linear-gradient(180deg,rgba(22,9,13,.10) 10%,rgba(22,9,13,.88) 100%),url(/images/sonoma-road.jpg)}
.tabs{display:grid;grid-template-columns:repeat(auto-fit,minmax(164px,1fr));gap:8px;margin-bottom:16px}
.tabs button{font:inherit;text-align:left;cursor:pointer;
color:var(--ink);background:var(--surface);border:1px solid var(--line);border-top:4px solid var(--line);
border-radius:4px 4px 12px 12px;padding:10px 12px 12px;transition:transform .2s,border-color .2s,background .25s,color .25s}
.tabs button:hover{transform:translateY(-2px);border-color:var(--wine-soft)}
.tabs button:focus-visible{outline:2px solid var(--gold);outline-offset:2px}
.tabs b{display:block;font-size:19px}
.tabs span{display:block;font-size:13px;line-height:1.3}
.tabs small{display:block;margin-top:4px;font-size:12px;color:var(--muted)}
.tabs button[aria-selected=true]{background:var(--tab);border-color:var(--tab);color:var(--on-tab)}
.tabs button[aria-selected=true] small{color:inherit;opacity:.8}
#case.in>*{animation:rise .45s cubic-bezier(.2,.7,.2,1) both}
#case.in>*:nth-child(2){animation-delay:.06s}#case.in>*:nth-child(3){animation-delay:.12s}
#case.in>*:nth-child(4){animation-delay:.18s}#case.in>*:nth-child(5){animation-delay:.24s}
@keyframes rise{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}
@keyframes load{from{opacity:0;transform:translateY(-14px)}to{opacity:1;transform:none}}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:12px;margin-bottom:16px}
.card,.panel{background:var(--surface);border:1px solid var(--line);border-radius:14px}
.card{padding:16px 18px;border-left:4px solid var(--wine)}
.card.g{border-left-color:var(--gold)}.card.n{border-left-color:var(--line)}
.card .label{font-size:12px;letter-spacing:.1em;text-transform:uppercase;color:var(--muted)}
.card .big{font-size:clamp(20px,2.4vw,25px);margin:2px 0 4px;line-height:1.2}
.card .note{font-size:13px}
.panel{padding:clamp(16px,2.4vw,24px);margin-bottom:16px}
.rig{margin:0 0 14px}
.rigcap{display:flex;flex-wrap:wrap;justify-content:space-between;gap:4px 16px;margin-bottom:4px;font-size:14px}
.rigcap .v{font-variant-numeric:tabular-nums}
.rigcap .spare{color:var(--gold);font-weight:600}
.rig svg{display:block;width:100%;height:auto}
.rig .bay{fill:var(--empty);stroke:var(--muted);stroke-width:1.5}
.rig .crate{fill:var(--wine);transform-box:fill-box;animation:load .5s cubic-bezier(.2,.7,.2,1) both;animation-delay:var(--d)}
.rig .crate.only{fill:var(--gold)}
.rig .crate:hover{fill:var(--wine-soft)}
.rig .hatch{stroke:var(--muted);stroke-width:2;opacity:.55}
.rig .cab{fill:var(--wine)}.rig .glassy{fill:var(--surface);opacity:.85}
.rig .steel{fill:var(--steel)}.rig .hub{fill:var(--surface)}.rig .lamp{fill:var(--gold)}
.dockwrap{margin:2px 0 12px}
.dock{display:flex;flex-wrap:wrap;gap:3px;width:77%;margin-left:1%}
.dock i{height:14px;min-width:3px;border-radius:2px;border:1px dashed var(--muted);opacity:.75}
.legend{display:flex;flex-wrap:wrap;gap:6px 18px;font-size:13px;color:var(--muted);margin:10px 0 0}
.sw{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:6px;vertical-align:-1px}
.sw.w{background:var(--wine)}.sw.o{background:var(--gold)}.sw.d{border:1px dashed var(--muted)}
.sw.e{background:repeating-linear-gradient(45deg,var(--muted) 0 2px,transparent 2px 5px);opacity:.6}
.scroll{overflow-x:auto;scrollbar-width:thin;scrollbar-color:var(--line) transparent}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
td .sub{display:block;font-size:12px;color:var(--muted)}
th,td{padding:9px 10px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}
th{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);font-weight:500}
th:nth-child(-n+2),td:nth-child(-n+2){text-align:left}
tbody tr:last-child td{border-bottom:0}
tr.win td{font-weight:600}tr.win td:first-child{box-shadow:inset 3px 0 0 var(--wine)}
td.ops i{display:block;height:3px;margin:4px 0 0 auto;border-radius:2px;background:var(--wine);transition:width .5s}
td.ops i.g{background:var(--gold)}
.ok{color:var(--vine)}
.dotm{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:7px;background:var(--wine)}
.dotm.g{background:var(--gold)}
.charts{display:grid;gap:16px}
.charts>*{min-width:0}  /* let wide charts scroll inside their panel instead of widening the page */
/* One grid per chart, so every bar shares the same track width and the lengths compare honestly. */
.bars{display:grid;grid-template-columns:44px minmax(60px,1fr) auto;gap:10px 12px;align-items:center;
font-variant-numeric:tabular-nums}
.hbar{display:contents}
.hbar b{font-family:var(--serif)}
.hbar .track{height:20px;background:var(--empty);border-radius:10px;overflow:hidden}
.hbar .track span{display:block;height:100%;min-width:3px;border-radius:10px;animation:grow .9s cubic-bezier(.2,.7,.2,1) both;
transform-origin:left}
.hbar .track .w{background:linear-gradient(90deg,var(--wine),var(--wine-soft))}
.hbar .track .o{background:linear-gradient(90deg,var(--gold),color-mix(in srgb,var(--gold) 70%,var(--surface)))}
.hbar .t{font-size:13px;color:var(--muted)}
@keyframes grow{from{transform:scaleX(0)}to{transform:none}}
#opsChart svg{display:block}
#opsChart text{fill:var(--ink);font:12px var(--sans)}#opsChart .m{fill:var(--muted)}
#opsChart .grid{stroke:var(--line)}
#opsChart circle{stroke:var(--surface);stroke-width:2;fill:var(--wine)}#opsChart circle.g{fill:var(--gold)}
.sweep{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(330px,100%),1fr));gap:8px 22px}
.sweep figure{margin:0;min-width:0}
.sweep figcaption{font-family:var(--serif);font-size:16px;margin-bottom:2px}
.sweep svg{display:block}
.sweep text{fill:var(--muted);font:11.5px var(--sans)}
.sweep .grid{stroke:var(--line)}
.sweep .ref{stroke:var(--muted);stroke-dasharray:5 4}
.sweep path{fill:none;stroke-width:2.2;stroke-linejoin:round;stroke-linecap:round}
.sweep .w{stroke:var(--wine)}.sweep .o{stroke:var(--gold)}.sweep .v{stroke:var(--vine)}
.sweep .pt{stroke:var(--surface);stroke-width:1.5}
.sweep .pt.w{fill:var(--wine)}.sweep .pt.o{fill:var(--gold)}.sweep .pt.v{fill:var(--vine)}
.sw.v{background:var(--vine)}
.sw.r{height:0;border-top:2px dashed var(--muted);border-radius:0;vertical-align:4px}
.facts{margin:12px 0 0;padding-left:18px;font-size:14px;max-width:92ch}
.facts li{margin:4px 0}
.notes{margin:0;padding-left:18px;color:var(--muted);font-size:14px;max-width:86ch}
.notes li{margin:4px 0}.notes b{color:var(--ink);font-weight:600}
.foot{font-size:13px;margin:10px 0 0}
@media (max-width:640px){.bars{grid-template-columns:36px minmax(0,1fr);row-gap:4px}.hbar .t{grid-column:2;margin-bottom:6px}}
@media (max-width:820px){th,td{padding:8px 6px;font-size:13.5px}th{font-size:10.5px}}
@media (prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important}}
</style></head><body>
<header class="hero">
<div class="in">
<p class="eyebrow">CS415 &middot; Knapsack signature &middot; Sonoma County</p>
<h1>Which algorithm should load the <em>wine truck</em>?</h1>
<p class="lede">Each case is a day of pending California wine orders and one delivery truck. Every order is
an item: its weight is cases or kilograms, its value is wholesale revenue minus delivery cost. All five
project algorithms load the truck, and they are ranked by <b>optimal value first, then least memory,
then fewest counted basic operations</b>.</p>
</div>
<svg class="hills" viewBox="0 0 1200 60" preserveAspectRatio="none" aria-hidden="true">
<path d="M0 60V34c150-26 300-26 450-6s300 28 450 8 200-30 300-26v50z"/></svg>
</header>
<main>
<div class="tabs" id="tabs" role="tablist" aria-label="Wine cases"></div>
<div id="case" role="tabpanel">
<div class="cards" id="cards"></div>
<section class="panel"><h2>On the truck</h2><div id="truck"></div></section>
<section class="panel"><h2>Algorithm ranking</h2><div id="ranking"></div></section>
<section class="panel"><h2>Where greedy and optimal disagree</h2><div id="diff"></div></section>
<section class="panel" id="sweepPanel"><h2>Hashed DP (1c): how small can the hash table get?</h2><div id="sweep"></div></section>
</div>

<div class="band grapes"><div><h2>Across all five cases</h2>
<p>The same comparison on every truck: the work each method counts, what greedy gives up, and how much of the
table the hashed DP needed.</p></div></div>
<div class="charts">
<section class="panel"><h2>Counted basic operations, log scale</h2><div class="scroll" id="opsChart"></div>
<div class="legend"><span><i class="sw w"></i>exact DP (1a, 1b, 1c)</span><span><i class="sw o"></i>greedy (2a, 2b)</span></div></section>
<section class="panel"><h2>Dollars greedy leaves on the dock</h2><div id="lossChart"></div></section>
<section class="panel"><h2>States the hashed DP (1c) stored, as a share of the full table</h2><div id="spaceChart"></div>
<p class="foot">The memory-function methods only work out the states they need. 1b solves the same states but still
reserves the whole table.</p></section>
<section class="panel"><h2>How to read these numbers</h2><ul class="notes">
<li><b>Basic operations are counters, not a stopwatch.</b> They are what <code>./p3</code> prints: 1a counts every
table cell, 1b every state it computes, 1c the key comparisons in its hash chains, and the greedy methods their
sort or heap comparisons plus the selection passes.</li>
<li><b>1b and 1c solve the same subproblems.</b> The gap between their counts is a counting difference, so memory,
not the counters, decides between the exact methods. The gap to 1a is real work saved, which puts 1b ahead of 1a.</li>
<li><b>Memory is in bytes for the DP methods:</b> 4 per table cell for 1a and 1b; for 1c, 24 per stored state plus 8
per bucket, with the buckets tuned to about one per state (the sizes <code>./p3 --sweep</code> reports on this
build). Greedy keeps only its n items.</li>
<li><b>Values are modeled.</b> Bottle prices are real and distances are WineLedger's straight-line distances; order
sizes are simulated, wholesale is taken as two thirds of retail, and delivery costs $2.50 per km round trip.</li>
</ul></section>
</div>
<div class="band road"><div><h2>Where the numbers come from</h2>
<p>Bottle prices from WineEnthusiast reviews (Hugging Face API), delivery distances from WineLedger, case weights
and truck payloads from industry figures. Every result is the same <code>./p3</code>, whichever source the
case is loaded from.</p></div></div>
<p class="foot" id="origin"></p>
<p class="foot">The three landscape images are AI-generated illustrations of Sonoma County wine country, not
photographs of a real place.</p>
</main>
<script>
const CASES = __DATA__;
const $ = id => document.getElementById(id);
const fmt = x => x.toLocaleString("en-US");
const usd = x => "$" + fmt(Math.round(x));
const esc = s => String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const by = c => Object.fromEntries(c.methods.map(m => [m.method, m]));
const greedy = m => !m.startsWith("1");
const unit1 = c => c.unit === "kg" ? "kg" : "case";
const bytes = b => b >= 1e6 ? (b / 1e6).toFixed(2) + " MB" : (b / 1e3).toFixed(1) + " KB";
const times = r => (r >= 10 ? fmt(Math.round(r)) : r.toFixed(1)) + "&times;";
// Greedy's own order: value per unit of weight, highest first, earlier item on ties.
const density = (a, b) => b.value * a.weight - a.value * b.weight || a.item - b.item;
const orderTitle = (c, o) => `Order #${o.item}` + (c.labelled ? `: ${o.variety}, ${o.cases} cases, ${o.km} km` : "") +
  ` | ${fmt(o.weight)} ${c.unit} | ${usd(o.value)}`;

function rig(c, plan, other, title, id){
  const X = 10, Y = 12, BW = 770, BH = 92, s = BW / c.capacity;
  let x = X, crates = "";
  plan.subset.map(i => c.orders[i - 1]).sort(density).forEach((o, k) => {
    const w = o.weight * s, pad = Math.min(1.5, w * .15);
    crates += `<rect class="crate${other.has(o.item) ? "" : " only"}" x="${(x + pad / 2).toFixed(2)}" y="${Y}"
      width="${Math.max(.5, w - pad).toFixed(2)}" height="${BH}" rx="${Math.min(3, w / 3).toFixed(2)}"
      style="--d:${Math.min(k, 80) * 9}ms"><title>${esc(orderTitle(c, o))}</title></rect>`;
    x += w;
  });
  const free = c.capacity - plan.load;
  const gap = free > 0 ? `<rect x="${x.toFixed(2)}" y="${Y}" width="${(free * s).toFixed(2)}" height="${BH}"
    fill="url(#hatch${id})"><title>${fmt(free)} ${c.unit} of empty space</title></rect>` : "";
  const wheel = cx => `<circle class="steel" cx="${cx}" cy="124" r="17"/><circle class="hub" cx="${cx}" cy="124" r="6"/>`;
  return `<figure class="rig"><figcaption class="rigcap"><span><b>${title}</b>
      <span class="muted">${plan.method} ${plan.name}</span></span>
    <span class="v">${plan.subset.length} orders &middot; ${fmt(plan.load)} / ${fmt(c.capacity)} ${c.unit} &middot; ${usd(plan.value)}
      ${free > 0 ? `&middot; <span class="spare">${fmt(free)} ${c.unit} empty</span>` : ""}</span></figcaption>
    <svg viewBox="0 0 1000 146" role="img" aria-label="${title} truck: ${plan.subset.length} orders, ${fmt(plan.load)} of ${fmt(c.capacity)} ${c.unit}">
      <defs><pattern id="hatch${id}" width="9" height="9" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <line class="hatch" x1="0" y1="0" x2="0" y2="9"/></pattern></defs>
      <rect class="bay" x="6" y="8" width="778" height="100" rx="8"/>${crates}${gap}
      <path class="cab" d="M792 44h74q10 0 17 7l34 33h37q12 0 12 12v24H792z"/>
      <path class="glassy" d="M802 54h62q5 0 9 4l25 25h-96z"/>
      <rect class="lamp" x="954" y="98" width="12" height="8" rx="2"/>
      <rect class="steel" x="6" y="108" width="786" height="12" rx="3"/>
      ${[90, 132, 640, 682, 900].map(wheel).join("")}</svg></figure>`;
}

// Why the winner beat the other exact methods: memory between 1b and 1c, work between 1b and 1a.
function winnerNote(c, m){
  const win = m[c.winner], hashed = m["1c"], table = m["1b"], full = m["1a"];
  if (win.method === "1c")
    return `Optimal at ${usd(win.value)} in ${bytes(win.bytes)}, ${Math.round(100 * win.bytes / c.table_bytes)}% of the
      ${bytes(c.table_bytes)} full table, with ${fmt(c.tuned_k)} buckets.`;
  if (win.method === "1b")
    return `Optimal at ${usd(win.value)}. Hashing would take ${times(hashed.bytes / table.bytes)} the memory here, and 1b
      counts ${times(full.ops / win.ops)} fewer operations than 1a in the same ${bytes(c.table_bytes)} table.`;
  return `Optimal at ${usd(win.value)}.`;
}

function show(i, focus){
  const c = CASES[i], m = by(c), win = m[c.winner], g = m[c.greedy], full = m["1a"];
  document.querySelectorAll("#tabs button").forEach((b, k) => {
    b.setAttribute("aria-selected", k === i); b.tabIndex = k === i ? 0 : -1;
    if (k === i) { $("case").setAttribute("aria-labelledby", b.id); if (focus) b.focus(); }
  });
  history.replaceState(null, "", "#" + c.id);

  $("cards").innerHTML = `
   <div class="card"><div class="label">Winner</div><div class="big">${win.method} ${win.name}</div>
     <div class="note">${winnerNote(c, m)}</div></div>
   <div class="card g"><div class="label">Fewest counted operations</div><div class="big">${g.method} ${g.name}</div>
     <div class="note">${times(win.ops / g.ops)} fewer than the winner, but it leaves ${usd(g.lost)} (${g.lost_pct}%) on the dock.</div></div>
   <div class="card n"><div class="label">Demand vs truck</div><div class="big">${fmt(c.demand)} / ${fmt(c.capacity)} ${c.unit}</div>
     <div class="note">${c.n} orders. The truck holds ${Math.round(100 * c.capacity / c.demand)}% of what was ordered.</div></div>`;

  const inWin = new Set(win.subset), inGreedy = new Set(g.subset);
  const waiting = c.orders.filter(o => !o.loaded).sort(density);
  $("truck").innerHTML = rig(c, win, inGreedy, "Optimal", 0) + rig(c, g, inWin, "Greedy", 1) +
    (waiting.length ? `<div class="dockwrap"><div class="rigcap"><span><b>Left on the dock</b>
      <span class="muted">by the optimal load</span></span><span class="v">${waiting.length} orders &middot;
      ${fmt(waiting.reduce((t, o) => t + o.weight, 0))} ${c.unit}</span></div>
      <div class="dock">${waiting.map(o => `<i style="width:${(100 * o.weight / c.capacity).toFixed(3)}%"
        title="${esc(orderTitle(c, o))}"></i>`).join("")}</div></div>` : "") +
    `<div class="legend"><span><i class="sw w"></i>on both trucks</span><span><i class="sw o"></i>only on this truck</span>
      <span><i class="sw e"></i>empty space</span><span><i class="sw d"></i>waiting for the next run</span></div>
    <p class="foot">Each block is one order, as wide as its share of the truck, in greedy's picking order (best value
    per ${unit1(c)} first). Greedy stops at the first order that does not fit. Hover a block for the order.</p>`;

  const top = Math.log10(Math.max(...c.methods.map(x => x.ops), 10));
  $("ranking").innerHTML = `<div class="scroll"><table><thead><tr><th>Rank</th><th>Method</th><th>Value</th><th>Lost vs optimal</th>
    <th>Counted ops</th><th>Memory</th></tr></thead><tbody>${c.methods.map(x => `
    <tr class="${x.method === c.winner ? "win" : ""}"><td>${x.rank}</td>
    <td><i class="dotm${greedy(x.method) ? " g" : ""}"></i>${x.method} ${x.name}</td>
    <td>${usd(x.value)}</td><td>${x.optimal ? '<span class="ok">&#10003; optimal</span>' : usd(x.lost) + " (" + x.lost_pct + "%)"}</td>
    <td class="ops">${fmt(x.ops)}<i class="${greedy(x.method) ? "g" : ""}" style="width:${(100 * Math.log10(Math.max(x.ops, 1)) / top).toFixed(1)}%"></i></td>
    <td>${x.bytes == null ? `${fmt(x.memory)} ${x.memory_unit}`
      : `${bytes(x.bytes)}<span class="sub">${fmt(x.memory)} ${x.memory_unit}</span>`}</td></tr>`).join("")}</tbody></table></div>
    <p class="foot">Bars under the operation counts are on a log scale. 1b and 1c both solved ${fmt(m["1c"].memory)} states here;
    1a filled all ${fmt(c.n * c.capacity)}. 1c's memory includes its ${fmt(c.tuned_k)} buckets; the graded run's
    k = ${fmt(c.graded_k)} buckets would take ${bytes(c.graded_1c_bytes)}.</p>`;

  const diff = c.orders.filter(o => o.loaded !== o.greedy_loaded), showWeight = c.unit === "kg" || !c.labelled;
  $("diff").innerHTML = diff.length ? `<div class="scroll"><table><thead><tr><th>Order</th><th>Taken by</th>
    ${c.labelled ? "<th>Wine</th><th>Bottle</th><th>Cases</th><th>Distance</th>" : ""}
    ${showWeight ? `<th>${c.unit}</th>` : ""}<th>Value</th><th>Value per ${unit1(c)}</th></tr></thead><tbody>${diff.map(o => `<tr>
    <td>#${o.item}</td><td><i class="dotm${o.loaded ? "" : " g"}"></i>${o.loaded ? "optimal only" : "greedy only"}</td>
    ${c.labelled ? `<td>${esc(o.variety)}</td><td>${usd(o.price)}</td><td>${o.cases}</td><td>${o.km} km</td>` : ""}
    ${showWeight ? `<td>${fmt(o.weight)}</td>` : ""}<td>${usd(o.value)}</td><td>${usd(o.value / o.weight)}</td></tr>`).join("")}</tbody></table></div>
    <p class="foot">Greedy takes the best value-per-${unit1(c)} orders and then gets stuck. Optimal gives up some of them
    for orders that use the leftover space. Net difference: ${usd(g.lost)}.</p>`
    : "<p>Both loaded the same orders.</p>";

  sweepPanel(c);
  $("origin").textContent = c.source ? `Case ${c.id} on this page was loaded from ${c.source}.` : "";

  const panel = $("case"); panel.classList.remove("in"); void panel.offsetWidth; panel.classList.add("in");
}

// 1c bucket-count sweep: key comparisons against the number of buckets k, for each hash function.
const HASHES = [["vanilla", "Vanilla hash", "w"], ["bit-concat", "Bit-concatenation hash", "o"], ["project", "Project hash", "v"]];
const KINDS = [["prime", "Prime bucket counts"], ["pow2", "Power-of-two bucket counts"]];
const short = x => x >= 1e6 ? (x / 1e6).toFixed(x >= 1e7 ? 0 : 1) + "M" : x >= 1e4 ? Math.round(x / 1e3) + "k"
  : x >= 1e3 ? (x / 1e3).toFixed(1) + "k" : String(x);
const pct = p => (p >= 10 ? Math.round(p) : p.toFixed(1)) + "%";

function sweepLines(s, kind){
  const lines = new Map();
  s.rows.filter(r => r.kind === kind).forEach(r => {
    if (!lines.has(r.k)) lines.set(r.k, {k:r.k, load:r.load, pct:r.pct_table});
    lines.get(r.k)[r.hash] = r.comparisons;
  });
  return [...lines.values()].sort((a, b) => a.k - b.k);
}

// Each hash's worst count against the best hash at the same k.
function worst(s, kind){
  const out = {};
  sweepLines(s, kind).forEach(l => {
    const best = Math.max(1, Math.min(...HASHES.map(h => l[h[0]])));
    HASHES.forEach(h => { out[h[0]] = Math.max(out[h[0]] || 1, l[h[0]] / best); });
  });
  return out;
}

function sweepSvg(s, kind, title, W, lo, hi){
  const lines = sweepLines(s, kind), H = 250, left = 46, right = 16, top = 10, bottom = 42;
  const kLo = Math.log10(lines[0].k), kHi = Math.log10(lines[lines.length - 1].k);
  const x = k => left + (Math.log10(k) - kLo) / (kHi - kLo || 1) * (W - left - right);
  const y = v => top + (hi - Math.log10(v)) / (hi - lo || 1) * (H - top - bottom);
  let g = "";
  // Ticks at 1, 2 and 5 times each power of ten; only the powers of ten when the range is wide.
  for (let p = Math.floor(lo); p <= hi; p++) for (const step of hi - lo > 2.5 ? [1] : [1, 2, 5]) {
    const v = step * 10 ** p;
    if (Math.log10(v) < lo || Math.log10(v) > hi) continue;
    g += `<line class="grid" x1="${left}" x2="${W - right}" y1="${y(v)}" y2="${y(v)}"/>
      <text x="${left - 7}" y="${y(v) + 4}" text-anchor="end">${short(v)}</text>`;
  }
  lines.forEach(l => { g += `<text x="${x(l.k)}" y="${H - bottom + 17}" text-anchor="middle">${short(l.k)}</text>`; });
  g += `<text x="${(left + W - right) / 2}" y="${H - 6}" text-anchor="middle">buckets k (log scale)</text>
    <line class="ref" x1="${left}" x2="${W - right}" y1="${y(s.states)}" y2="${y(s.states)}"><title>${fmt(s.states)} states stored</title></line>`;
  HASHES.forEach(([name, label, cls]) => {
    g += `<path class="${cls}" d="${lines.map((l, i) => (i ? "L" : "M") + x(l.k).toFixed(1) + " " + y(l[name]).toFixed(1)).join("")}"/>`;
  });
  HASHES.forEach(([name, label, cls], h) => lines.forEach(l => {
    const cx = x(l.k), cy = y(l[name]);
    const shape = h === 0 ? `<circle cx="${cx}" cy="${cy}" r="4.6"/>`
      : h === 1 ? `<rect x="${cx - 4}" y="${cy - 4}" width="8" height="8"/>`
      : `<rect x="${cx - 4}" y="${cy - 4}" width="8" height="8" transform="rotate(45 ${cx} ${cy})"/>`;
    g += `<g class="pt ${cls}"><title>${label}, k = ${fmt(l.k)} (${l.load} states per bucket): ${fmt(l[name])} key comparisons</title>${shape}</g>`;
  }));
  return `<figure><figcaption>${title}</figcaption><svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img"
    aria-label="${title}: key comparisons for each hash function as k grows">${g}</svg></figure>`;
}

function sweepPanel(c){
  const s = c.sweep;
  $("sweepPanel").hidden = !s;
  if (!s) return;
  const box = $("sweep");
  // Lay out empty figures first, so the charts can be drawn at the width they will really get.
  box.innerHTML = `<div class="sweep">${KINDS.map(() => "<figure></figure>").join("")}</div>`;
  const W = Math.max(280, Math.floor(box.querySelector("figure").clientWidth));
  const counts = s.rows.map(r => r.comparisons).concat(s.states);
  const lo = Math.log10(Math.min(...counts)) - .08, hi = Math.log10(Math.max(...counts)) + .08;
  const names = Object.fromEntries(HASHES.map(h => [h[0], h[1].toLowerCase()]));
  const spread = kind => { const w = worst(s, kind);
    return HASHES.map(h => `${names[h[0]]} up to ${w[h[0]].toFixed(1)}&times;`).join(", "); };
  const shares = s.rows.map(r => r.pct_table), least = Math.min(...shares), most = Math.max(...shares);
  const memory = most < 100 ? "smaller than the full table at every k tried"
    : least >= 100 ? "<b>larger than the full table at every k tried</b>, so hashing saves no memory on this case"
    : "smaller than the full table only for the smaller k";
  box.innerHTML = `<div class="sweep">${KINDS.map(([kind, title]) => sweepSvg(s, kind, title, W, lo, hi)).join("")}</div>
    <div class="legend">${HASHES.map(h => `<span><i class="sw ${h[2]}"></i>${h[1]}</span>`).join("")}
      <span><i class="sw r"></i>${fmt(s.states)} states stored (what 1b counts)</span></div>
    <ul class="facts">
    <li><b>Fewer buckets, longer chains.</b> From right to left the table shrinks from 2 buckets per stored state to
      1 bucket per 16 states. The height is the key comparisons 1c makes while finding and storing its ${fmt(s.states)} states.</li>
    <li><b>Prime k:</b> against the best hash at the same k, ${spread("prime")}.</li>
    <li><b>Power-of-two k:</b> against the best hash at the same k, ${spread("pow2")}.</li>
    <li><b>Memory:</b> a stored state costs ${s.entry_bytes} bytes and a bucket ${s.bucket_bytes}, against 4 bytes per table
      cell. Across this sweep the hash table takes ${pct(least)} to ${pct(most)} of the full table's memory: ${memory}.</li>
    </ul>
    <p class="foot">The ranking above is the graded run: vanilla hash with k = n&middot;W buckets (capped at 4,000,037), about
    one bucket per table cell. This sweep is <code>./p3 ${c.id.replace(/^p0?/, "")} --sweep</code>; every run returned the
    same optimal value and subset.</p>`;
}

function tabs(){
  const list = $("tabs");
  list.innerHTML = CASES.map((c, i) => `<button role="tab" id="tab-${c.id}" aria-controls="case" data-i="${i}">
    <b>${c.id}</b><span>${esc(c.title)}</span><small>${c.n} orders &middot; ${fmt(c.capacity)} ${c.unit}</small></button>`).join("");
  list.onclick = e => { const b = e.target.closest("button"); if (b) show(+b.dataset.i); };
  list.onkeydown = e => {
    const step = {ArrowRight:1, ArrowLeft:-1}[e.key], b = e.target.closest("button");
    if (!b || !(step || e.key === "Home" || e.key === "End")) return;
    e.preventDefault();
    show(e.key === "Home" ? 0 : e.key === "End" ? CASES.length - 1 : (+b.dataset.i + step + CASES.length) % CASES.length, true);
  };
}

function opsChart(){
  const all = CASES.flatMap(c => c.methods.map(m => Math.max(m.ops, 1)));
  // The axis starts on a power of ten and ends just past the largest count, leaving room for its label.
  const lo = Math.floor(Math.log10(Math.min(...all))), hi = Math.log10(Math.max(...all)) + .3;
  const W = Math.max(540, Math.floor($("opsChart").clientWidth)), rowH = 78, left = 44, right = 40, top = 10,
    H = top + rowH * CASES.length + 34;
  const x = v => left + (Math.log10(Math.max(v, 1)) - lo) / (hi - lo || 1) * (W - left - right);
  const off = {"1a":-30, "1b":-15, "1c":0, "2a":15, "2b":30};
  let s = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Counted basic operations per algorithm per case">`;
  for (let p = lo; p <= hi; p++) s += `<line class="grid" x1="${x(10 ** p)}" x2="${x(10 ** p)}" y1="${top}" y2="${H - 30}"/>
    <text class="m" x="${x(10 ** p)}" y="${H - 12}" text-anchor="middle">${fmt(10 ** p)}</text>`;
  CASES.forEach((c, i) => {
    const y0 = top + rowH * i + rowH / 2;
    s += `<text x="0" y="${y0 + 4}" font-weight="600">${c.id}</text>`;
    c.methods.forEach(m => { const y = y0 + off[m.method];
      s += `<g><title>${c.id} ${m.method} ${m.name}: ${fmt(m.ops)} counted basic ops</title>
        <circle class="${greedy(m.method) ? "g" : ""}" cx="${x(m.ops)}" cy="${y}" r="5.5"/>
        <text x="${x(m.ops) + 10}" y="${y + 4}" class="m">${m.method}</text></g>`; });
  });
  $("opsChart").innerHTML = s + "</svg>";
}

function bars(target, rows, cls, max){
  max = max || Math.max(...rows.map(r => r.v)) || 1;
  $(target).className = "bars";
  $(target).innerHTML = rows.map(r => `<div class="hbar"><b>${r.label}</b>
    <div class="track" title="${r.label}: ${r.text}"><span class="${cls}" style="width:${(100 * r.v / max).toFixed(2)}%"></span></div>
    <span class="t">${r.text}</span></div>`).join("");
}

const fromHash = () => CASES.findIndex(c => "#" + c.id === location.hash);
tabs();
show(Math.max(0, fromHash()));
addEventListener("hashchange", () => { if (fromHash() >= 0) show(fromHash()); });
opsChart();
addEventListener("resize", () => { opsChart(); sweepPanel(CASES[Math.max(0, fromHash())]); });
bars("lossChart", CASES.map(c => { const g = by(c)[c.greedy];
  return {label:c.id, v:g.lost, text:`${usd(g.lost)} (${g.lost_pct}% of ${usd(c.optimal_value)})`}; }), "o");
bars("spaceChart", CASES.map(c => { const h = by(c)["1c"], p = 100 * h.memory / c.full_table;
  return {label:c.id, v:p, text:`${p.toFixed(1)}% (${fmt(h.memory)} of ${fmt(c.full_table)} cells)`}; }), "w", 100);
</script></body></html>
"""


def build(source=None):
    """Everything the page shows: each case's analysis plus its 1c bucket-count sweep."""
    results, sweeps = analyse_all(source)
    for result in results:
        result["sweep"] = sweeps[result["id"]]
    return results


def render(cases):
    return PAGE.replace("__DATA__", json.dumps(cases).replace("</", "<\\/"))


def port_argument():
    """The port given with --port, or None when the default should be used."""
    if "--port" not in sys.argv:
        return None
    try:
        return int(sys.argv[sys.argv.index("--port") + 1])
    except (IndexError, ValueError):
        sys.exit("--port needs a number, for example: --port 8765")


def bind(handler):
    """Listen on the requested port, or on the first free port from PORT upward."""
    requested = port_argument()
    ports = [requested] if requested is not None else range(PORT, PORT + PORT_TRIES)
    for port in ports:
        try:
            return HTTPServer((HOST, port), handler)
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


def serve(source=None):
    page = b""
    images = load_images()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = self.path.split("?")[0]
            if path in ("/", "/index.html"):
                content_type, body = "text/html; charset=utf-8", page
            elif path in images:
                content_type, body = images[path]
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = bind(Handler)  # before the solver runs, so a busy port is reported at once
    try:
        print("Running ./p3 and its 1c sweep on p20-p24 (about 10 seconds) ...", flush=True)
        page = render(build(source)).encode()
        print(f"Open http://{HOST}:{server.server_address[1]}  (Ctrl+C to stop)")
        server.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        server.server_close()


def main():
    source = source_argument()
    if "--check" in sys.argv:
        cases = build(source)
        for c in cases:
            print(f"{c['id']}: winner {c['winner']}, optimal {c['optimal_value']}, "
                  f"greedy loses {next(m['lost'] for m in c['methods'] if m['method'] == c['greedy'])}, "
                  f"sweep {len(c['sweep']['rows'])} runs over {c['sweep']['states']} states")
        render(cases)
        print("CHECK PASSED")
    else:
        serve(source)


if __name__ == "__main__":
    main()
