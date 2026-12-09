#!/usr/bin/env python3
"""Results page for the wine signature task: the dispatch planner and the benchmark cases.

    python3 signature/wine_web.py              serve http://127.0.0.1:8000 (Ctrl+C to stop)
    python3 signature/wine_web.py --port 8765  serve on a port of your choice
    python3 signature/wine_web.py --check      run every case once (and the planner) and exit
    python3 signature/wine_web.py --source sqlite   load the benchmark cases from another source

The page has three views in one shell:

  Cost case (#verdict, the opening view)  the conclusion, backed by wine_evidence.py: what the
      optimal load is worth over greedy on the benchmark trucks, whether the loading method
      changes the delivery bill across the saved trip sweep (output/trip_sweep.json), and what
      the exact solver costs in time. Every sentence is built in Python from the numbers.
  Dispatch planner (#planner)  three guided steps backed by wine_dispatch.py: define a
      shipment, compare how the five methods load one truck by dollars, then ship every
      order at the lowest modeled dispatch cost each method finds. The page sends inputs to
      /api/planner/* and draws what the backend returns; it computes nothing itself.
  Benchmark cases (#p20-#p28)  the revenue experiment: graded p20-p24 plus biweekly p25-p28: for each wine case
      the algorithm ranking, the truck as optimal and greedy load it, the orders where they
      disagree, the 1c bucket-count sweep (./p3 N --sweep, run when the page starts), and three
      charts across all cases.

The browser loads nothing from the network: the page is one HTML document plus the Sonoma
County pictures in signature/images/ (swap in your own photos by keeping the file names;
without them the page still works on plain wine-coloured panels).
If port 8000 is busy and no --port was given, the next free port is used.
"""
import errno
import json
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from wine_dispatch import PlannerError, PlannerService, loading_comparison, travel_planner
from wine_evidence import build_evidence
from wine_signature import analyse_all
from wine_sources import source_argument

HOST, PORT = "127.0.0.1", 8000
PORT_TRIES = 20  # ports tried after PORT when it is busy
IMAGES = Path(__file__).resolve().parent / "images"
IMAGE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Wine dispatch planner</title>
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
/* Dispatch planner: the same tabs, cards, panels, tables and truck drawings, plus a form and buttons. */
[hidden]{display:none!important}
.views{margin-top:-4px}
.views b{font-size:20px}
.steps{grid-template-columns:repeat(auto-fit,minmax(200px,1fr))}
.tabs button[aria-current=step]{background:var(--tab);border-color:var(--tab);color:var(--on-tab)}
.tabs button[aria-current=step] small{color:inherit;opacity:.8}
.tabs button.done{border-top-color:var(--vine)}
.tabs button:disabled{cursor:not-allowed;opacity:.48;transform:none;border-color:var(--line)}
.tabs.compact{grid-template-columns:repeat(auto-fit,minmax(min(132px,100%),1fr))}
.tabs.compact b{font-size:17px}
.form{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(210px,100%),1fr));gap:12px 16px;align-items:end}
.form label{display:grid;gap:6px;font-size:13px;color:var(--muted);letter-spacing:.02em}
.form input{font:inherit;font-size:17px;font-variant-numeric:tabular-nums;color:var(--ink);background:var(--bg);
border:1px solid var(--line);border-radius:10px;padding:10px 12px;width:100%;min-width:0}
.form input:focus-visible{outline:2px solid var(--gold);outline-offset:1px}
.form input[aria-invalid=true]{border-color:var(--wine-soft);box-shadow:inset 0 0 0 1px var(--wine-soft)}
.btn{font:inherit;font-weight:600;cursor:pointer;border-radius:10px;padding:10px 16px;min-height:44px;
border:1px solid var(--line);background:var(--surface);color:var(--ink);transition:transform .2s,border-color .2s}
.btn:hover:not(:disabled){transform:translateY(-1px);border-color:var(--wine-soft)}
.btn.primary{background:var(--tab);border-color:var(--tab);color:var(--on-tab)}
.btn:disabled{opacity:.5;cursor:not-allowed}
.btn:focus-visible{outline:2px solid var(--gold);outline-offset:2px}
.actions{display:flex;flex-wrap:wrap;gap:10px;justify-content:space-between;align-items:center;margin:4px 0 18px}
.alert{background:var(--surface);border:1px solid var(--line);border-left:4px solid var(--wine-soft);border-radius:12px;
padding:12px 16px;margin:12px 0 16px}
.alert.info{border-left-color:var(--gold)}.alert.ok{border-left-color:var(--vine)}
.alert h3{margin:0 0 4px;font-family:var(--serif);font-size:18px;font-weight:600}
.alert p{margin:4px 0}
pre.cmd{margin:8px 0;padding:10px 12px;border-radius:10px;background:var(--bg);border:1px solid var(--line);
overflow-x:auto;font-size:14px}
.eq{margin:0 0 10px;padding:10px 14px;border-radius:10px;background:var(--bg);border:1px solid var(--line);
overflow-x:auto;font:14px/1.7 ui-monospace,SFMono-Regular,Consolas,monospace;white-space:nowrap}
.badge{display:inline-block;font:600 11px/1.6 var(--sans);letter-spacing:.08em;text-transform:uppercase;
padding:1px 9px;border-radius:999px;border:1px solid currentColor;vertical-align:2px}
.badge.found,.badge.ok{color:var(--vine)}.badge.baseline,.badge.limit{color:var(--gold)}.badge.error{color:var(--wine-soft)}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0 0}
.chip{display:inline-flex;align-items:center;gap:6px;padding:3px 10px;border-radius:999px;border:1px solid var(--line);
background:var(--bg);font-size:13px;font-variant-numeric:tabular-nums}
.chip b{font-family:var(--serif);font-size:15px}
.busy{display:flex;align-items:center;gap:12px;color:var(--muted)}
.busy::before{content:"";width:18px;height:18px;border-radius:50%;border:2px solid var(--line);border-top-color:var(--wine);
animation:spin .8s linear infinite;flex:none}
@keyframes spin{to{transform:rotate(360deg)}}
.rig .crate.sp{fill:var(--gold)}
.rig .hitch{fill:var(--steel)}
.trips .rig{margin-bottom:6px}
table.n2 th:nth-child(2),table.n2 td:nth-child(2){text-align:right}
td .unit{display:block;font-size:12px;line-height:1.3;color:var(--muted);white-space:normal;min-width:16ch;max-width:24ch;margin-left:auto}
.kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(270px,100%),1fr));gap:4px 22px;margin:0;font-size:14px}
.kv div{display:flex;justify-content:space-between;gap:10px;border-bottom:1px dashed var(--line);padding:4px 0}
.kv dt{color:var(--muted)}.kv dd{margin:0;font-variant-numeric:tabular-nums;text-align:right}
details.orders summary{cursor:pointer;font-weight:600;margin:4px 0}
details.orders[open] summary{margin-bottom:10px}
.scroll.tall{max-height:420px;overflow-y:auto}
.band.planner{margin-top:4px}
@media (max-width:640px){.actions .btn{flex:1 1 100%}.eq{font-size:12.5px}}
/* Cost case: the conclusion first, then the two experiments behind it. */
.verdict{border-left:4px solid var(--vine)}
.verdict .kicker{margin:0 0 6px;font-size:12px;letter-spacing:.14em;text-transform:uppercase;color:var(--muted)}
.verdict h2{display:block;margin:0 0 8px;font-size:clamp(22px,3vw,31px);line-height:1.2;text-wrap:balance}
.verdict h2::after{display:none}
.verdict p{margin:0;max-width:80ch}
.qa{padding:14px 0;border-bottom:1px solid var(--line);max-width:96ch}
.qa:first-of-type{padding-top:0}.qa:last-child{border-bottom:0;padding-bottom:0}
.qa h3{margin:0 0 4px;font:600 17px/1.3 var(--serif)}
.qa p{margin:3px 0}
td.wrap{white-space:normal;min-width:26ch;max-width:44ch}
#verdictView a,.alert a{color:inherit;font-weight:600;text-decoration-color:var(--wine-soft);text-underline-offset:2px}
td.bar i{display:block;height:3px;margin:4px 0 0 auto;border-radius:2px;background:var(--gold);min-width:0}
td.bar i.w{background:var(--wine)}td.bar i.h{background:var(--muted)}
tr.total td{font-weight:600;border-top:2px solid var(--line)}
.dotm.h{background:none;box-shadow:inset 0 0 0 1.5px var(--muted)}
.stairs{min-width:0}
.stairs svg{display:block}
.stairs text{fill:var(--muted);font:11.5px var(--sans)}
.stairs .grid{stroke:var(--line)}
.stairs .floor{fill:none;stroke:var(--wine);stroke-width:2.4;stroke-linejoin:round;stroke-linecap:round}
.stairs .tread{fill:var(--wine);opacity:0}
.stairs .tread:hover{opacity:.08}
.stairs .miss.exact{fill:var(--wine);stroke:var(--surface);stroke-width:1.5}
.stairs .miss.greedy{fill:var(--gold);stroke:var(--surface);stroke-width:1.5}
.stairs .miss.control{fill:none;stroke:var(--muted);stroke-width:1.6}
.sw.line{height:0;border-top:3px solid var(--wine);border-radius:0;vertical-align:4px;width:16px}
.sw.ring{background:none;border:1.6px solid var(--muted);border-radius:50%}
.sw.dia{background:var(--gold);transform:rotate(45deg);border-radius:1px;width:10px;height:10px}
</style></head><body>
<header class="hero">
<div class="in">
<p class="eyebrow">CS415 &middot; Knapsack signature &middot; Sonoma County</p>
<div data-for="verdict">
<h1>Is the <em>optimal algorithm</em> worth running?</h1>
<p class="lede">Two tests with this project's own solver. When a truck cannot take every order, how much more is
the <b>optimal load</b> worth than the greedy one? And when every order has to ship, does the loading method
change the <b>delivery bill</b> at all?</p>
</div>
<div data-for="planner" hidden>
<h1>Load the <em>wine shipment</em>, then send the trucks.</h1>
<p class="lede">Generate a shipment of whole wine orders, see how all five project algorithms load one truck
by <b>dollars</b> (revenue plus late penalty avoided), then ship every order with the mix of trucks that has the lowest <b>modeled dispatch
cost</b> each method can find.</p>
</div>
<div data-for="bench" hidden>
<h1>Which algorithm should load the <em>wine truck</em>?</h1>
<p class="lede">Each case is a day of pending California wine orders and one delivery truck. Every order is
an item: its weight is cases or kilograms, its value is wholesale revenue minus delivery cost. All five
project algorithms load the truck, and they are ranked by <b>optimal value first, then least memory,
then fewest counted basic operations</b>.</p>
</div>
</div>
<svg class="hills" viewBox="0 0 1200 60" preserveAspectRatio="none" aria-hidden="true">
<path d="M0 60V34c150-26 300-26 450-6s300 28 450 8 200-30 300-26v50z"/></svg>
</header>
<main>
<nav class="tabs views" id="views" role="tablist" aria-label="Views">
<button role="tab" id="view-verdict" data-view="verdict" aria-controls="verdictView"><b>Cost case</b>
<span>Is the optimal algorithm worth it?</span><small>dollars on the truck &middot; dollars on the road</small></button>
<button role="tab" id="view-planner" data-view="planner" aria-controls="plannerView"><b>Dispatch planner</b>
<span>Shipment &rarr; loading comparison &rarr; efficient travel</span><small>dollar load &middot; kg packing &middot; modeled cost</small></button>
<button role="tab" id="view-bench" data-view="bench" aria-controls="benchView"><b>Benchmark cases</b>
<span>p20&ndash;p28: the graded revenue cases and the biweekly ones</span><small>dollar objective &middot; 1c bucket sweep</small></button>
</nav>

<section id="verdictView" role="tabpanel" aria-labelledby="view-verdict" hidden>
<div id="verdictTop"></div>
<div class="band grapes"><div><h2>One truck, more orders than room</h2>
<p>The benchmark cases: a day of orders worth more than one truck can carry. The knapsack picks which orders go,
and each order's value is its wholesale revenue minus its delivery cost.</p></div></div>
<div id="verdictLoad"></div>
<div class="band road"><div><h2>Every order ships</h2>
<p>The dispatch planner: nothing is left behind, so the only money in play is the trucks sent. Does it matter
which method loads them?</p></div></div>
<div id="verdictTrips"></div>
<div id="verdictSeason"></div>
<section class="panel"><h2>What this does not show</h2><ul class="notes" id="verdictLimits"></ul></section>
</section>

<section id="plannerView" role="tabpanel" aria-labelledby="view-planner" hidden>
<nav class="tabs steps" id="steps" aria-label="Planner steps">
<button data-step="shipment"><b>1 &middot; Shipment</b><span>Cases, distance and the order pool</span><small id="stepNote-shipment">Start here</small></button>
<button data-step="loading"><b>2 &middot; Loading comparison</b><span>Five methods load each truck by dollars</span><small id="stepNote-loading">Needs a shipment</small></button>
<button data-step="travel"><b>3 &middot; Efficient travel</b><span>Ship every order at the lowest cost found</span><small id="stepNote-travel">Needs step 2</small></button>
</nav>
<div id="plannerAlert"></div>

<div id="step-shipment" class="step">
<section class="panel"><h2>Shipment definition</h2>
<form id="shipForm" class="form" novalidate>
<label for="inCases">Cases to ship, N<input id="inCases" name="cases" type="number" inputmode="numeric" min="1" step="1" required aria-describedby="shipHelp"></label>
<label for="inMiles">One-way distance, D (miles)<input id="inMiles" name="miles" type="number" inputmode="decimal" min="0" step="any" required aria-describedby="shipHelp"></label>
<button class="btn primary" id="shipBtn" type="submit">Generate shipment</button>
</form>
<div id="shipErr" role="alert"></div>
<p class="foot" id="shipHelp"></p>
</section>
<div id="shipOut"></div>
</div>

<div id="step-loading" class="step" hidden></div>
<div id="step-travel" class="step" hidden></div>
</section>

<div id="benchView" role="tabpanel" aria-labelledby="view-bench" hidden>
<div class="tabs" id="tabs" role="tablist" aria-label="Wine cases"></div>
<div id="case" role="tabpanel">
<div class="cards" id="cards"></div>
<section class="panel"><h2>On the truck</h2><div id="truck"></div></section>
<section class="panel"><h2>Algorithm ranking</h2><div id="ranking"></div></section>
<section class="panel"><h2>Where greedy and optimal disagree</h2><div id="diff"></div></section>
<section class="panel" id="sweepPanel"><h2>Hashed DP (1c): how small can the hash table get?</h2><div id="sweep"></div></section>
</div>

<div class="band grapes"><div><h2>Across all cases, p20&ndash;p28</h2>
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
</div>
<p class="foot">The three landscape images are AI-generated illustrations of Sonoma County wine country, not
photographs of a real place. The dispatch planner and the cost case were built with AI assistance as part of the
signature extension; truck figures are simulation parameters.</p>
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

let BENCH = 0, VIEW = null;  // open benchmark case; open view (planner or bench)
function show(i, focus){
  const c = CASES[i], m = by(c), win = m[c.winner], g = m[c.greedy], full = m["1a"];
  BENCH = i;
  document.querySelectorAll("#tabs button").forEach((b, k) => {
    b.setAttribute("aria-selected", k === i); b.tabIndex = k === i ? 0 : -1;
    if (k === i) { $("case").setAttribute("aria-labelledby", b.id); if (focus) b.focus(); }
  });
  if (VIEW === "bench") history.replaceState(null, "", "#" + c.id);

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
  if (s.light) {  // biweekly cases: only the graded 1c run, no bucket sweep
    const r = s.rows[0];
    box.innerHTML = `<ul class="facts">
      <li><b>No bucket sweep on this case.</b> The k sweep (<code>./p3 N --sweep</code>) runs on the graded cases p20&ndash;p24;
        the biweekly cases show only the graded 1c run, to keep the page quick to start.</li>
      <li><b>Graded 1c run:</b> ${fmt(s.states)} states stored with ${fmt(r.comparisons)} key comparisons, about
        ${fmt(r.bytes)} bytes (${s.entry_bytes} B per state, ${s.bucket_bytes} B per bucket), which is ${pct(r.pct_table)} of the
        full table's ${fmt(s.table_bytes)} bytes.</li></ul>`;
    return;
  }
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
addEventListener("resize", () => { if (VIEW === "bench") { opsChart(); sweepPanel(CASES[BENCH]); } });
bars("lossChart", CASES.map(c => { const g = by(c)[c.greedy];
  return {label:c.id, v:g.lost, text:`${usd(g.lost)} (${g.lost_pct}% of ${usd(c.optimal_value)})`}; }), "o");
bars("spaceChart", CASES.map(c => { const h = by(c)["1c"], p = 100 * h.memory / c.full_table;
  return {label:c.id, v:p, text:`${p.toFixed(1)}% (${fmt(h.memory)} of ${fmt(c.full_table)} cells)`}; }), "w", 100);

// ======================================================================= cost case
// The conclusion and the two experiments behind it. Every figure and sentence comes from
// wine_evidence.py (EV); this only lays them out and draws the chart.
const EV = __EVIDENCE__;
const TRIP = {miles: EV.trips ? EV.trips.miles[Math.min(1, EV.trips.miles.length - 1)] : null};  // distance charted
const LOADER_KEYS = ["exact", "greedy", "control"];
const TRUCK_WORDS = {semi:"semi", large:"large box", small:"small box"};
const mixWords = m => ["semi", "large", "small"].filter(k => m[k]).map(k => `${m[k]} ${TRUCK_WORDS[k]}`).join(" + ") || "no truck";
const msText = x => x == null ? "not timed" : fmt(Math.round(x)) + " ms";
const mi = d => fmt(Number(d));
const shareText = (a, b, digits = 2) => { if (!b) return ""; const p = 100 * a / b; return (Number.isInteger(p) ? p : p.toFixed(digits)) + "%"; };

function renderVerdict(){
  const V = EV.verdict, R = EV.revenue, T = EV.trips, t = R.total;
  $("verdictTop").innerHTML = `
    <section class="panel verdict"><p class="kicker">The short answer</p><h2>${esc(V.headline)}</h2><p>${esc(V.summary)}</p></section>
    <div class="cards">${V.cards.map((c, i) => `<div class="card ${["", "g", "n"][i] || "n"}"><div class="label">${esc(c.label)}</div>
      <div class="big">${esc(c.big)}</div><div class="note">${esc(c.note)}</div></div>`).join("")}</div>
    <section class="panel"><h2>The questions, answered from the measurements</h2>${V.answers.map(a => `<div class="qa">
      <h3>${esc(a.question)}</h3><p>${esc(a.answer)}</p><p class="muted">${esc(a.detail)}</p></div>`).join("")}</section>`;

  const top = Math.max(...R.cases.map(c => c.lost), 1);
  const left = (lost, pct, cls) => `<td class="bar">${lost ? `${usd(lost)} (${pct}%)` : "nothing"}<i class="${cls}" style="width:${(100 * lost / top).toFixed(1)}%"></i></td>`;
  $("verdictLoad").innerHTML = `<section class="panel"><h2>What the optimal load is worth over greedy</h2>
    <div class="scroll"><table><thead><tr><th>Case</th><th>Truck</th><th>Optimal load</th><th>Project greedy</th><th>It leaves behind</th>
      <th>Greedy that skips</th><th>It leaves behind</th><th>Exact call</th></tr></thead><tbody>
    ${R.cases.map(c => `<tr><td><a href="#${c.id}">${c.id}</a></td>
      <td class="wrap">${esc(c.title)}<span class="sub">${c.n} orders &middot; ${fmt(c.capacity)} of ${fmt(c.demand)} ${c.unit} fit</span></td>
      <td>${usd(c.optimal_value)}<span class="sub">${c.exact_method} ${esc(c.exact_name)}</span></td>
      <td>${usd(c.greedy_value)}<span class="sub">${c.greedy_method} ${esc(c.greedy_name)}</span></td>
      ${left(c.lost, c.lost_pct, "")}<td>${usd(c.skip_value)}</td>${left(c.skip_lost, c.skip_lost_pct, "h")}
      <td>${msText(c.exact_ms)}<span class="sub">greedy ${msText(c.greedy_ms)}</span></td></tr>`).join("")}
    <tr class="total"><td>All ${t.trucks}</td><td></td><td>${usd(t.optimal_value)}</td><td></td><td>${usd(t.lost)} (${t.lost_pct}%)</td>
      <td></td><td>${usd(t.skip_lost)} (${t.skip_lost_pct}%)</td><td></td></tr>
    </tbody></table></div>
    <p class="foot">Left behind is the optimal load's value minus that greedy's: money that stays on the dock. The project's greedy
    (2a, 2b) takes orders by value per unit of weight and stops at the first one that does not fit, as the assignment specifies.
    The greedy that skips is a control: the same order, but it passes over an order that does not fit and keeps going. ${R.timing_runs
      ? `Solver calls are the median of ${R.timing_runs} runs on this machine and include starting <code>./p3</code>.` : ""}
    Open a case for its truck drawing and the full ranking.</p></section>`;

  if (T) renderTrips(T);
  else $("verdictTrips").innerHTML = `<div class="alert info"><h3>The trip sweep has not been run yet</h3>
    <p>This half of the cost case comes from a saved experiment, <code>output/trip_sweep.json</code>, and that file is missing.
    Run it once from the project folder, then restart the page:</p><pre class="cmd">${esc(EV.sweep_command)}</pre>
    <p class="muted">It plans every shipment size at three distances with exact loading, greedy loading and a no-algorithm control,
    and takes about 25 minutes. Until then the conclusion above covers the benchmark trucks only.</p></div>`;
  renderSeason(EV.season);
  $("verdictLimits").innerHTML = V.limits.map(n => `<li>${esc(n)}</li>`).join("");
}

// A year of biweekly trucks (wine_biweekly.py season): the dollar-valued knapsack with mixed formats
// and late penalties, run 26 times. One bar pair per run: what each greedy left on the dock.
function renderSeason(S){
  if (!S) { $("verdictSeason").innerHTML = `<div class="alert info"><h3>The biweekly season has not been run yet</h3>
    <p>This part comes from <code>output/biweekly_season.json</code>. Run it once from the project folder (a few seconds), then
    restart the page:</p><pre class="cmd">${esc(EV.season_command)}</pre></div>`; return; }
  const n = S.runs.length, top = Math.max(...S.runs.map(r => r.lost), 1);
  const stale = S.current === false ? `<div class="alert info"><h3>This season describes an earlier setup</h3>
    <p>The wine catalog, distances or format mix changed after ${esc(S.generated)}. Run it again:</p>
    <pre class="cmd">${esc(EV.season_command)}</pre></div>` : "";
  const cell = (lost, cls) => `<td class="bar">${lost ? usd(lost) : "nothing"}<i class="${cls}" style="width:${(100 * lost / top).toFixed(1)}%"></i></td>`;
  $("verdictSeason").innerHTML = stale + `<section class="panel"><h2>A year of biweekly trucks: ${n} runs</h2>
    <div class="cards">
      <div class="card"><div class="label">Optimal loads, whole season</div><div class="big">${usd(S.total_exact)}</div>
        <div class="note">${n} trucks of ${fmt(S.capacity)} kg, at least ${S.orders_per_run} orders waiting each time</div></div>
      <div class="card g"><div class="label">Left on the dock by the project greedy</div><div class="big">${usd(S.total_lost)}</div>
        <div class="note">${S.lost_pct} of the optimal value; optimal ahead in ${S.ahead} of ${n} runs</div></div>
      <div class="card n"><div class="label">Left by a greedy that skips misfits</div><div class="big">${usd(S.total_skip_lost)}</div>
        <div class="note">${S.skip_lost_pct}; optimal ahead in ${S.skip_ahead} of ${n} runs</div></div></div>
    <details class="orders"><summary>Every run of the season</summary>
    <div class="scroll tall"><table class="n2"><thead><tr><th>Run</th><th>Orders</th><th>Demand</th><th>Due-now penalty pool</th>
      <th>Optimal load</th><th>Project greedy leaves</th><th>Skipping greedy leaves</th></tr></thead><tbody>
    ${S.runs.map(r => `<tr${r.week === S.worst ? ' class="win"' : ""}><td>${r.week}</td><td>${r.n}</td><td>${kg(r.demand_kg)}</td>
      <td>${usd(r.due_late_pool)}</td><td>${usd(r.exact)}</td>${cell(r.lost, "")}${cell(r.skip_lost, "h")}</tr>`).join("")}
    </tbody></table></div></details>
    <p class="foot">Each run draws a fresh pool of orders at about twice the truck's payload, with mixed product formats (Montgomery
    County warehouse sizes), California bottle prices and a Must-Arrive-By day; an order due this run and left behind costs 3% of its
    wholesale revenue. Value = wholesale revenue + late penalty avoided, weight = packed kg. ${S.solver === "./p3"
      ? "Optimal is our 1b and the project greedy is our 2a, both run through <code>./p3 --method</code>;"
      : "Solved with the Python DP and a Python copy of the graded greedy;"} the skipping greedy is a Python control.
    Run ${esc(S.generated)}. Re-run with <code>${esc(EV.season_command)}</code>.</p></section>`;
}

function renderTrips(T){
  const L = T.loaders, dot = {exact:"", greedy:" g", control:" h"}, bar = {exact:"w", greedy:"", control:"h"};
  const off = T.exceptions.reduce((n, g) => n + g.rows.length, 0);
  const stale = T.current === false ? `<div class="alert info"><h3>This sweep describes an earlier setup</h3>
    <p>The wine catalog or the truck figures have changed since the sweep was run on ${esc(T.generated)}. Its numbers are still
    what was measured then. Run it again to measure the current setup:</p><pre class="cmd">${esc(EV.sweep_command)}</pre></div>` : "";
  const cell = l => l.extra_cents == null ? "no plan" : l.extra_cents === 0 ? `<span class="ok">&#10003; lowest</span>`
    : `+${cents(l.extra_cents)}<span class="sub">${mixWords(l.counts)}</span>`;
  $("verdictTrips").innerHTML = stale + `
    <section class="panel"><h2>What each way of loading paid, over ${fmt(T.scenarios)} shipments</h2>
      <div class="scroll"><table><thead><tr><th>Loader</th><th>How it fills a truck</th><th>At the lowest possible cost</th>
        <th>Paid more in</th><th>Extra paid</th><th>All shipments</th></tr></thead><tbody>
      ${LOADER_KEYS.map(k => `<tr class="${L[k].above === 0 ? "win" : ""}"><td><i class="dotm${dot[k]}"></i>${esc(L[k].label)}</td>
        <td class="wrap">${esc(L[k].note)}</td><td>${fmt(L[k].at_floor)}<span class="sub">${shareText(L[k].at_floor, T.scenarios)}</span></td>
        <td>${fmt(L[k].above)}</td><td>${cents(L[k].above_cents)}</td><td>${cents(L[k].total_cents)}</td></tr>`).join("")}
      </tbody></table></div>
      <p class="foot">The lowest possible cost is the cheapest mix of trucks whose combined payload covers the shipment. No plan can
      cost less, whatever loads the trucks, because a cheaper mix cannot carry the weight. A loader pays more when it cannot fit
      every order into that mix and has to fall back to the next one. Sweep run ${esc(T.generated)}: ${fmt(T.sizes)} shipment sizes
      (${fmt(T.size_from)} to ${fmt(T.size_to)} cases) at ${T.miles.map(mi).join(", ")} miles, each planned by the dispatch planner's
      step 3, in about ${Math.max(1, Math.round(T.work.elapsed_s / 60))} minutes.${T.limited || T.failed ? ` ${fmt(T.limited)} plans hit a
      resource limit and ${fmt(T.failed)} shipments have no complete result; those are left out of the totals.` : ""}</p>
    </section>
    <section class="panel"><h2>The delivery bill by shipment size</h2>
      ${tabRow("tripTabs", T.by_miles.map(b => ({key:b.miles, title:`${mi(b.miles)} miles`, sub:"one way",
        small:`greedy paid more in ${fmt(b.greedy_above)}`})), TRIP.miles, "Distance to view")}
      <div class="stairs scroll" id="tripChart"></div>
      <div class="legend"><span><i class="sw line"></i>lowest possible cost${L.exact.above === 0 ? ", which exact loading paid every time" : ""}</span>
        ${L.exact.above ? `<span><i class="sw w" style="border-radius:50%"></i>exact loading paid more</span>` : ""}
        <span><i class="sw dia"></i>greedy paid more</span><span><i class="sw ring"></i>no algorithm paid more</span></div>
      <p class="foot" id="tripNote"></p>
    </section>
    <section class="panel"><h2>When the loader matters: room to spare in the cheapest truck mix</h2>
      <div class="scroll"><table class="n2"><thead><tr><th>Payload to spare</th><th>Shipments</th><th>Exact paid more</th>
        <th>Greedy paid more</th><th>No algorithm paid more</th></tr></thead><tbody>
      ${T.bands.map(b => `<tr><td>${b.to == null ? `${fmt(b.from)} kg or more` : `${fmt(b.from)} to under ${fmt(b.to)} kg`}</td><td>${fmt(b.scenarios)}</td>
        ${LOADER_KEYS.map(k => `<td class="bar">${fmt(b.above[k])}<span class="sub">${shareText(b.above[k], b.scenarios, 1) || "&nbsp;"}</span>
          <i class="${bar[k]}" style="width:${b.scenarios ? (100 * b.above[k] / b.scenarios).toFixed(1) : 0}%"></i></td>`).join("")}</tr>`).join("")}
      </tbody></table></div>
      <p class="foot">Payload to spare is the combined payload of the cheapest truck mix minus the shipment's weight. A regular order
      weighs ${fmt(EV.model.order_kg[0])} to ${fmt(EV.model.order_kg[1])} kg. When the whole mix has less to spare than a small order, nearly
      every truck has to be filled to the kilogram, and that is the problem the exact DP solves. With more room, the orders fit any
      sensible way and the loader stops mattering.</p>
    </section>
    <section class="panel"><h2>Every shipment where a loader paid more</h2>
      <details class="orders"><summary>All ${plural(off, "shipment")} where at least one loader missed the lowest possible cost</summary>
      <div class="scroll tall"><table class="n2"><thead><tr><th>Cases</th><th>Distance</th><th>Weight</th><th>Cheapest mix</th><th>To spare</th>
        ${LOADER_KEYS.map(k => `<th>${esc(L[k].label)}</th>`).join("")}</tr></thead><tbody>
      ${T.exceptions.map(g => g.rows.map(r => `<tr><td>${fmt(g.cases)}</td><td>${mi(r.miles)} mi</td><td>${kg(g.kg)}</td>
        <td>${r.floor_mix ? mixWords(r.floor_mix) : "n/a"}<span class="sub">${cents(r.floor_cents)}</span></td><td>${r.slack_kg == null ? "n/a" : kg(r.slack_kg)}</td>
        ${LOADER_KEYS.map(k => `<td>${cell(r.loaders[k])}</td>`).join("")}</tr>`).join("")).join("")}
      </tbody></table></div></details>
      <p class="foot">Each amount is what that loader paid above the lowest possible cost, with the truck mix it ended up sending.
      Catalog <code>${esc(T.catalog.fingerprint)}</code> (${fmt(T.catalog.wines)} wines)${T.current === true ? ", the one in use now" : ""}.
      Re-run with <code>${esc(EV.sweep_command)}</code>.</p>
    </section>`;
  bindTabRow("tripTabs", (key, focus) => { TRIP.miles = key; renderTrips(T); if (focus) refocus("tripTabs", key); });
  drawTripChart(T);
}

// The cost floor against shipment size is a staircase: one tread per truck mix. Marks sit where a
// loader paid more than the floor.
function drawTripChart(T){
  const box = $("tripChart"), m = TRIP.miles, steps = T.steps[m] || [], L = T.loaders;
  if (!box) return;
  if (!steps.length) { box.innerHTML = "<p>No shipments were swept at this distance.</p>"; return; }
  const W = Math.max(560, Math.floor(box.clientWidth)), H = 330, left = 70, right = 18, top = 16, bottom = 44;
  const pts = [];
  T.exceptions.forEach(g => g.rows.filter(r => r.miles === m).forEach(r => ["control", "greedy", "exact"].forEach(k => {
    const l = r.loaders[k];
    if (l.extra_cents > 0) pts.push({k, cases:g.cases, kg:g.kg, cost:l.cost_cents, extra:l.extra_cents, counts:l.counts, r});
  })));
  const x0 = T.size_from, x1 = Math.max(T.size_to, x0 + 1);
  const yTop = Math.max(...steps.map(s => s[1]), ...pts.map(p => p.cost)) * 1.06;
  const x = n => left + (n - x0) / (x1 - x0) * (W - left - right), y = c => top + (1 - c / yTop) * (H - top - bottom);
  const nice = v => { const p = 10 ** Math.floor(Math.log10(v)), f = v / p; return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * p; };
  let g = "";
  for (let v = 0, step = nice(yTop / 5); v <= yTop; v += step)
    g += `<line class="grid" x1="${left}" x2="${W - right}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}"/>
      <text x="${left - 8}" y="${(y(v) + 4).toFixed(1)}" text-anchor="end">$${fmt(v / 100)}</text>`;
  for (let step = nice((x1 - x0) / 6), v = Math.ceil(x0 / step) * step; v <= x1; v += step)
    g += `<text x="${x(v).toFixed(1)}" y="${H - bottom + 18}" text-anchor="middle">${fmt(v)}</text>`;
  g += `<text x="${(left + W - right) / 2}" y="${H - 6}" text-anchor="middle">cases in the shipment</text>`;
  let d = "", labels = "";
  steps.forEach((s, i) => {
    const xa = x(s[0]), xb = x(i + 1 < steps.length ? steps[i + 1][0] : x1), yy = y(s[1]);
    const mix = mixWords({small:s[2], large:s[3], semi:s[4]}), until = i + 1 < steps.length ? steps[i + 1][0] - 1 : T.size_to;
    d += `${i ? "L" : "M"}${xa.toFixed(1)} ${yy.toFixed(1)}L${xb.toFixed(1)} ${yy.toFixed(1)}`;
    g += `<rect class="tread" x="${xa.toFixed(1)}" y="${top}" width="${Math.max(1, xb - xa).toFixed(1)}" height="${H - top - bottom}">
      <title>${fmt(s[0])} to ${fmt(until)} cases: ${mix}, ${cents(s[1])}</title></rect>`;
    const short = mix.replace(/ box/g, "");  // label a tread only when the words fit on it
    if (xb - xa > short.length * 6.4 + 8) labels += `<text x="${((xa + xb) / 2).toFixed(1)}" y="${(yy - 8).toFixed(1)}" text-anchor="middle">${short}</text>`;
  });
  g += `<path class="floor" d="${d}"/>${labels}`;
  pts.forEach(p => {
    const cx = x(p.cases).toFixed(1), cy = y(p.cost).toFixed(1);
    const shape = p.k === "control" ? `<circle cx="${cx}" cy="${cy}" r="6.5"/>`
      : p.k === "greedy" ? `<rect x="${cx - 4}" y="${cy - 4}" width="8" height="8" transform="rotate(45 ${cx} ${cy})"/>`
      : `<circle cx="${cx}" cy="${cy}" r="4.6"/>`;
    g += `<g class="miss ${p.k}"><title>${fmt(p.cases)} cases, ${kg(p.kg)}: ${esc(L[p.k].label.toLowerCase())} paid ${cents(p.cost)} with ${mixWords(p.counts)}, ${cents(p.extra)} above the lowest possible cost (${mixWords(p.r.floor_mix)}, ${kg(p.r.slack_kg)} to spare)</title>${shape}</g>`;
  });
  box.innerHTML = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img"
    aria-label="Lowest possible delivery cost against shipment size at ${mi(m)} miles, with the shipments where a loader paid more">${g}</svg>`;
  const b = T.by_miles.find(row => row.miles === m);
  $("tripNote").innerHTML = `At ${mi(m)} miles one way, the lowest possible cost of all ${fmt(b.scenarios)} shipments adds up to
    ${cents(b.floor_cents)}. ${LOADER_KEYS.map(k => `${esc(L[k].label)} paid ${b[k + "_above_cents"] ? `${cents(b[k + "_above_cents"])} more, in
    ${plural(b[k + "_above"], "shipment")}` : "nothing more"}`).join("; ")}. Each tread is one truck mix: the bill jumps when the shipment
    outgrows it, and stays flat in between. Hover a tread for its mix or a mark for the shipment.`;
}

// ======================================================================= views and routing
// #verdict (and no hash) opens the cost case; #p20..#p24 (and #benchmarks) the original benchmark
// cases; #planner/<step> the planner.
const TITLES = {verdict:"Wine dispatch: is the optimal algorithm worth it?", planner:"Wine dispatch planner",
  bench:"Wine dispatch: which knapsack algorithm?"};
function setView(v){
  if (VIEW === v) return;
  VIEW = v;
  document.querySelectorAll("#views button").forEach(b => {
    const on = b.dataset.view === v; b.setAttribute("aria-selected", on); b.tabIndex = on ? 0 : -1; });
  $("verdictView").hidden = v !== "verdict";
  $("plannerView").hidden = v !== "planner";
  $("benchView").hidden = v !== "bench";
  document.querySelectorAll(".hero [data-for]").forEach(el => { el.hidden = el.dataset.for !== v; });
  document.title = TITLES[v];
  if (v === "bench") { opsChart(); show(BENCH); }  // draw the charts at the width they really get
  if (v === "verdict") renderVerdict();
}

function route(){
  const i = fromHash(), h = location.hash;
  if (i >= 0) { setView("bench"); show(i); return; }
  if (h === "#benchmarks") { setView("bench"); return; }
  const m = /^#planner(?:\/(shipment|loading|travel))?$/.exec(h);
  if (m) { setView("planner"); plannerStep(m[1] || PL.step); return; }
  setView("verdict");
}

// Arrow keys, Home and End move along a row of tabs, as in the case tabs above.
function arrowKeys(list, pick){
  list.addEventListener("keydown", e => {
    const items = [...list.querySelectorAll("button:not(:disabled)")], at = items.indexOf(e.target.closest("button"));
    const step = {ArrowRight:1, ArrowLeft:-1}[e.key];
    if (at < 0 || !(step || e.key === "Home" || e.key === "End")) return;
    e.preventDefault();
    const next = items[e.key === "Home" ? 0 : e.key === "End" ? items.length - 1 : (at + step + items.length) % items.length];
    next.focus(); pick(next);
  });
}

$("views").onclick = e => { const b = e.target.closest("button"); if (b) goView(b.dataset.view); };
arrowKeys($("views"), b => goView(b.dataset.view));
function goView(v){ location.hash = v === "bench" ? "#" + CASES[BENCH].id : v === "planner" ? "#planner/" + PL.step : "#verdict"; }
addEventListener("resize", () => { if (VIEW === "verdict" && EV.trips) drawTripChart(EV.trips); });

// ======================================================================= dispatch planner
// Everything below only sends inputs to /api/planner/* and draws what the backend returns.
const PL = {setup:null, setupError:null, scenario:null, slots:{}, step:"shipment", truck:"semi", method:"1a", seq:0, busy:false};
const cents = c => c == null ? "n/a" : (c < 0 ? "-" : "") + "$" + (Math.abs(c) / 100).toLocaleString("en-US", {minimumFractionDigits:2, maximumFractionDigits:2});
const kg = x => fmt(x) + " kg";
const pctx = (p, d = 1) => p == null ? "n/a" : p.toFixed(d) + "%";
const bytesx = b => b == null ? "n/a" : b < 1e3 ? fmt(b) + " B" : bytes(b);
const plural = (n, word) => `${fmt(n)} ${word}${n === 1 ? "" : "s"}`;
const join = a => a.length < 2 ? a.join("") : a.slice(0, -1).join(", ") + " and " + a[a.length - 1];
const methodName = id => (PL.setup ? PL.setup.config.methods.find(m => m.id === id) || {} : {}).name || id;
const vehicle = key => PL.setup.config.vehicles.find(v => v.key === key);
const slot = () => PL.scenario ? (PL.slots[PL.scenario.id] = PL.slots[PL.scenario.id] || {}) : null;
const fmtLabel = key => { const f = (PL.setup?.config?.formats || []).find(x => x.key === key);
  const t = f ? f.label.split(" (")[0] : key.replace(/_/g, " "); return t.charAt(0).toLowerCase() + t.slice(1); };
const orderMap = () => Object.fromEntries(PL.scenario.orders.map(o => [o.id, o]));

async function api(path, body){
  let res, data = null;
  try {
    res = await fetch(path, body ? {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)} : {});
  } catch (e) {
    throw {code:"network", message:"The planner server did not answer. Check that wine_web.py is still running, then try again."};
  }
  try { data = await res.json(); } catch (e) { data = null; }
  if (!res.ok || !data || data.error)
    throw (data && data.error) || {code:"http_" + res.status, message:`The server answered ${res.status} without details.`};
  return data;
}

function alertBox(err, title, retry){
  return `<div class="alert"><h3>${esc(title || "Something went wrong")}</h3><p>${esc(err.message || String(err))}</p>
    ${err.hint ? `<p class="muted">${esc(err.hint)}</p>` : ""}
    ${retry ? `<p><button class="btn" type="button" data-retry="${retry}">Try again</button></p>` : ""}</div>`;
}
const busyBox = text => `<section class="panel"><p class="busy" role="status">${esc(text)}</p></section>`;

// ----------------------------------------------------------------------- steps
function canEnter(step){
  if (step === "shipment") return true;
  const ready = PL.setup && PL.setup.catalog.ready && PL.scenario && !PL.dirty;
  if (step === "loading") return !!ready;
  return !!ready && !!slot().loading;
}

function updateSteps(){
  const s = PL.scenario && slot();
  const notes = {
    shipment: PL.scenario ? `${fmt(PL.scenario.cases)} cases &middot; ${fmt(PL.scenario.miles)} mi${PL.dirty ? " &middot; inputs changed" : ""}` : "Start here",
    loading: !PL.scenario || PL.dirty ? "Needs a shipment" : s.loading ? "15 loads ready" : s.loadingBusy ? "Running&hellip;" : "Ready to run",
    travel: !s || !s.loading || PL.dirty ? "Needs step 2" : s.travel ? "5 plans ready" : s.travelBusy ? "Planning&hellip;" : "Ready to plan",
  };
  document.querySelectorAll("#steps button").forEach(b => {
    const step = b.dataset.step;
    b.disabled = !canEnter(step);
    if (step === PL.step) b.setAttribute("aria-current", "step"); else b.removeAttribute("aria-current");
    b.classList.toggle("done", step === "loading" ? !!(s && s.loading) : step === "travel" ? !!(s && s.travel) : !!PL.scenario);
    $("stepNote-" + step).innerHTML = notes[step];
  });
}

function plannerStep(step, push){
  if (!canEnter(step)) step = "shipment";
  if (push && location.hash !== "#planner/" + step) { PL.step = step; location.hash = "#planner/" + step; return; }
  const moved = PL.step !== step;
  PL.step = step;
  if (VIEW === "planner" && location.hash !== "#planner/" + step) history.replaceState(null, "", "#planner/" + step);
  ["shipment", "loading", "travel"].forEach(k => { $("step-" + k).hidden = k !== step; });
  updateSteps();
  if (step === "loading") ensureLoading();
  if (step === "travel") ensureTravel();
  if (moved) $("steps").scrollIntoView({block:"nearest"});
}

$("steps").onclick = e => { const b = e.target.closest("button"); if (b && !b.disabled) plannerStep(b.dataset.step, true); };
document.addEventListener("click", e => {
  const go = e.target.closest("[data-go]");
  if (go) { plannerStep(go.dataset.go, true); return; }
  const retry = e.target.closest("[data-retry]");
  if (!retry) return;
  const what = retry.dataset.retry, s = slot();
  if (what === "setup") loadSetup();
  if (what === "loading" && s) { s.loadingError = null; ensureLoading(); }
  if (what === "travel" && s) { s.travelError = null; ensureTravel(); }
});

// ----------------------------------------------------------------------- step 1: shipment
async function loadSetup(){
  PL.setupError = null;
  $("plannerAlert").innerHTML = busyBox("Checking the wine catalog");
  try { PL.setup = await api("/api/planner/setup"); }
  catch (err) { PL.setupError = err; }
  renderSetup();
}

function renderSetup(){
  const box = $("plannerAlert");
  if (PL.setupError) { box.innerHTML = alertBox(PL.setupError, "The planner could not start", "setup"); updateSteps(); return; }
  const cat = PL.setup.catalog, cfg = PL.setup.config, lim = cfg.limits;
  if (!$("inCases").value) $("inCases").value = cfg.defaults.cases;
  if (!$("inMiles").value) $("inMiles").value = cfg.defaults.miles;
  $("inCases").max = lim.max_cases; $("inMiles").max = lim.max_miles;
  const shares = cfg.formats.map(f => ({key:f.key, label:f.label, share:(cfg.format_share || {})[f.key] || 0}))
    .sort((a, b) => b.share - a.share).slice(0, 3).map(f => `${esc(fmtLabel(f.key))} ${Math.round(f.share * 100)}%`);
  $("shipHelp").innerHTML = `N is 1 to ${fmt(lim.max_cases)} standard-case equivalents (12 &times; 750 ml);
    ${Math.round(cfg.sparkling_share * 100)}% of them (rounded down) are sparkling. Orders hold ${cfg.order_cases[0]} to
    ${cfg.order_cases[1]} case-equivalents (seed ${cfg.seed}), each in one product format drawn from the Montgomery County
    warehouse sales mix (${shares.join(", ")}, then ${cfg.formats.length - 3} smaller formats); packed kg depends on the format.
    Each order has a due day; one due within this ${cfg.biweek_days}-day run and left behind costs ${Math.round(cfg.late_rate * 100)}%
    of its wholesale revenue. D is the one-way distance, up to ${fmt(lim.max_miles)} miles; every dispatch is priced as a round trip.`;
  box.innerHTML = cat.ready ? "" : `<div class="alert info"><h3>Planner setup needed: build the wine catalog</h3>
    <p>The planner draws its orders from the <code>wines</code> table in <code>${esc(cat.path)}</code>, and that file is not
    ready (${esc(cat.message)}). Run this once from the project folder, then reload the page:</p>
    <pre class="cmd">${esc(cat.command)}</pre>
    <p class="muted">It downloads California wine names from the Hugging Face datasets API into the local SQLite file. The
    benchmark cases do not need it: <a href="#benchmarks">open the benchmark cases</a>.</p>
    <p><button class="btn" type="button" data-retry="setup">Check again</button></p></div>`;
  $("shipBtn").disabled = !cat.ready;
  updateSteps();
}

function fieldError(err){
  ["inCases", "inMiles"].forEach(id => $(id).removeAttribute("aria-invalid"));
  if (!err) { $("shipErr").innerHTML = ""; return; }
  if (err.field === "cases") $("inCases").setAttribute("aria-invalid", "true");
  if (err.field === "miles") $("inMiles").setAttribute("aria-invalid", "true");
  $("shipErr").innerHTML = alertBox(err, err.code === "missing_category" ? "The catalog is missing a wine category"
    : err.code && err.code.startsWith("catalog") ? "The wine catalog is not ready" : "Check the shipment inputs");
}

// Does the form still describe the shipment on screen? If not, steps 2 and 3 wait for a new one.
function inputsChanged(){
  if (!PL.scenario) return false;
  const n = $("inCases").value.trim(), d = $("inMiles").value.trim();
  return n !== String(PL.scenario.cases) || !(d !== "" && Number(d) === Number(PL.scenario.miles));
}
["inCases", "inMiles"].forEach(id => $(id).addEventListener("input", () => {
  const was = PL.dirty; PL.dirty = inputsChanged();
  $(id).removeAttribute("aria-invalid");
  if (was !== PL.dirty) renderShipment();
  updateSteps();
}));

$("shipForm").onsubmit = async e => {
  e.preventDefault();
  if (PL.busy) return;
  const seq = ++PL.seq, body = {cases:$("inCases").value.trim(), miles:$("inMiles").value.trim()};
  PL.busy = true; $("shipBtn").disabled = true; $("shipBtn").textContent = "Generating…"; fieldError(null);
  try {
    const data = await api("/api/planner/shipment", body);
    if (seq !== PL.seq) return;  // a newer request owns the form
    PL.scenario = data.scenario; PL.dirty = false;
    slot();
    renderShipment();
  } catch (err) {
    if (seq === PL.seq) fieldError(err);
  } finally {
    if (seq === PL.seq) { PL.busy = false; $("shipBtn").disabled = !(PL.setup && PL.setup.catalog.ready); $("shipBtn").textContent = "Generate shipment"; }
    updateSteps();
  }
};

function costTable(sc){
  const rows = sc.costs.map(c => `<tr><td>${esc(c.name)}</td><td>${kg(c.payload_kg)}</td><td>${c.inputs.mpg}</td>
    <td>$${c.inputs.driver_per_hour}/h at ${c.inputs.mph} mph</td><td>${cents(c.fixed_cents)}</td><td>${cents(c.fuel_cents)}</td>
    <td>${cents(c.labor_cents)}</td><td>${cents(c.vehicle_cents)}</td><td><b>${cents(c.cents)}</b></td></tr>`).join("");
  return `<div class="scroll"><table><thead><tr><th>Truck</th><th>Payload</th><th>MPG</th><th>Driver</th><th>Fixed</th>
    <th>Fuel</th><th>Labor</th><th>Vehicle</th><th>Per dispatch</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

function renderShipment(){
  const out = $("shipOut"), sc = PL.scenario;
  if (!sc) { out.innerHTML = ""; return; }
  const cfg = PL.setup.config, rt = sc.costs[0].round_trip_miles;
  const stale = PL.dirty ? `<div class="alert info"><h3>The inputs no longer match this shipment</h3>
    <p>Generate the shipment again to continue. Steps 2 and 3 stay locked until the shipment on screen matches the form.</p></div>` : "";
  const cards = sc.costs.map(c => `<div class="card ${c.vehicle === "semi" ? "" : c.vehicle === "large" ? "g" : "n"}">
      <div class="label">${esc(c.short)} &middot; ${kg(c.payload_kg)} payload</div><div class="big">${cents(c.cents)}</div>
      <div class="note">per dispatch at ${fmt(rt)} round-trip miles</div></div>`).join("");
  out.innerHTML = stale + `
    <div class="cards">
      <div class="card"><div class="label">Shipment</div><div class="big">${fmt(sc.cases)} cases</div>
        <div class="note">${plural(sc.order_count, "order")}, scenario <code>${esc(sc.id)}</code></div></div>
      <div class="card g"><div class="label">Order mix</div><div class="big">${fmt(sc.mix.still.cases)} still &middot; ${fmt(sc.mix.sparkling.cases)} sparkling</div>
        <div class="note">${Object.entries(sc.formats || {}).sort((a, b) => b[1] - a[1]).map(([k, n]) => `${n} ${esc(fmtLabel(k))}`).join(", ")}</div></div>
      <div class="card"><div class="label">Due this run</div><div class="big">${plural(sc.due_this_run, "order")}</div>
        <div class="note">${usd(sc.late_pool)} in late penalties if all of them stay behind (${Math.round(sc.late_rate * 100)}% of their revenue)</div></div>
      <div class="card n"><div class="label">Total weight</div><div class="big">${kg(sc.shipment_kg)}</div>
        <div class="note">${fmt(sc.mix.still.kg)} kg still + ${fmt(sc.mix.sparkling.kg)} kg sparkling</div></div>
    </div>
    <section class="panel"><h2>Truck costs at D = ${fmt(Number(sc.miles))} miles</h2>
      <div class="cards">${cards}</div>
      <p class="eq">dispatch_cost = fixed + fuel + labor + vehicle_expense<br>
        fuel = 2D &times; $${cfg.fuel_per_gallon} / MPG &nbsp;&middot;&nbsp; labor = 2D &times; driver $/h / mph &nbsp;&middot;&nbsp; vehicle_expense = 2D &times; vehicle $/mile</p>
      ${costTable(sc)}
      <p class="foot">Simulation parameters, not quotes: payload, fuel economy, driver pay, speed and per-mile vehicle cost are
      modeled figures (vehicle expense excludes fuel and labor). Each total is rounded to the cent once; the parts are rounded
      only for display. Step 2 maximizes order value in dollars; these costs enter only in step 3, which packs every order by kg.</p>
    </section>
    <section class="panel"><h2>The order pool</h2>
      <details class="orders"><summary>All ${plural(sc.order_count, "order")} in shipment order</summary>
      <div class="scroll tall"><table><thead><tr><th>Order</th><th>Wine</th><th>Format</th><th>Cases (eq.)</th><th>kg</th>
        <th>Due day</th><th>Revenue</th><th>Value</th></tr></thead><tbody>
      ${sc.orders.map(o => `<tr><td>${esc(o.id)}</td><td>${esc(o.variety)} <span class="muted">#${o.wine_id} &middot; ${o.category}</span></td>
        <td>${o.units} &times; ${esc(fmtLabel(o.format_key))}</td><td>${o.cases}</td><td>${fmt(o.kg)}</td>
        <td>${o.due_day < sc.biweek_days ? `day ${o.due_day}` : `day ${o.due_day} <span class="muted">(next run)</span>`}</td>
        <td>${usd(o.revenue)}</td><td>${usd(o.value)}${o.late ? `<span class="sub">incl. ${usd(o.late)} late</span>` : ""}</td></tr>`).join("")}
      </tbody></table></div></details>
      <p class="foot">Pool <code>${esc(sc.pool_id)}</code> from ${fmt(sc.catalog.wines)} catalog wines (${fmt(sc.catalog.sparkling)} sparkling),
      seed ${sc.seed}. The same N and catalog always give these orders; changing D changes only the costs.</p>
    </section>
    <div class="actions"><span></span><button class="btn primary" type="button" data-go="loading" ${PL.dirty ? "disabled" : ""}>
      Continue to the loading comparison</button></div>`;
}

// ----------------------------------------------------------------------- trucks
// The benchmark truck drawing, sized to one truck's payload. Blocks are orders, as wide as their
// share of the payload: wine for still, gold for sparkling.
function truckSvg(key, payload, orders, label){
  const X = 10, Y = 12, BW = 770, BH = 92, s = BW / payload;
  let x = X, crates = "";
  orders.slice().sort((a, b) => b.kg - a.kg || a.index - b.index).forEach((o, k) => {
    const w = o.kg * s, pad = Math.min(1.5, w * .15);
    crates += `<rect class="crate${o.category === "sparkling" ? " sp" : ""}" x="${(x + pad / 2).toFixed(2)}" y="${Y}"
      width="${Math.max(.5, w - pad).toFixed(2)}" height="${BH}" rx="${Math.min(3, w / 3).toFixed(2)}" style="--d:${Math.min(k, 80) * 9}ms">
      <title>${esc(`${o.id}: ${o.variety}, ${o.category}, ${o.cases} cases, ${fmt(o.kg)} kg`)}</title></rect>`;
    x += w;
  });
  const used = orders.reduce((t, o) => t + o.kg, 0), free = payload - used, id = "h" + Math.random().toString(36).slice(2, 8);
  const gap = free > 0 ? `<rect x="${x.toFixed(2)}" y="${Y}" width="${(free * s).toFixed(2)}" height="${BH}" fill="url(#${id})">
    <title>${fmt(free)} kg of payload left</title></rect>` : "";
  const wheel = cx => `<circle class="steel" cx="${cx}" cy="124" r="17"/><circle class="hub" cx="${cx}" cy="124" r="6"/>`;
  const semi = key === "semi", dx = semi ? 14 : 0;
  const wheels = {small:[120, 640, 900], large:[90, 132, 640, 682, 900], semi:[560, 602, 644, 846, 912]}[key] || [640, 900];
  return `<svg viewBox="0 0 1000 146" role="img" aria-label="${esc(label)}">
    <defs><pattern id="${id}" width="9" height="9" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
      <line class="hatch" x1="0" y1="0" x2="0" y2="9"/></pattern></defs>
    <rect class="bay" x="6" y="8" width="778" height="100" rx="8"/>${crates}${gap}
    ${semi ? `<rect class="hitch" x="780" y="100" width="40" height="8" rx="2"/>` : ""}
    <g transform="translate(${dx} 0)"><path class="cab" d="M792 44h74q10 0 17 7l34 33h37q12 0 12 12v24H792z"/>
    <path class="glassy" d="M802 54h62q5 0 9 4l25 25h-96z"/>
    <rect class="lamp" x="954" y="98" width="12" height="8" rx="2"/></g>
    <rect class="steel" x="6" y="108" width="${semi ? 774 : 786}" height="12" rx="3"/>
    ${semi ? `<rect class="steel" x="${792 + dx}" y="108" width="${170 - dx}" height="12" rx="3"/>` : ""}
    ${wheels.map(wheel).join("")}</svg>`;
}

function rigFigure(key, payload, ids, title, sub, right){
  const om = orderMap(), orders = ids.map(i => om[i]);
  const used = orders.reduce((t, o) => t + o.kg, 0);
  return `<figure class="rig"><figcaption class="rigcap"><span><b>${title}</b> <span class="muted">${sub}</span></span>
    <span class="v">${right || `${plural(orders.length, "order")} &middot; ${fmt(used)} / ${kg(payload)}`}</span></figcaption>
    ${truckSvg(key, payload, orders, `${title}: ${orders.length} orders, ${fmt(used)} of ${fmt(payload)} kg`)}</figure>`;
}

const truckLegend = `<div class="legend"><span><i class="sw w"></i>still order</span><span><i class="sw o"></i>sparkling order</span>
  <span><i class="sw e"></i>payload left</span></div>`;

function tabRow(id, items, current, label){
  return `<div class="tabs compact" id="${id}" role="tablist" aria-label="${esc(label)}">${items.map(it => `
    <button role="tab" data-key="${it.key}" aria-selected="${it.key === current}" tabindex="${it.key === current ? 0 : -1}">
    <b>${it.title}</b><span>${it.sub}</span>${it.small ? `<small>${it.small}</small>` : ""}</button>`).join("")}</div>`;
}

function bindTabRow(id, pick){
  const list = $(id);
  if (!list) return;
  list.onclick = e => { const b = e.target.closest("button"); if (b) pick(b.dataset.key, true); };
  arrowKeys(list, b => pick(b.dataset.key, true));
}

function refocus(id, key){ const b = document.querySelector(`#${id} button[data-key="${key}"]`); if (b) b.focus(); }

// ----------------------------------------------------------------------- step 2: loading
async function ensureLoading(){
  const sc = PL.scenario, s = slot();
  if (!sc) return;
  if (s.loading || s.loadingBusy || s.loadingError) { renderLoading(); return; }
  s.loadingBusy = true; renderLoading(); updateSteps();
  try {
    const data = await api("/api/planner/loading", {scenario_id:sc.id, cases:sc.cases, miles:sc.miles});
    if (data.loading.scenario_id === sc.id) s.loading = data.loading;  // ignore anything for another scenario
  } catch (err) { s.loadingError = err; }
  s.loadingBusy = false;
  if (PL.scenario && PL.scenario.id === sc.id) { renderLoading(); updateSteps(); }
}

function rankCard(cls, label, rank, value, note){
  return `<div class="card ${cls}"><div class="label">${label}</div>
    <div class="big">${rank && rank.available ? value(rank.value) : "Unavailable"}</div>
    <div class="note">${rank && rank.available ? `${rank.methods.length > 1 ? "Tie: " : ""}${join(rank.methods)}${note ? ". " + note : ""}`
      : "No method returned this metric."}</div></div>`;
}

function renderLoading(){
  const box = $("step-loading"), sc = PL.scenario, s = slot();
  if (!sc) { box.innerHTML = ""; return; }
  if (s.loadingError) { box.innerHTML = alertBox(s.loadingError, "The loading comparison did not finish", "loading")
    + `<div class="actions"><button class="btn" type="button" data-go="shipment">Back to the shipment</button></div>`; return; }
  if (!s.loading) { box.innerHTML = busyBox(`Running all five methods on each of the three trucks (15 loads of ${plural(sc.order_count, "order")})`); return; }
  const L = s.loading, truck = L.trucks.find(t => t.vehicle === PL.truck) || L.trucks[0];
  const om = orderMap(), ok = truck.methods.filter(r => r.status === "ok");
  const exact = truck.exact_check;
  box.innerHTML = `
    <section class="panel"><h2>One truck, five methods</h2>
      <p class="eq">maximize &sum; value<sub>j</sub> &middot; x<sub>j</sub> &nbsp; subject to &nbsp; &sum; weight<sub>j</sub> &middot; x<sub>j</sub> &le; truck_payload_kg, &nbsp; x<sub>j</sub> &isin; {0, 1}</p>
      <p class="foot">Each item is one whole order. Its weight is packed kilograms (format matters: a magnum case is heavier
      per bottle-equivalent than a standard case). Its value is wholesale revenue plus the ${Math.round((sc.late_rate||0.03)*100)}% late
      penalty avoided when the order is due this ${sc.biweek_days||14}-day run. That is the knapsack that chooses which orders go when
      the truck cannot take them all. Step 3, where every order must ship, packs by kilograms instead so the cheap truck mix still fits.
      1a, 1b and 1c are the graded solvers. 2a and 2b keep their sort and heap; under the graded rule they stop at the first misfit.</p>
    </section>
    ${tabRow("truckTabs", L.trucks.map(t => ({key:t.vehicle, title:esc(t.short), sub:kg(t.payload_kg),
      small:t.best_load.available ? `best ${cents(t.best_load.value * 100)}` : "no result"})), truck.vehicle, "Truck to view")}
    ${exact.ok ? "" : alertBox({message:exact.message}, "The exact methods disagree")}
    ${truck.errors.length ? alertBox({message:truck.methods.filter(r => r.status === "error").map(r => `${r.method}: ${r.error}`).join(" ")},
      "Some methods returned no load for this truck") : ""}
    <div class="cards">
      ${rankCard("", "Best load", truck.best_load, v => `${cents(v * 100)}`,
        exact.ok && exact.complete ? "Exact check passed" : "")}
      ${rankCard("g", "Fewest counted operations", truck.fewest_ops, v => fmt(v), "Each method's own counter; units below")}
      ${rankCard("n", "Least auxiliary memory", truck.least_space, v => bytesx(v), "Estimated bytes, a common unit for all five")}
    </div>
    <section class="panel"><h2>${esc(truck.name)}: ${kg(truck.payload_kg)} payload</h2>
      ${truck.methods.map(r => r.status === "ok"
        ? rigFigure(truck.vehicle, truck.payload_kg, r.order_ids, `${r.method} ${esc(r.name)}`, `${cents(r.loaded_value * 100)}`,
            `${plural(r.orders, "order")} &middot; ${fmt(r.loaded_kg)} / ${kg(truck.payload_kg)} &middot; ${pctx(r.utilization, 2)}`)
        : `<div class="alert"><h3>${r.method} ${esc(r.name)}</h3><p>${esc(r.error)}</p></div>`).join("")}
      ${truckLegend}
      <p class="foot">Blocks are drawn in shipment order, sized by weight. Hover a block for the order.</p>
    </section>
    <section class="panel"><h2>Method results for the ${esc(truck.short.toLowerCase())}</h2>
      <div class="scroll"><table class="n2"><thead><tr><th>Method</th><th>Orders</th><th>Value</th><th>Loaded kg</th><th>Utilization</th>
        <th>Counted ops</th><th>Native space</th><th>Est. bytes</th></tr></thead><tbody>
      ${truck.methods.map(r => r.status !== "ok" ? `<tr><td>${r.method} ${esc(r.name)}</td><td colspan="7" style="text-align:left">
          <span class="badge error">error</span> ${esc(r.error)}</td></tr>` : `<tr class="${truck.best_load.methods.includes(r.method) ? "win" : ""}">
        <td><i class="dotm${r.method.startsWith("2") ? " g" : ""}"></i>${r.method} ${esc(r.name)}</td><td>${fmt(r.orders)}</td>
        <td>${cents(r.loaded_value * 100)}</td><td>${fmt(r.loaded_kg)}</td><td>${pctx(r.utilization, 2)}</td>
        <td>${fmt(r.ops)}<span class="unit">${esc(r.ops_unit)}</span></td>
        <td>${fmt(r.native_space)}<span class="unit">${esc(r.space_unit)}${r.buckets != null ? ` + ${fmt(r.buckets)} buckets` : ""}</span></td>
        <td>${bytesx(r.aux_bytes)}</td></tr>`).join("")}</tbody></table></div>
      <p class="foot">Value is wholesale revenue plus late penalty avoided. Utilization is 100 &times; loaded kg / payload kg.</p>
    </section>
    <section class="panel"><h2>How to read these numbers</h2><ul class="notes">
      <li><b>Operations.</b> ${esc(L.accounting.ops)}</li>
      <li><b>Memory.</b> ${esc(L.accounting.space)}</li>
      <li><b>Ties.</b> Every method that reaches the best value is listed on the cards above.</li></ul></section>
    <div class="actions"><button class="btn" type="button" data-go="shipment">Back to the shipment</button>
      <button class="btn primary" type="button" data-go="travel">Continue to the efficient travel planner</button></div>`;
  bindTabRow("truckTabs", (key, focus) => { PL.truck = key; renderLoading(); if (focus) refocus("truckTabs", key); });
}

// ----------------------------------------------------------------------- step 3: travel
async function ensureTravel(){
  const sc = PL.scenario, s = slot();
  if (!sc) return;
  if (s.travel || s.travelBusy || s.travelError) { renderTravel(); return; }
  s.travelBusy = true; renderTravel(); updateSteps();
  try {
    const data = await api("/api/planner/travel", {scenario_id:sc.id, cases:sc.cases, miles:sc.miles});
    if (data.travel.scenario_id === sc.id) s.travel = data.travel;
  } catch (err) { s.travelError = err; }
  s.travelBusy = false;
  if (PL.scenario && PL.scenario.id === sc.id) { renderTravel(); updateSteps(); }
}

const countChips = counts => ["semi", "large", "small"].map(k => `<span class="chip"><b>${counts[k]}</b> &times; ${esc(vehicle(k).short)}</span>`).join("");
const mixText = counts => ["semi", "large", "small"].filter(k => counts[k]).map(k => `${counts[k]} ${esc(vehicle(k).short.toLowerCase())}`).join(" + ");

function methodDetail(r, T){
  const sc = PL.scenario, a = r.accounting;
  const head = `<h2>${r.method} ${esc(r.name)} <span class="badge ${r.status}">${esc(r.status === "found" ? "best strategy found"
    : r.status === "baseline" ? "baseline" : r.status === "limit" ? "resource limit" : "error")}</span>${r.proven_cheapest
    ? ` <span class="badge ok">lowest possible cost</span>` : ""}</h2>
    <p><b>${esc(r.status_label)}.</b> ${esc(r.status_detail || "")}</p>`;
  if (!r.plan) return `<section class="panel">${head}${a ? `<p class="foot">Work before it stopped: ${plural(a.solver_calls, "solver call")},
    ${fmt(a.end_to_end_ops)} operations.</p>` : ""}</section>`;
  const p = r.plan, m = r.metrics, b = r.baseline, se = r.search;
  const rejected = Object.entries(se.rejected || {});
  return `<section class="panel">${head}
    <div class="cards">
      <div class="card"><div class="label">Dispatches</div><div class="big">${plural(p.dispatches, "truck")}</div>
        <div class="chips">${countChips(p.counts)}</div></div>
      <div class="card g"><div class="label">Modeled cost</div><div class="big">${cents(p.cost_cents)}</div>
        <div class="note">${cents(Math.round(m.cost_per_case_cents))} per case &middot; transport efficiency ${pctx(m.efficiency_pct, 1)}</div></div>
      <div class="card n"><div class="label">Against its small-box baseline</div><div class="big">${m.saving_vs_baseline_cents > 0 ? "saves " + cents(m.saving_vs_baseline_cents) : "no saving"}</div>
        <div class="note">baseline ${fmt(b.dispatches)} small box ${b.dispatches === 1 ? "truck" : "trucks"} for ${cents(b.cost_cents)} (B)${m.reduction_vs_baseline_pct ? `, reduction ${pctx(m.reduction_vs_baseline_pct, 1)}` : ""}</div></div>
    </div>
    <dl class="kv">
      <div><dt>Candidates passing both filters</dt><dd>${fmt(se.candidates)} of ${fmt(se.examined)} examined</dd></div>
      <div><dt>Candidates loaded</dt><dd>${fmt(se.attempts)}${se.accepted_rank ? `, accepted #${se.accepted_rank}` : ""}</dd></div>
      <div><dt>Rejected</dt><dd>${rejected.length ? rejected.map(([k, v]) => `${v} &times; ${esc(k)}`).join("; ") : "none"}</dd></div>
      <div><dt>Cost difference vs best found</dt><dd>${m.difference_cents ? "+" + cents(m.difference_cents) : "best found"}</dd></div>
      ${se.lower_bound_cents != null ? `<div><dt>Cost floor (cheapest mix with enough payload)</dt><dd>${cents(se.lower_bound_cents)}
        <span class="muted">(${mixText(se.lower_bound_mix)})</span> &middot; ${r.proven_cheapest ? "this plan matches it"
        : `this plan is +${cents(p.cost_cents - se.lower_bound_cents)}`}</dd></div>` : ""}
      <div><dt>Solver calls</dt><dd>${fmt(a.solver_calls)}</dd></div>
      <div><dt>Ops for this plan (solver only)</dt><dd>${fmt(a.solver_ops_plan)}</dd></div>
      <div><dt>Ops end to end</dt><dd>${fmt(a.end_to_end_ops)} <span class="muted">(${fmt(a.overhead_ops)} planner)</span></dd></div>
      <div><dt>Peak auxiliary memory</dt><dd>${bytesx(a.peak_bytes)} <span class="muted">(solver ${bytesx(a.peak_solver_bytes)})</span></dd></div>
    </dl>
    <div class="trips" style="margin-top:14px">${p.trips.map((t, i) => rigFigure(t.vehicle, t.payload_kg, t.order_ids,
      `Trip ${i + 1} &middot; ${esc(vehicle(t.vehicle).short)}`, `${fmt(t.cases)} cases &middot; ${cents(t.cost_cents)}`,
      `${plural(t.orders, "order")} &middot; ${fmt(t.kg)} / ${kg(t.payload_kg)} &middot; ${pctx(t.utilization, 1)}`)).join("")}</div>
    ${truckLegend}
    <p class="foot">Delivered ${fmt(p.cases)} of ${fmt(sc.cases)} cases and ${kg(p.kg)} of ${kg(sc.shipment_kg)}, every order exactly once.
    Total ${cents(p.cost_cents)} = ${["semi", "large", "small"].filter(k => p.counts[k]).map(k => `${p.counts[k]} &times; ${cents(sc.costs.find(c => c.vehicle === k).cents)}`).join(" + ")}.</p>
  </section>`;
}

function renderTravel(){
  const box = $("step-travel"), sc = PL.scenario, s = slot();
  if (!sc) { box.innerHTML = ""; return; }
  const intro = `<div class="band road planner"><div><h2>Efficient travel planner</h2>
    <p>Ship all ${plural(sc.order_count, "order")} (${kg(sc.shipment_kg)}) from the winery, mixing trucks and repeating dispatches,
    at the lowest modeled cost each method can find for D = ${fmt(Number(sc.miles))} miles.</p></div></div>`;
  if (s.travelError) { box.innerHTML = intro + alertBox(s.travelError, "The travel planner did not finish", "travel")
    + `<div class="actions"><button class="btn" type="button" data-go="loading">Back to the loading comparison</button></div>`; return; }
  if (!s.travel) { box.innerHTML = intro + busyBox("Each method builds a small-box baseline, then tries truck mixes from the cheapest up"); return; }
  const T = s.travel, C = T.comparisons, valid = T.methods.filter(r => r.plan);
  const r = T.methods.find(x => x.method === PL.method) || T.methods[0];
  const fallback = C.fallback.length ? `Fallback plans: ${join(C.fallback)}.` : "";
  const floor = T.lower_bound_cents != null && C.lowest_cost.available && C.lowest_cost.value === T.lower_bound_cents
    ? `Lowest possible: no cheaper truck mix can carry ${kg(sc.shipment_kg)}.` : "";
  const costNote = [floor, fallback].filter(Boolean).join(" ");
  box.innerHTML = intro + `
    <section class="panel"><h2>How each method plans</h2><ol class="notes">
      <li><b>Baseline.</b> Load small box trucks one after another with the method until every order has shipped. Its cost is B.</li>
      <li><b>Candidates.</b> Every count of small, large and semi dispatches (Js, Jl, Jt) with J<sub>i</sub> &le; floor(B / cost<sub>i</sub>)
        that passes both filters, ordered by ${esc(T.candidate_order)}.
        <p class="eq" style="margin:8px 0 4px">combined_payload = 4536&middot;Js + 7711&middot;Jl + 20411&middot;Jt &ge; ${fmt(sc.shipment_kg)} kg<br>
        candidate_cost = Js&middot;${cents(sc.costs[0].cents)} + Jl&middot;${cents(sc.costs[1].cents)} + Jt&middot;${cents(sc.costs[2].cents)} &le; B</p></li>
      <li><b>Loading.</b> For each candidate, start again from the full shipment; the method loads each truck in turn and its orders
        leave the pool. A candidate that leaves orders behind, sends an empty truck or makes no progress is rejected, and its work still counts.</li>
      <li><b>Result.</b> The first complete allocation is the method's <b>best strategy found</b>. ${esc(T.note)}</li></ol></section>
    <div class="cards">
      ${rankCard("", "Lowest valid modeled cost", C.lowest_cost, v => cents(v), costNote)}
      ${rankCard("g", "Fewest operations, end to end", C.fewest_ops, v => fmt(v), "Solver calls plus planner steps")}
      ${rankCard("n", "Least peak auxiliary memory", C.least_space, v => bytesx(v), "Largest solver call plus planner state")}
    </div>
    ${C.unavailable.length ? alertBox({message:`No complete plan from ${join(C.unavailable)}; it is left out of the comparisons above.`}, "Unavailable") : ""}
    ${T.loader_effect ? `<div class="alert ${T.loader_effect.outcome === "same" ? "info" : "ok"}"><h3>Did the loading method change the cost here?</h3>
      <p>${esc(T.loader_effect.text)}</p>${EV.verdict.sweep_line ? `<p class="muted">${esc(EV.verdict.sweep_line)}
      <a href="#verdict">Open the cost case</a>.</p>` : ""}</div>` : ""}
    <section class="panel"><h2>All five methods</h2>
      <div class="scroll"><table><thead><tr><th>Method</th><th>Status</th><th>Semi / large / small</th><th>Cost</th><th>Per case</th>
        <th>Efficiency</th><th>vs best</th><th>vs baseline</th><th>Tried</th><th>Ops, plan</th><th>Ops, end to end</th><th>Peak memory</th></tr></thead><tbody>
      ${T.methods.map(x => !x.plan ? `<tr><td>${x.method} ${esc(x.name)}</td><td style="text-align:left" colspan="11"><span class="badge error">error</span> ${esc(x.error || x.status_label)}</td></tr>`
        : `<tr class="${C.lowest_cost.methods.includes(x.method) ? "win" : ""}"><td><i class="dotm${x.method.startsWith("2") ? " g" : ""}"></i>${x.method} ${esc(x.name)}</td>
        <td style="text-align:left"><span class="badge ${x.status}">${x.status === "found" ? "found" : x.status}</span>${x.proven_cheapest
          ? `<span class="sub">lowest possible</span>` : ""}</td>
        <td>${x.plan.counts.semi} / ${x.plan.counts.large} / ${x.plan.counts.small}</td><td>${cents(x.plan.cost_cents)}</td>
        <td>${cents(Math.round(x.metrics.cost_per_case_cents))}</td><td>${pctx(x.metrics.efficiency_pct, 1)}</td>
        <td>${x.metrics.difference_cents ? "+" + cents(x.metrics.difference_cents) : "&mdash;"}</td>
        <td>${x.metrics.saving_vs_baseline_cents > 0 ? "&minus;" + cents(x.metrics.saving_vs_baseline_cents) + `<span class="sub">${pctx(x.metrics.reduction_vs_baseline_pct, 1)} less</span>` : "&mdash;"}</td>
        <td>${fmt(x.search.attempts)} / ${fmt(x.search.candidates)}</td><td>${fmt(x.accounting.solver_ops_plan)}</td>
        <td>${fmt(x.accounting.end_to_end_ops)}</td><td>${bytesx(x.accounting.peak_bytes)}</td></tr>`).join("")}</tbody></table></div>
      <p class="foot">Per case = plan cost / N. Transport efficiency = 100 &times; best found cost / plan cost. vs best = plan cost &minus;
      best found cost. vs baseline = reduction 100 &times; (1 &minus; plan cost / B). Ops, plan counts only the solver calls that built the
      accepted trips; end to end adds the baseline, rejected candidates and the planner's own steps.</p>
    </section>
    ${tabRow("methodTabs", T.methods.map(x => ({key:x.method, title:x.method, sub:esc(x.name),
      small:x.plan ? cents(x.plan.cost_cents) : "no plan"})), r.method, "Method plan to view")}
    ${methodDetail(r, T)}
    <section class="panel"><h2>How to read these numbers</h2><ul class="notes">
      <li><b>Solver only and end to end.</b> ${esc(T.accounting.solver_only)} ${esc(T.accounting.end_to_end)}</li>
      <li><b>Peak memory.</b> ${esc(T.accounting.peak)}</li>
      <li><b>Shared work.</b> ${esc(T.accounting.shared)}</li>
      <li><b>Costs.</b> Distances model round trips: every dispatch drives 2D = ${fmt(sc.costs[0].round_trip_miles)} miles and is charged
        its truck's full per-dispatch cost.</li></ul></section>
    <div class="actions"><button class="btn" type="button" data-go="loading">Back to the loading comparison</button>
      <button class="btn" type="button" data-go="shipment">Change the shipment</button></div>`;
  bindTabRow("methodTabs", (key, focus) => { PL.method = key; renderTravel(); if (focus) refocus("methodTabs", key); });
}

addEventListener("hashchange", route);
route();
loadSetup();
</script></body></html>
"""


def build(source=None):
    """Everything the page shows: each case's analysis plus its 1c bucket-count sweep."""
    results, sweeps = analyse_all(source)
    for result in results:
        result["sweep"] = sweeps[result["id"]]
    return results


def render(cases, evidence):
    def embed(value):
        return json.dumps(value).replace("</", "<\\/")
    return PAGE.replace("__DATA__", embed(cases)).replace("__EVIDENCE__", embed(evidence))


def port_argument():
    """The port given with --port, or None when the default should be used."""
    if "--port" not in sys.argv:
        return None
    try:
        return int(sys.argv[sys.argv.index("--port") + 1])
    except (IndexError, ValueError):
        sys.exit("--port needs a number, for example: --port 8765")


class Server(ThreadingHTTPServer):
    # Threads, so a long planner request does not hold up the page, its pictures or other requests.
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
    """POST endpoints of the dispatch planner. Each takes and returns a JSON object."""
    return {
        "/api/planner/shipment": planner.shipment,  # {cases, miles} -> the frozen scenario
        "/api/planner/loading": planner.loading,    # {scenario_id, cases, miles} -> 15 loads
        "/api/planner/travel": planner.travel,      # {scenario_id, cases, miles} -> 5 plans
    }


def make_handler(page, images, planner):
    """The request handler. `page()` returns the current HTML bytes."""
    routes = planner_routes(planner)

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
                self.send_json(200, planner.setup())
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


def serve(source=None):
    page = [b""]
    planner = PlannerService()
    # Bind before the solver runs, so a busy port is reported at once.
    server = bind(make_handler(lambda: page[0], load_images(), planner))
    try:
        print("Running ./p3 and its 1c sweep on p20-p24, then timing the solver (about 25 seconds) ...", flush=True)
        cases = build(source)
        evidence = build_evidence(cases, catalog=planner.catalog)
        page[0] = render(cases, evidence).encode()
        if evidence["trips"] is None:
            print(f"Cost case: the trip sweep has not been run, so the page shows the benchmark trucks only. "
                  f"Run it once with:\n  {evidence['sweep_command']}")
        catalog = planner.catalog.status()
        if not catalog["ready"]:
            print(f"Dispatch planner: setup needed ({catalog['message']}). Build the catalog with:\n"
                  f"  {catalog['command']}\nThe benchmark cases work without it.")
        print(f"Open http://{HOST}:{server.server_address[1]}  (Ctrl+C to stop)", flush=True)
        server.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        server.server_close()


def check_planner():
    """The default planner run end to end, or the setup state when the catalog is missing."""
    planner = PlannerService()
    status = planner.catalog.status()
    if not status["ready"]:
        print(f"planner: setup needed ({status['message']}); build the catalog with: {status['command']}")
        return
    scenario = planner.scenario({"cases": 1400, "miles": 100})
    loading = loading_comparison(scenario)
    travel = travel_planner(scenario)
    problems = [f"{t['vehicle']} {r['method']}: {r['error']}" for t in loading["trucks"]
                for r in t["methods"] if r["status"] != "ok"]
    problems += [f"{t['vehicle']}: {t['exact_check']['message']}" for t in loading["trucks"]
                 if not t["exact_check"]["ok"]]
    problems += [f"travel {r['method']}: {r['error']}" for r in travel["methods"] if not r["plan"]]
    if problems:
        sys.exit("planner check failed: " + "; ".join(problems))
    best = travel["comparisons"]["lowest_cost"]
    print(f"planner: {scenario.id}, {len(scenario.orders)} orders, {scenario.shipment_kg:,} kg; 15 loads ok; "
          f"lowest modeled cost ${best['value'] / 100:,.2f} by {', '.join(best['methods'])}"
          + ("; lowest possible" if travel["comparisons"]["proven_cheapest"] else ""))


def main():
    source = source_argument()
    if "--check" in sys.argv:
        cases = build(source)
        for c in cases:
            print(f"{c['id']}: winner {c['winner']}, optimal {c['optimal_value']}, "
                  f"greedy loses {next(m['lost'] for m in c['methods'] if m['method'] == c['greedy'])}, "
                  f"sweep {len(c['sweep']['rows'])} runs over {c['sweep']['states']} states")
        evidence = build_evidence(cases)
        render(cases, evidence)
        trips = evidence["trips"]
        print(f"cost case: {evidence['verdict']['headline']} "
              + (f"Trip sweep: {trips['scenarios']:,} shipments, exact cheaper in {trips['exact_vs_greedy']['cheaper']}, "
                 f"dearer in {trips['exact_vs_greedy']['dearer']}." if trips
                 else f"Trip sweep not run ({evidence['sweep_command']})."))
        season = evidence["season"]
        print(f"season: {len(season['runs'])} runs, project greedy leaves ${season['total_lost']:,} "
              f"({season['lost_pct']}), current {season['current']}" if season
              else f"season: not run ({evidence['season_command']})")
        check_planner()
        print("CHECK PASSED")
    else:
        serve(source)


if __name__ == "__main__":
    main()
