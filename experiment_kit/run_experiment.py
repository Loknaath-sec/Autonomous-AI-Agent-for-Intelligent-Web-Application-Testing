"""Run the full experiment: 4 configurations x 3 site variants x 10 tasks x N repetitions.

    python run_experiment.py                      # everything, 5 repetitions
    python run_experiment.py --reps 1 --tasks T1  # quick check (a few LLM calls)
    python run_experiment.py --configs scripted   # baseline only, no LLM needed
    python run_experiment.py --resume results/<folder>   # continue an interrupted run

Results go to results/<date-time>_<provider>/ :
    raw.jsonl     one line per task run (every action, heal, verdict)
    summary.json  all metrics, per repetition and overall
    table3.txt / table3.tex, fig2_fpr_recovery.png, fig3_threshold.png
Send the whole folder back.
"""
from __future__ import annotations

import argparse
import functools
import json
import platform
import sys
import threading
import time
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

import agents
from browser import Browser
from llm import make_provider
from metrics import summarize, write_outputs

ROOT = Path(__file__).resolve().parent
SITES = ["clean", "faulty", "mutated"]
PORTS = {"clean": 8101, "faulty": 8102, "mutated": 8103}
ALL_CONFIGS = ["scripted", "single", "no_verifier", "full"]
KIT_VERSION = "1.0"


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def serve(site: str):
    handler = functools.partial(Quiet, directory=str(ROOT / "sites" / site))
    srv = ThreadingHTTPServer(("127.0.0.1", PORTS[site]), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--configs", default="all")
    ap.add_argument("--tasks", default="all")
    ap.add_argument("--provider", default=None, help="openai | ollama | bedrock | compatible | mock (default: from .env)")
    ap.add_argument("--resume", default=None)
    ap.add_argument("--headed", action="store_true", help="show the browser window")
    args = ap.parse_args()

    tasks = json.loads((ROOT / "tasks.json").read_text(encoding="utf-8"))["tasks"]
    if args.tasks != "all":
        want = set(args.tasks.split(","))
        tasks = [t for t in tasks if t["id"] in want]
    configs = ALL_CONFIGS if args.configs == "all" else args.configs.split(",")
    need_llm = any(c != "scripted" for c in configs)
    llm = make_provider(args.provider) if need_llm else None

    if args.resume:
        out = Path(args.resume)
    else:
        base = "results_SMOKE_TEST_NOT_REAL" if (llm and llm.name == "mock") else "results"
        tag = llm.name if llm else "scripted-only"
        out = ROOT / base / f"{datetime.now():%Y%m%d_%H%M%S}_{tag}"
    out.mkdir(parents=True, exist_ok=True)
    raw_path = out / "raw.jsonl"
    done = set()
    if raw_path.exists():
        for line in raw_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                done.add((r["config"], r["rep"], r["site"], r["task"]))
    meta = {"kit_version": KIT_VERSION, "started": datetime.now().isoformat(timespec="seconds"),
            "provider": llm.name if llm else None, "model": llm.model if llm else None,
            "reps": args.reps, "configs": configs, "tasks": [t["id"] for t in tasks],
            "tau": agents.TAU, "max_steps": agents.MAX_STEPS, "heal_weights": agents.WEIGHTS,
            "python": sys.version.split()[0], "platform": platform.platform(),
            "NOTE": "SMOKE TEST WITH MOCK PROVIDER - NOT RESULTS" if (llm and llm.name == "mock") else "real run"}
    (out / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    servers = [serve(s) for s in SITES]
    total = len(configs) * args.reps * len(SITES) * len(tasks)
    n = len(done)
    t_start = time.time()
    print(f"Writing to {out}\n{total} task runs planned ({n} already done)")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=not args.headed)
            for rep in range(1, args.reps + 1):
                for cfg in configs:
                    mem_file = out / f"memory_{cfg}_rep{rep}.json"
                    memory = json.loads(mem_file.read_text()) if mem_file.exists() else {}
                    for site in SITES:                       # clean first: it records memory for replay
                        for task in tasks:
                            key = (cfg, rep, site, task["id"])
                            if key in done:
                                continue
                            br = Browser(browser, f"http://127.0.0.1:{PORTS[site]}/")
                            try:
                                if cfg == "scripted":
                                    rec = agents.run_scripted(task, br, site)
                                elif cfg == "single":
                                    rec = agents.run_single(task, br, llm, site)
                                else:
                                    rec = agents.run_pipeline(task, br, llm, site, use_verifier=(cfg == "full"), memory=memory)
                            except Exception as exc:  # keep going; the failure is recorded
                                rec = agents.new_record(cfg, task, site)
                                rec.update(verdict="ERROR", classification="HARNESS_ERROR", error=repr(exc)[:300])
                            finally:
                                if rec.get("verdict") in ("DEFECT", "ERROR"):
                                    shots_dir = out / "screenshots"
                                    shots_dir.mkdir(exist_ok=True)
                                    shot_file = f"rep{rep}_{cfg}_{site}_{task['id']}_{str(rec.get('verdict','')).lower()}.png"
                                    if br.screenshot(str(shots_dir / shot_file)):
                                        rec["screenshot"] = f"screenshots/{shot_file}"
                                br.close()

                            rec["rep"] = rep
                            with raw_path.open("a", encoding="utf-8") as f:
                                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                            mem_file.write_text(json.dumps(memory), encoding="utf-8")
                            n += 1
                            el = time.time() - t_start
                            print(f"[{n}/{total}] rep{rep} {cfg:<11} {site:<7} {task['id']:<4} -> {rec['verdict']:<12} "
                                  f"({rec['classification']}) {rec['seconds']}s  elapsed {el/60:.1f} min", flush=True)
            browser.close()
    finally:
        for s in servers:
            s.shutdown()
    meta["finished"] = datetime.now().isoformat(timespec="seconds")
    if llm:
        meta["total_llm_calls"], meta["total_tokens"] = llm.calls, llm.tokens
    (out / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    write_outputs(out, summarize(out), meta)
    print(f"\nDone. Send this whole folder back:\n  {out}")


if __name__ == "__main__":
    main()
