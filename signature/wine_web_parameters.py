#!/usr/bin/env python3
"""Clean, fixed-configuration calculation visualizer for CS415 Wine Dispatch."""
from __future__ import annotations

import argparse
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from wine_planner import (
    OUT, benchmark, cache_orders, evaluate, export_manifest, load_config,
    rank_plans,
)

RUNS = {}
LOCK = threading.RLock()


def build_run():
    config = load_config()
    backlog = cache_orders()
    if not backlog:
        raise ValueError(
            "signature/wine.sqlite is missing, unreadable, or has no Monday orders. "
            "Run: python3 signature/wine_pipeline.py demo"
        )
    trip = {
        "round_trip_miles": config["default_round_trip_miles"],
        "fuel_price_usd_per_gallon": config["fuel_price_usd_per_gallon"],
    }
    return {
        "run_id": uuid.uuid4().hex[:12],
        "status": "calculating",
        "error": None,
        "backlog": backlog,
        "config": config,
        "trip": trip,
        "candidates": [],
        "plans": [],
        "best": None,
        "algorithm_summary": [],
        "reference_id": None,
    }


def enrich_candidates(candidates):
    by_scenario = {}
    for item in candidates:
        by_scenario.setdefault(item["scenario"], []).append(item)
    enriched = []
    for item in candidates:
        exact = next(
            (row for row in by_scenario[item["scenario"]] if row["method"] == "1a"),
            item,
        )
        row = dict(item)
        row["value_gap_usd"] = exact["solver_value_usd"] - item["solver_value_usd"]
        row["value_per_basic_op"] = (
            item["solver_value_usd"] / item["basic_ops"]
            if item["basic_ops"] else 0
        )
        enriched.append(row)
    return enriched


def algorithm_summary(candidates):
    eligible = [item for item in candidates if item["eligible"]]
    if not eligible:
        return {
            "best_value": None,
            "lowest_basic_ops": None,
            "best_value_per_operation": None,
            "reported_space": None,
        }
    best_value = max(eligible, key=lambda item: item["estimated_revenue_after_trip_usd"])
    lowest_ops = min(eligible, key=lambda item: item["basic_ops"])
    best_efficiency = max(eligible, key=lambda item: item["value_per_basic_op"])
    stored = [item for item in candidates if item.get("space_taken") is not None]
    lowest_space = min(stored, key=lambda item: item["space_taken"]) if stored else None
    return {
        "best_value": best_value,
        "lowest_basic_ops": lowest_ops,
        "best_value_per_operation": best_efficiency,
        "reported_space": lowest_space,
    }


def worker(state):
    try:
        specs, candidates = benchmark(
            state["backlog"], state["config"]["profiles"], state["trip"],
            state["config"]["routing"], monday=False
        )
        candidates = enrich_candidates(candidates)
        plans = rank_plans(
            candidates, state["backlog"], state["config"]["profiles"],
            state["trip"], state["config"]["routing"], monday=False
        )
        with LOCK:
            state["scenarios"] = specs
            state["candidates"] = candidates
            state["plans"] = plans
            state["best"] = plans[0] if plans else None
            state["algorithm_summary"] = algorithm_summary(candidates)
            state["reference_id"] = (
                plans[0]["provenance"][0] if plans else None
            )
            state["status"] = "ready"
    except Exception as exc:
        with LOCK:
            state["status"] = "error"
            state["error"] = str(exc)


def start_run():
    state = build_run()
    with LOCK:
        RUNS[state["run_id"]] = state
    threading.Thread(target=worker, args=(state,), daemon=True).start()
    return state


def state_json(state, message=None):
    with LOCK:
        reference = next(
            (item for item in state["candidates"]
             if item["candidate_id"] == state.get("reference_id")),
            None,
        )
        return {
            "run_id": state["run_id"],
            "status": state["status"],
            "error": state["error"],
            "message": message,
            "source": state["backlog"]["source"],
            "backlog_id": state["backlog"]["backlog_id"],
            "value_basis": state["backlog"]["value_basis"],
            "orders": state["backlog"]["orders"],
            "trip": state["trip"],
            "profiles": state["config"]["profiles"],
            "routing": state["config"]["routing"],
            "scenarios": state.get("scenarios", []),
            "candidates": state["candidates"],
            "plans": state["plans"],
            "best": state["best"],
            "reference": reference,
            "algorithm_summary": state["algorithm_summary"],
        }


def get_run(run_id):
    with LOCK:
        return RUNS.get(run_id)


def export_best(state):
    plan = state["best"]
    if not plan:
        raise ValueError("There is no eligible generated plan to export.")
    candidate_id = plan["provenance"][0]
    candidate = next(
        item for item in state["candidates"]
        if item["candidate_id"] == candidate_id
    )
    evaluated = evaluate(
        state["backlog"], candidate["loaded_order_ids"], candidate["truck_id"],
        state["config"]["profiles"], state["trip"], state["config"]["routing"], True
    )
    assumptions = {
        "profiles": state["config"]["profiles"],
        "trip": state["trip"],
        "routing": state["config"]["routing"],
        "scenarios": state["scenarios"],
    }
    export_manifest(state["backlog"], evaluated, assumptions, candidate_id)
    return str(OUT / "wine_manifest.json")


class Handler(BaseHTTPRequestHandler):
    def send_json(self, payload, status=200):
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            data = HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if path.startswith("/api/runs/"):
            state = get_run(path.split("/")[-1])
            if not state:
                self.send_json({"error": "Unknown run ID."}, 404)
            else:
                self.send_json(state_json(state))
            return
        self.send_json({"error": "Not found."}, 404)

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
            path = urlparse(self.path).path
            if path == "/api/runs":
                state = start_run()
                self.send_json(state_json(state), 201)
                return
            if path.endswith("/inspect"):
                state = get_run(path.split("/")[-2])
                if not state:
                    self.send_json({"error": "Unknown run ID."}, 404)
                    return
                candidate_id = body.get("candidate_id")
                if not any(item["candidate_id"] == candidate_id for item in state["candidates"]):
                    self.send_json({"error": "Unknown algorithm result."}, 400)
                    return
                state["reference_id"] = candidate_id
                self.send_json(state_json(state))
                return
            if path.endswith("/export"):
                state = get_run(path.split("/")[-2])
                if not state:
                    self.send_json({"error": "Unknown run ID."}, 404)
                    return
                output = export_best(state)
                self.send_json(state_json(state, output))
                return
            self.send_json({"error": "Not found."}, 404)
        except (ValueError, KeyError, TypeError) as exc:
            self.send_json({"error": str(exc)}, 400)

    def log_message(self, *_args):
        return


HTML = r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CS415 Wine Calculation Visualizer</title>
<style>
:root{--cream:#f2efe7;--paper:#fcfbf7;--green:#264d3d;--wine:#843b54;--ink:#25312b;--muted:#66736b;--line:#d8d4ca;--danger:#a23a35}
*{box-sizing:border-box}body{margin:0;background:var(--cream);color:var(--ink);font:15px system-ui,-apple-system,Segoe UI,sans-serif}header{background:var(--green);color:#fff;padding:24px 5vw}h1{font:32px Georgia,serif;margin:0 0 5px}h2{color:var(--green);font-size:18px;margin:0 0 12px}main{max-width:1400px;margin:auto;padding:20px 5vw}.toolbar,.panel{background:var(--paper);border:1px solid var(--line);border-radius:12px;padding:16px;box-shadow:0 2px 8px #23301812}.toolbar{display:flex;align-items:center;gap:14px;flex-wrap:wrap;margin-bottom:16px}.status{margin-left:auto;color:var(--muted)}button{font:inherit;border:1px solid var(--green);border-radius:7px;padding:9px 13px;background:var(--green);color:#fff;font-weight:700;cursor:pointer}button.wine{background:var(--wine);border-color:var(--wine)}button:disabled{opacity:.45;cursor:not-allowed}.notice{padding:10px;border-radius:8px;background:#f7f1d8;margin:10px 0}.error{background:#f8dfdc;color:#762d29}.hidden{display:none}.hero{display:grid;grid-template-columns:1.3fr 1fr 1fr;gap:14px;margin-bottom:16px}.hero .panel{min-height:145px}.big{font-size:27px;color:var(--green);font-weight:800}.muted{color:var(--muted);font-size:13px}.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-bottom:16px}.card{border:1px solid var(--line);border-radius:8px;padding:12px;margin:8px 0}.route-line{display:flex;justify-content:space-between;border-bottom:1px solid var(--line);padding:8px 0;font-variant-numeric:tabular-nums}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}th,td{text-align:left;border-bottom:1px solid var(--line);padding:8px 6px;vertical-align:top}th{font-size:12px;color:var(--muted);text-transform:uppercase}tr.clickable{cursor:pointer}tr.clickable:hover{background:#f8eef0}.ok{color:var(--green);font-weight:700}.bad{color:var(--danger);font-weight:700}.scroll{overflow-x:auto}.details{max-height:300px;overflow:auto}@media(max-width:850px){.hero,.grid{grid-template-columns:1fr}h1{font-size:27px}.status{margin-left:0}.toolbar{align-items:stretch;display:grid}}
</style>
</head>
<body>
<header><h1>CS415 Wine Calculation Visualizer</h1><div>SQL-backed comparison of value, work, space, and trip economics</div></header>
<main>
<section class="toolbar"><button id="run">Run calculations</button><button id="export" class="wine" disabled>Export best manifest</button><span id="status">Waiting to run…</span></section>
<div id="message" class="notice hidden"></div>
<section id="content" class="hidden">
<div class="hero"><section class="panel"><h2>Best generated plan</h2><div id="best"></div></section><section class="panel"><h2>Value leader</h2><div id="valueLeader"></div></section><section class="panel"><h2>Efficiency leader</h2><div id="efficiencyLeader"></div></section></div>
<div class="grid"><section class="panel"><h2>Run assumptions</h2><div id="assumptions"></div><h2>Best route calculations</h2><div id="route"></div></section><section class="panel"><h2>Selected algorithm</h2><div id="selected"></div><h2>Space and work evidence</h2><div id="spaceLeader"></div><div id="workLeader"></div><div class="muted">Basic operations and stored entries are measured outputs for the current solver input, not theoretical Big-O notation.</div></section></div>
<section class="panel"><h2>Ranked eligible plans</h2><div class="scroll" id="plans"></div></section>
<section class="panel"><div class="section-head"><h2>Algorithm ranking</h2><label class="sort">Sort by <select id="sort"><option value="score">Best score</option><option value="ops">Least operations</option><option value="space">Least reported space</option></select></label></div><p class="muted">Select a row to inspect how that method approached the current input.</p><div class="scroll" id="methods"></div></section>
<section class="panel"><h2>Best plan orders</h2><div class="grid"><div><h3>Loaded</h3><div class="details" id="loaded"></div></div><div><h3>Deferred</h3><div class="details" id="deferred"></div></div></div></section>
</section>
</main>
<script>
let state=null;
const $=id=>document.getElementById(id);
function money(x){return "USD "+Number(x||0).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2})}
function msg(text,error){const box=$("message");box.textContent=text||"";box.className=text?"notice"+(error?" error":""):"notice hidden"}
async function request(url,options){const response=await fetch(url,options);const data=await response.json();if(!response.ok)throw Error(data.error||"Request failed");return data}
async function run(){try{$("status").textContent="Calculating solver results…";state=await request("/api/runs",{method:"POST"});render();poll()}catch(error){$("status").textContent="Calculation failed";msg(error.message,true)}}
async function poll(){if(!state||state.status!=="calculating")return;setTimeout(async()=>{try{state=await request("/api/runs/"+state.run_id);render();poll()}catch(error){msg(error.message,true)}},700)}
function render(){if(!state)return;$("content").classList.remove("hidden");$("status").textContent=state.status==="calculating"?"Calculating solver results…":state.status==="error"?"Calculation error: "+state.error:"Calculations complete";$("export").disabled=!state.best;renderBest();renderAssumptions();renderRoute();renderRankings();renderMethods();renderOrders()}
function renderBest(){const p=state.best;if(!p){$("best").innerHTML="<div class='notice'>No eligible generated plan fits the configured truck limits.</div>";return}$("best").innerHTML="<div class='big'>"+p.truck+" · "+money(p.score_usd)+"</div><div>"+p.loaded_order_ids.length+" orders · "+p.loaded_cases+" cases · "+p.loaded_kg+" kg</div><div class='muted'>Rank "+p.rank+" · "+p.provenance.join(", ")+"</div>"}function leader(target,item,label){$(target).innerHTML=item?"<div class='big'>"+item.method+"</div><div>"+item.truck+" · "+money(item.estimated_revenue_after_trip_usd)+" after trip</div><div class='muted'>"+label+"</div>":"<div class='notice'>No eligible result.</div>"}
function renderAssumptions(){const p=state.profiles;$("assumptions").innerHTML="<div class='card'><b>Source</b><br>"+state.source+"<br>"+state.orders.length+" SQL orders · "+state.value_basis+"</div><div class='card'><b>Trip</b><br>"+state.trip.round_trip_miles+" configured miles · USD "+state.trip.fuel_price_usd_per_gallon.toFixed(2)+"/gallon</div><div class='card'><b>Profiles</b><br>Box: "+p.box.case_limit+" cases / "+p.box.payload_limit_kg+" kg<br>Semi: "+p.semi.case_limit+" cases / "+p.semi.payload_limit_kg+" kg</div>";const s=state.algorithm_summary;leader("valueLeader",s.best_value,"highest eligible after-trip revenue");leader("efficiencyLeader",s.best_value_per_operation,"highest solver value per basic operation") ;leader("spaceLeader",s.reported_space,"lowest reported Space Taken / stored entries");leader("workLeader",s.lowest_basic_ops,"lowest reported basic-operation count")}
function renderRoute(){const p=state.best;if(!p){$("route").innerHTML="<div class='notice'>No route to display.</div>";return}const legs=p.route.legs.map(l=>"<div class='route-line'><span>"+l.from+" → "+l.to+"</span><b>"+l.miles+" miles</b></div>").join("");$("route").innerHTML="<div class='big'>"+p.round_trip_miles+" miles</div>"+legs+"<div class='card'>Gallons: "+p.estimated_gallons.toFixed(2)+"<br>Fuel: "+money(p.fuel_cost_usd)+"<br>Driver: "+money(p.driver_cost_usd)+"<br>Total trip: "+money(p.trip_cost_usd)+"<br>After-trip revenue: "+money(p.estimated_revenue_after_trip_usd)+"</div>"}
function renderRankings(){if(!state.plans.length){$("plans").innerHTML="<div class='notice'>No eligible plan.</div>";return}$("plans").innerHTML="<table><thead><tr><th>Rank</th><th>Truck</th><th>Orders</th><th>Cases</th><th>kg</th><th>Miles</th><th>After trip</th><th>Methods</th></tr></thead><tbody>"+state.plans.map(p=>"<tr><td>"+p.rank+"</td><td>"+p.truck+"</td><td>"+p.loaded_order_ids.length+"</td><td>"+p.loaded_cases+"</td><td>"+p.loaded_kg+"</td><td>"+p.round_trip_miles+"</td><td>"+money(p.score_usd)+"</td><td>"+p.provenance.join(", ")+"</td></tr>").join("")+"</tbody></table>"}
function renderMethods(){if(!state.candidates.length){$("methods").innerHTML="<div class='notice'>No solver records.</div>";return}$("methods").innerHTML="<table><thead><tr><th>ID</th><th>Scenario</th><th>Method</th><th>Solver value</th><th>Gap vs 1a</th><th>Basic ops</th><th>Space entries</th><th>Loaded</th><th>Cases / kg</th><th>Status</th></tr></thead><tbody>"+state.candidates.map(x=>"<tr><td>"+x.candidate_id+"</td><td>"+x.truck+" / "+x.active_unit+"</td><td>"+x.method+"</td><td>"+money(x.solver_value_usd)+"</td><td>"+money(x.value_gap_usd)+"</td><td>"+x.basic_ops+"</td><td>"+(x.space_taken==null?"—":x.space_taken)+"</td><td>"+x.loaded_order_ids.length+"</td><td>"+x.loaded_cases+" / "+x.loaded_kg+"</td><td class='"+(x.eligible?"ok":"bad")+"'>"+(x.eligible?"Eligible":"Ineligible")+"</td></tr>").join("")+"</tbody></table>"}
function renderOrders(){const p=state.best;if(!p){$("loaded").textContent="—";$("deferred").textContent="—";return}const byId={};state.orders.forEach(x=>byId[x.order_id]=x);const rows=ids=>ids.map(id=>{const x=byId[id];return "<div class='route-line'><span><b>"+id+"</b><br><span class='muted'>"+x.cases+" cases · "+x.packed_kg+" kg · stop "+(x.stop_id||"")+"</span></span><b>"+money(x.value_usd)+"</b></div>"}).join("");$("loaded").innerHTML=rows(p.loaded_order_ids);$("deferred").innerHTML=rows(p.deferred_order_ids)}
$("run").addEventListener("click",run);$("export").addEventListener("click",async()=>{try{const r=await request("/api/runs/"+state.run_id+"/export",{method:"POST"});msg("Saved manifest: "+r.message)}catch(error){msg(error.message,true)}});run();
function renderMethods(){if(!state.candidates.length){$("methods").innerHTML="<div class='notice'>No solver records.</div>";return}let rows=state.candidates.slice();const mode=$("sort").value;if(mode==="ops")rows.sort((a,b)=>a.basic_ops-b.basic_ops||b.estimated_revenue_after_trip_usd-a.estimated_revenue_after_trip_usd);else if(mode==="space")rows.sort((a,b)=>(a.space_taken==null?1:0)-(b.space_taken==null?1:0)||(a.space_taken==null?Infinity:a.space_taken)-(b.space_taken==null?Infinity:b.space_taken));else rows.sort((a,b)=>b.estimated_revenue_after_trip_usd-a.estimated_revenue_after_trip_usd);$("methods").innerHTML="<table><thead><tr><th>#</th><th>Method</th><th>Scenario</th><th>Solver value</th><th>After trip</th><th>Gap vs 1a</th><th>Basic ops</th><th>Space</th><th>Loaded</th><th>Cases / kg</th><th>Status</th></tr></thead><tbody>"+rows.map((x,i)=>"<tr class='clickable "+(state.reference&&state.reference.candidate_id===x.candidate_id?"selected":"")+"' data-algorithm='"+x.candidate_id+"'><td>"+(i+1)+"</td><td>"+x.method+"</td><td>"+x.truck+" / "+x.active_unit+"</td><td>"+money(x.solver_value_usd)+"</td><td>"+money(x.estimated_revenue_after_trip_usd)+"</td><td>"+money(x.value_gap_usd)+"</td><td>"+x.basic_ops+"</td><td>"+(x.space_taken==null?"not reported":x.space_taken)+"</td><td>"+x.loaded_order_ids.length+"</td><td>"+x.loaded_cases+" / "+x.loaded_kg+"</td><td class='"+(x.eligible?"ok":"bad")+"'>"+(x.eligible?"Eligible":"Ineligible")+"</td></tr>").join("")+"</tbody></table>";document.querySelectorAll("[data-algorithm]").forEach(row=>row.addEventListener("click",()=>inspect(row.dataset.algorithm)))}
function renderRankings(){if(!state.plans.length){$("plans").innerHTML="<div class='notice'>No eligible plan.</div>";return}$("plans").innerHTML="<table><thead><tr><th>Rank</th><th>Truck</th><th>Orders</th><th>Cases</th><th>kg</th><th>Route</th><th>Score</th><th>Methods</th></tr></thead><tbody>"+state.plans.map(p=>"<tr><td>"+p.rank+"</td><td>"+p.truck+"</td><td>"+p.loaded_order_ids.length+"</td><td>"+p.loaded_cases+"</td><td>"+p.loaded_kg+"</td><td>"+routeText(p)+" ("+p.round_trip_miles+" mi)</td><td>"+money(p.score_usd)+"</td><td>"+p.provenance.join(", ")+"</td></tr>").join("")+"</tbody></table>"}
function renderSelected(){const x=state.reference||state.candidates[0];if(!x){$("selected").innerHTML="<div class='notice'>No algorithm result yet.</div>";return}$("selected").innerHTML="<div class='card'><b>"+x.method+" · "+x.truck+" · "+x.active_unit+"</b><br>Solver value "+money(x.solver_value_usd)+" · after trip "+money(x.estimated_revenue_after_trip_usd)+"<br>Loaded "+x.loaded_order_ids.length+" orders · "+x.loaded_cases+" cases · "+x.loaded_kg+" kg<br>Basic operations "+x.basic_ops+" · space "+(x.space_taken==null?"not reported":x.space_taken+" entries")+"</div><div class='muted'>"+x.method_guarantee+". The solver selected a whole-order subset under the active capacity, then the shared evaluator calculated route miles and trip economics.</div>"}
function renderAssumptions(){const p=state.profiles;$("assumptions").innerHTML="<div class='card'><b>SQL backlog</b><br>"+state.source+" · "+state.orders.length+" orders · "+state.value_basis+"</div><div class='card'><b>Trip assumptions</b><br>"+state.trip.round_trip_miles+" configured miles · USD "+state.trip.fuel_price_usd_per_gallon.toFixed(2)+"/gallon</div><div class='card'><b>Truck limits</b><br>Box: "+p.box.case_limit+" cases / "+p.box.payload_limit_kg+" kg<br>Semi: "+p.semi.case_limit+" cases / "+p.semi.payload_limit_kg+" kg</div>";const s=state.algorithm_summary;leader("valueLeader",s.best_value,"highest eligible after-trip revenue");leader("efficiencyLeader",s.best_value_per_operation,"highest solver value per basic operation");$("spaceLeader").innerHTML=s.reported_space?"<div class='value'>"+s.reported_space.method+"</div><div>"+s.reported_space.space_taken+" stored entries</div><div class='muted'>lowest reported space</div>":"<div class='notice'>Space not reported.</div>";$("workLeader").innerHTML=s.lowest_basic_ops?"<div class='value'>"+s.lowest_basic_ops.method+"</div><div>"+s.lowest_basic_ops.basic_ops+" basic operations</div><div class='muted'>lowest reported work</div>":"<div class='notice'>No work result.</div>"}
function render(){if(!state)return;$("content").classList.remove("hidden");$("status").textContent=state.status==="calculating"?"Calculating solver results…":state.status==="error"?"Calculation error: "+state.error:"Calculations complete";$("export").disabled=!state.best;renderBest();renderAssumptions();renderRoute();renderRankings();renderMethods();renderOrders();renderSelected()}
async function inspect(id){try{state=await request("/api/runs/"+state.run_id+"/inspect",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({candidate_id:id})});render()}catch(error){msg(error.message,true)}}
$("sort").addEventListener("change",renderMethods);
</script></body></html>'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--check", action="store_true",
                        help="run the fixed SQL benchmark and print its result")
    args = parser.parse_args()
    if args.check:
        state = build_run()
        worker(state)
        if state["status"] == "error":
            print("CHECK FAILED:", state["error"])
            return 1
        print("CHECK PASSED")
        print("Source:", state["backlog"]["source"])
        print("Candidates:", len(state["candidates"]))
        print("Eligible plans:", len(state["plans"]))
        print("Best:", state["best"]["plan_id"] if state["best"] else "none")
        return 0
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"CS415 Wine Calculation Visualizer: http://127.0.0.1:{args.port}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping local web server.")
    finally:
        server.server_close()


if __name__ == "__main__":
    raise SystemExit(main())

