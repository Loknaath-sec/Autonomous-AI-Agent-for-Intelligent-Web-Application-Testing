"""Compute the paper's metrics from results/<run>/raw.jsonl and draw the figures.

    python metrics.py results/<run-folder>
"""
from __future__ import annotations

import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

CONFIGS = ["scripted", "single", "no_verifier", "full"]
LABELS = {"scripted": "Scripted", "single": "LLM single", "no_verifier": "No verifier", "full": "Proposed"}


def load(folder: Path) -> list[dict]:
    return [json.loads(l) for l in (folder / "raw.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]


def metrics_for(runs: list[dict]) -> dict:
    fault_runs = [r for r in runs if r["site"] == "faulty" and r["fault"]]
    nonfault = [r for r in runs if not (r["site"] == "faulty" and r["fault"])]
    reported = [r for r in runs if r["verdict"] == "DEFECT"]
    tp = [r for r in reported if r["site"] == "faulty" and r["fault"]]
    lf = [x for r in runs for x in r.get("locator_failures", [])]
    out = {
        "task_runs": len(runs),
        "task_success_rate": (sum(r["verdict"] == "PASS" for r in nonfault) / len(nonfault)) if nonfault else None,
        "defects_reported": len(reported), "true_defects_reported": len(tp),
        "defect_precision": (len(tp) / len(reported)) if reported else None,
        "defect_recall": (len(tp) / len(fault_runs)) if fault_runs else None,
        "false_positive_rate": (1 - len(tp) / len(reported)) if reported else None,
        "locator_failures": len(lf),
        "selector_recovery_rate": (sum(bool(x.get("correct")) for x in lf) / len(lf)) if lf else None,
        "llm_calls": sum(r.get("llm_calls", 0) for r in runs),
        "mean_seconds_per_task": st.mean(r["seconds"] for r in runs) if runs else None,
    }
    return out


def summarize(folder: Path) -> dict:
    rows = load(folder)
    by_cfg = defaultdict(list)
    for r in rows:
        by_cfg[r["config"]].append(r)
    summary = {"overall": {}, "per_rep": {}, "std_over_reps": {}, "classification_counts": {}, "per_task": {}}
    for cfg, runs in by_cfg.items():
        summary["overall"][cfg] = metrics_for(runs)
        reps = defaultdict(list)
        for r in runs:
            reps[r["rep"]].append(r)
        per = {rep: metrics_for(v) for rep, v in sorted(reps.items())}
        summary["per_rep"][cfg] = per
        sd = {}
        for k in ("task_success_rate", "defect_precision", "defect_recall", "false_positive_rate", "selector_recovery_rate"):
            vals = [m[k] for m in per.values() if m[k] is not None]
            sd[k] = st.pstdev(vals) if len(vals) > 1 else None
        summary["std_over_reps"][cfg] = sd
        cc = defaultdict(int)
        for r in runs:
            cc[f"{r['site']}:{r['classification']}"] += 1
        summary["classification_counts"][cfg] = dict(cc)
        pt = defaultdict(lambda: defaultdict(int))
        for r in runs:
            pt[f"{r['task']}@{r['site']}"][r["verdict"]] += 1
        summary["per_task"][cfg] = {k: dict(v) for k, v in sorted(pt.items())}
    # healing-threshold sweep from logged replay heal attempts (pipeline configs)
    attempts = [x for r in rows if r["config"] in ("no_verifier", "full") for x in r.get("locator_failures", []) if x.get("score") is not None]
    sweep = []
    for i in range(50, 100, 5):
        tau = i / 100
        acc = [x for x in attempts if x["score"] >= tau]
        good = [x for x in acc if x.get("best_is_correct")]
        sweep.append({"tau": tau, "recovery_rate": (len(good) / len(attempts)) if attempts else None,
                      "heal_precision": (len(good) / len(acc)) if acc else None})
    summary["healing_threshold_sweep"] = {"attempts": len(attempts), "points": sweep}
    return summary


def fmt(v):
    return "--" if v is None else f"{v:.2f}"


def write_outputs(folder: Path, s: dict, meta: dict):
    (folder / "summary.json").write_text(json.dumps({"meta": meta, **s}, indent=2), encoding="utf-8")
    cfgs = [c for c in CONFIGS if c in s["overall"]]
    rows = [("Task success rate", "task_success_rate"), ("Defect precision", "defect_precision"),
            ("Defect recall", "defect_recall"), ("False-positive rate (lower is better)", "false_positive_rate"),
            ("Selector recovery rate", "selector_recovery_rate")]
    tex = ["\\begin{tabular}{@{}l" + "c" * len(cfgs) + "@{}}", "\\toprule",
           "\\textbf{Metric} & " + " & ".join(f"\\textbf{{{LABELS[c]}}}" for c in cfgs) + " \\\\", "\\midrule"]
    for label, key in rows:
        tex.append(label + " & " + " & ".join(fmt(s["overall"][c][key]) for c in cfgs) + " \\\\")
    tex += ["\\bottomrule", "\\end{tabular}"]
    (folder / "table3.tex").write_text("\n".join(tex), encoding="utf-8")
    txt = ["Metric".ljust(40) + "".join(LABELS[c].rjust(13) for c in cfgs)]
    for label, key in rows:
        txt.append(label.ljust(40) + "".join(fmt(s["overall"][c][key]).rjust(13) for c in cfgs))
    txt.append("LLM calls".ljust(40) + "".join(str(s["overall"][c]["llm_calls"]).rjust(13) for c in cfgs))
    (folder / "table3.txt").write_text("\n".join(txt) + "\n", encoding="utf-8")
    print("\n".join(txt))
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        plt.rcParams.update({"font.family": "serif", "font.size": 9})
        # Fig. 2: false-positive rate and selector recovery rate
        fig, ax = plt.subplots(figsize=(4.2, 3.0), dpi=300)
        xs = range(len(cfgs))
        fpr = [s["overall"][c]["false_positive_rate"] or 0 for c in cfgs]
        srr = [s["overall"][c]["selector_recovery_rate"] or 0 for c in cfgs]
        b1 = ax.bar([x - 0.2 for x in xs], fpr, 0.38, color="white", edgecolor="black", label="False-positive rate")
        b2 = ax.bar([x + 0.2 for x in xs], srr, 0.38, color="white", edgecolor="black", hatch="///", label="Selector recovery rate")
        for bars, vals, keys in ((b1, fpr, "false_positive_rate"), (b2, srr, "selector_recovery_rate")):
            for b, v, c in zip(bars, vals, cfgs):
                lab = "n/a" if s["overall"][c][keys] is None else f"{v:.2f}"
                ax.text(b.get_x() + b.get_width() / 2, v + 0.015, lab, ha="center", fontsize=7)
        ax.set_xticks(list(xs), [LABELS[c] for c in cfgs]); ax.set_ylim(0, 1.05); ax.set_ylabel("Rate")
        ax.legend(frameon=False, fontsize=7, loc="upper left"); ax.spines[["top", "right"]].set_visible(False)
        fig.tight_layout(); fig.savefig(folder / "fig2_fpr_recovery.png"); plt.close(fig)
        # Fig. 3: healing threshold sweep
        pts = [p for p in s["healing_threshold_sweep"]["points"] if p["recovery_rate"] is not None]
        if pts:
            fig, ax = plt.subplots(figsize=(4.2, 3.0), dpi=300)
            ax.plot([p["tau"] for p in pts], [p["recovery_rate"] for p in pts], "k-o", ms=3, label="Selector recovery rate")
            ax.plot([p["tau"] for p in pts], [p["heal_precision"] if p["heal_precision"] is not None else float("nan") for p in pts],
                    "k--s", ms=3, label="Healing precision")
            ax.axvline(0.85, color="grey", ls=":", lw=1); ax.text(0.855, 0.05, "τ = 0.85", fontsize=7, color="grey")
            ax.set_xlabel("Healing threshold τ"); ax.set_ylabel("Rate"); ax.set_ylim(0, 1.05)
            ax.legend(frameon=False, fontsize=7); ax.spines[["top", "right"]].set_visible(False)
            fig.tight_layout(); fig.savefig(folder / "fig3_threshold.png"); plt.close(fig)
    except ImportError:
        print("matplotlib not installed: figures skipped (pip install matplotlib)")

    generate_html_report(folder, s, meta)


def generate_html_report(folder: Path, s: dict, meta: dict):
    cfgs = [c for c in CONFIGS if c in s["overall"]]
    rows = [("Task success rate", "task_success_rate"), ("Defect precision", "defect_precision"),
            ("Defect recall", "defect_recall"), ("False-positive rate (lower is better)", "false_positive_rate"),
            ("Selector recovery rate", "selector_recovery_rate")]

    table_headers = "".join(f"<th>{LABELS[c]}</th>" for c in cfgs)
    table_rows = "".join(
        f"<tr><td><b>{label}</b></td>" + "".join(f"<td>{fmt(s['overall'][c][key])}</td>" for c in cfgs) + "</tr>"
        for label, key in rows
    )
    table_rows += f"<tr><td><b>LLM calls</b></td>" + "".join(f"<td>{s['overall'][c]['llm_calls']}</td>" for c in cfgs) + "</tr>"

    # Gather screenshots
    screenshots = []
    raw_file = folder / "raw.jsonl"
    if raw_file.exists():
        for line in raw_file.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            if r.get("screenshot"):
                shot_path = folder / r["screenshot"]
                if shot_path.exists():
                    screenshots.append({
                        "task": r.get("task"),
                        "config": LABELS.get(r.get("config"), r.get("config")),
                        "site": r.get("site"),
                        "verdict": r.get("verdict"),
                        "classification": r.get("classification"),
                        "file": r["screenshot"],
                        "error": r.get("error") or (r.get("bug_report", {}) or {}).get("title") or "Defect detected during execution"
                    })

    # Screenshot cards
    if screenshots:
        screens_html = '<div class="screenshot-grid">'
        for sc in screenshots:
            screens_html += f"""
            <div class="shot-card">
              <a href="{sc['file']}" target="_blank">
                <img src="{sc['file']}" alt="Defect screenshot {sc['task']}" loading="lazy"/>
              </a>
              <div class="shot-info">
                <span class="badge badge-task">{sc['task']} ({sc['site']})</span>
                <span class="badge badge-cfg">{sc['config']}</span>
                <span class="badge badge-verdict">{sc['classification']}</span>
                <p class="shot-error">{sc['error']}</p>
              </div>
            </div>
            """
        screens_html += '</div>'
    else:
        screens_html = '<p class="empty-msg">No defects or failures detected in this run. (All tasks passed)</p>'

    # Figures
    fig2_html = '<div class="fig-box"><img src="fig2_fpr_recovery.png" alt="Fig 2: FPR and Recovery Rate"/><p>Fig. 2: False-positive rate and selector recovery rate</p></div>' if (folder / "fig2_fpr_recovery.png").exists() else ''
    fig3_html = '<div class="fig-box"><img src="fig3_threshold.png" alt="Fig 3: Healing Threshold"/><p>Fig. 3: Selector healing threshold sweep</p></div>' if (folder / "fig3_threshold.png").exists() else ''
    figures_section = f'<div class="figures-row">{fig2_html}{fig3_html}</div>' if (fig2_html or fig3_html) else ''

    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1.0"/>
  <title>Autonomous Web Testing - Experiment Report</title>
  <style>
    body {{ font-family: Inter, system-ui, -apple-system, sans-serif; background: #0b1120; color: #e2e8f0; margin: 0; padding: 24px; }}
    .container {{ max-width: 1200px; margin: 0 auto; }}
    .header {{ background: #1e293b; padding: 24px; border-radius: 12px; margin-bottom: 24px; border: 1px solid #334155; }}
    h1 {{ margin: 0 0 8px 0; font-size: 24px; color: #38bdf8; }}
    .meta-line {{ font-size: 14px; color: #94a3b8; }}
    .section {{ background: #1e293b; padding: 24px; border-radius: 12px; margin-bottom: 24px; border: 1px solid #334155; }}
    h2 {{ margin-top: 0; font-size: 18px; color: #f1f5f9; border-bottom: 1px solid #334155; padding-bottom: 8px; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 12px; }}
    th, td {{ padding: 10px 14px; text-align: left; border-bottom: 1px solid #334155; font-size: 14px; }}
    th {{ background: #0f172a; color: #38bdf8; text-transform: uppercase; font-size: 12px; letter-spacing: 0.5px; }}
    tr:hover {{ background: rgba(255,255,255,0.02); }}
    .figures-row {{ display: flex; gap: 20px; flex-wrap: wrap; margin-top: 16px; }}
    .fig-box {{ flex: 1; min-width: 320px; background: #0f172a; padding: 12px; border-radius: 8px; border: 1px solid #334155; text-align: center; }}
    .fig-box img {{ max-width: 100%; height: auto; border-radius: 4px; }}
    .fig-box p {{ font-size: 13px; color: #94a3b8; margin: 8px 0 0 0; }}
    .screenshot-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(340px, 1fr)); gap: 18px; margin-top: 16px; }}
    .shot-card {{ background: #0f172a; border-radius: 8px; overflow: hidden; border: 1px solid #334155; display: flex; flex-direction: column; }}
    .shot-card img {{ width: 100%; height: 200px; object-fit: cover; object-position: top; border-bottom: 1px solid #334155; transition: transform 0.2s; }}
    .shot-card img:hover {{ opacity: 0.9; }}
    .shot-info {{ padding: 14px; flex: 1; display: flex; flex-direction: column; gap: 6px; }}
    .badge {{ display: inline-block; padding: 3px 8px; border-radius: 4px; font-size: 11px; font-weight: 600; text-transform: uppercase; }}
    .badge-task {{ background: #0369a1; color: #e0f2fe; }}
    .badge-cfg {{ background: #475569; color: #f8fafc; }}
    .badge-verdict {{ background: #dc2626; color: #fee2e2; }}
    .shot-error {{ font-size: 13px; color: #cbd5e1; margin: 6px 0 0 0; }}
    .empty-msg {{ color: #94a3b8; font-style: italic; }}
  </style>
</head>
<body>
<div class="container">
  <div class="header">
    <h1>Autonomous Multi-Agent Web Testing — Benchmark Report</h1>
    <div class="meta-line"><b>Provider:</b> {meta.get('provider', 'N/A')} ({meta.get('model', 'N/A')}) | <b>Repetitions:</b> {meta.get('reps', 'N/A')} | <b>Completed:</b> {meta.get('finished', 'Just now')}</div>
  </div>

  <div class="section">
    <h2>Table 3: Ablation Study Comparison</h2>
    <table>
      <thead>
        <tr><th>Metric</th>{table_headers}</tr>
      </thead>
      <tbody>
        {table_rows}
      </tbody>
    </table>
  </div>

  {f'<div class="section"><h2>Publication Figures</h2>{figures_section}</div>' if figures_section else ''}

  <div class="section">
    <h2>Captured Defect Screenshots & Visual Evidence</h2>
    {screens_html}
  </div>
</div>
</body>
</html>
"""
    (folder / "report.html").write_text(html, encoding="utf-8")
    print(f"Generated HTML report with screenshots: {folder / 'report.html'}")



if __name__ == "__main__":
    f = Path(sys.argv[1])
    meta = json.loads((f / "meta.json").read_text()) if (f / "meta.json").exists() else {}
    write_outputs(f, summarize(f), meta)
