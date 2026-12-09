"""The four compared configurations.

    scripted     hand-written Playwright suite with clean-site CSS selectors (no LLM)
    single       one LLM agent that perceives, acts and judges its own outcome
    no_verifier  Planner + confidence-gated Action Engine + Selector Healer + memory replay,
                 failures routed straight to the Bug Analyzer (actor's own verdict decides)
    full         as no_verifier, plus the independent Verification agent

All runs return a dict that run_experiment.py appends to results/raw.jsonl.
"""
from __future__ import annotations

import json
import time
from difflib import SequenceMatcher
from typing import Any

from browser import Browser, agent_view
from llm import LLMError, Provider

MAX_STEPS = 20
TAU = 0.85
WEIGHTS = {"role": 0.25, "name": 0.30, "text": 0.20, "prox": 0.15, "int": 0.10}


# ---------------------------------------------------------------- helpers
def check_passes(check: dict[str, str], ev: dict[str, Any]) -> bool:
    ok = True
    if "url_contains" in check:
        ok &= check["url_contains"] in ev["url"]
    if "text_contains" in check:
        ok &= check["text_contains"].lower() in ev["text"].lower()
    return bool(ok)


def sim(a: str | None, b: str | None) -> float:
    a, b = (a or "").strip().lower(), (b or "").strip().lower()
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def heal_score(desc: dict[str, Any], c: dict[str, Any]) -> float:
    """Eq. (1): S(L,c) = w1 role + w2 name + w3 text + w4 prox + w5 int."""
    role = 1.0 if (desc.get("role") or "") == (c.get("role") or "") else 0.0
    name = sim(desc.get("name"), c.get("name"))
    text = sim(desc.get("text"), c.get("text"))
    da, ca = [desc.get("tag", "")] + list(desc.get("ancestry") or []), [c.get("tag", "")] + list(c.get("ancestry") or [])
    prox = SequenceMatcher(None, da, ca).ratio() if da and ca else 0.0
    if desc.get("near") and c.get("near"):
        prox = 0.5 * prox + 0.5 * sim(desc["near"], c["near"])
    inter = 1.0 if c.get("enabled", True) else 0.0
    w = WEIGHTS
    return w["role"] * role + w["name"] * name + w["text"] * text + w["prox"] * prox + w["int"] * inter


def heal(desc: dict[str, Any], state: dict[str, Any], tau: float) -> dict[str, Any]:
    best, best_s = None, 0.0
    for c in state["elements"]:
        s = heal_score(desc, c)
        if s > best_s:
            best, best_s = c, s
    return {"healed": best is not None and best_s >= tau, "score": round(best_s, 4),
            "selector": best["sel"] if best else None, "gt": best.get("gt") if best else None,
            "candidate": {k: best.get(k) for k in ("role", "name", "text")} if best else None}


def descriptor_for(state: dict[str, Any], sel: str) -> dict[str, Any] | None:
    for e in state["elements"]:
        if e["sel"] == sel:
            return {k: e.get(k) for k in ("role", "name", "text", "tag", "ancestry", "near", "gt")}
    return None


def mock_action(task: dict[str, Any], k: int, state: dict[str, Any], ev: dict[str, Any]) -> dict[str, Any]:
    steps = task["steps"]
    if k >= len(steps):
        return {"action": "done", "verdict": "PASS" if check_passes(task["check"], ev) else "BUG", "confidence": 0.95,
                "reason": "mock", "finding": "mock"}
    st = steps[k]
    cands = [e for e in state["elements"] if e["role"] == st["role"] and st["name"].lower() in (e.get("name") or "").lower()]
    if st.get("near"):
        cands = [e for e in cands if st["near"].lower() in (e.get("near") or "").lower()] or cands
    sel = cands[0]["sel"] if cands else "#does-not-exist"
    return {"action": st["action"], "selector": sel, "value": st.get("value"), "confidence": 0.95, "reason": "mock",
            "target": {"role": st["role"], "name": st["name"], "text": st["name"] if st["role"] != "textbox" else ""}}


# ---------------------------------------------------------------- prompts
PLANNER_PROMPT = """You are the Planner agent of an autonomous web-application testing framework.
Website start page: {start}
Testing instruction: {instruction}

Decompose the instruction into an ordered test plan. Return JSON:
{{"goal": "<one line>",
  "expected_result": "<one sentence: what must be observable on the page at the end if the application behaves correctly>",
  "tasks": [{{"id": 1, "description": "<step>", "expected_result": "<observable outcome of this step>"}}]}}"""

ACTION_PROMPT = """You are a web-testing agent operating a real browser.
Testing instruction: {instruction}
{plan}
Steps already performed (most recent last):
{history}

Current page (url, visible text and interactive elements; use selectors exactly as listed):
{state}

Choose exactly ONE next action. Return JSON:
{{"action": "click" | "fill" | "press" | "goto" | "done",
  "selector": "<selector copied from the elements list; omit for goto/done>",
  "target": {{"role": "<role>", "name": "<accessible name>", "text": "<visible text>"}},
  "value": "<text to type for fill, key for press, page name for goto>",
  "confidence": <0.0-1.0, how sure you are this is the right next action>,
  "reason": "<short>",
  "verdict": "PASS" | "BUG"   (only with action=done),
  "finding": "<only with done: what you observed>"}}
Use "done" once everything the instruction asks for has been performed and checked.
With done, give verdict PASS if the application behaved as the instruction requires, otherwise BUG."""

JUDGE_PROMPT = """You are an independent Verification agent. You did NOT perform the actions below; judge only the evidence.
Testing instruction: {instruction}
Expected result (from the plan): {expected}

Actions that were executed:
{log}

Evidence captured from the browser after the run:
{evidence}

Is the expected result actually observable in the evidence? Return JSON:
{{"expected_met": true | false, "confidence": <0.0-1.0>, "reason": "<short, cite the evidence>"}}"""


def fmt_history(hist: list[dict[str, Any]]) -> str:
    if not hist:
        return "(none)"
    lines = []
    for h in hist[-8:]:
        lines.append(f"- {h['action']} {h.get('selector') or ''} {('value=' + repr(h['value'])) if h.get('value') else ''} -> {h['result']}")
    return "\n".join(lines)


# ---------------------------------------------------------------- base record
def new_record(config: str, task: dict[str, Any], site: str) -> dict[str, Any]:
    return {"config": config, "task": task["id"], "site": site, "fault": task["fault"] if site == "faulty" else None,
            "verdict": None, "classification": None, "actor_claim": None, "abort": None, "steps": 0,
            "llm_calls": 0, "replayed_steps": 0, "locator_failures": [], "live_heals": [], "low_conf_rejections": 0,
            "expected_result": None, "judge": None, "bug_report": None, "final_url": None, "error": None, "seconds": 0.0}


# ---------------------------------------------------------------- scripted baseline
def run_scripted(task, br: Browser, site: str) -> dict[str, Any]:
    rec, t0 = new_record("scripted", task, site), time.time()
    br.goto(task["start"])
    for st in task["steps"]:
        if not br.resolves(st["css"]):
            rec["locator_failures"].append({"selector": st["css"], "healed": False, "score": None, "correct": False, "step": st})
            rec["abort"] = "SELECTOR_NOT_FOUND"
            break
        r = br.act(st["action"], st["css"], st.get("value"))
        rec["steps"] += 1
        if not r["ok"]:
            rec["abort"] = r["error"]
            break
    ev = br.evidence()
    rec["final_url"] = ev["url"]
    passed = rec["abort"] is None and check_passes(task["check"], ev)
    rec["verdict"] = "PASS" if passed else "DEFECT"          # a scripted suite reports every failure
    rec["classification"] = "PASS" if passed else ("ASSERTION_FAILED" if rec["abort"] is None else rec["abort"])
    rec["seconds"] = round(time.time() - t0, 2)
    return rec


# ---------------------------------------------------------------- LLM actor loop (shared)
def actor_loop(task, br: Browser, llm: Provider, rec, hist, plan_txt: str, gate: bool, healing: bool, tau: float,
               memory_out: list | None, mock_k: list[int]):
    """Runs until the actor says done, the budget is exhausted, or it gives up. Returns the done-action or None."""
    low_conf_streak = 0
    while rec["steps"] < MAX_STEPS:
        state = br.perceive()
        view = json.dumps(agent_view(state), ensure_ascii=False)
        if llm.name == "mock":
            llm.hint = {"kind": "action", "action": mock_action(task, mock_k[0], state, br.evidence())}
        try:
            a = llm.json(ACTION_PROMPT.format(instruction=task["instruction"], plan=plan_txt, history=fmt_history(hist), state=view))
        except LLMError as exc:
            rec["abort"], rec["error"] = "LLM_ERROR", str(exc)[:200]
            return None
        act = str(a.get("action", "")).lower()
        conf = float(a.get("confidence", 0) or 0)
        if gate and conf < tau:                                  # confidence gate -> re-plan, not execute
            rec["low_conf_rejections"] += 1
            low_conf_streak += 1
            hist.append({"action": act, "selector": a.get("selector"), "value": a.get("value"),
                         "result": f"REJECTED: confidence {conf:.2f} below {tau}; reconsider"})
            if low_conf_streak >= 3:
                rec["abort"] = "LOW_CONFIDENCE"
                return None
            continue
        low_conf_streak = 0
        if act == "done":
            return a
        sel, val = a.get("selector"), a.get("value")
        desc = descriptor_for(state, sel) if sel else None
        r = br.act(act, sel, val)
        rec["steps"] += 1
        if not r["ok"] and r["error"] == "SELECTOR_NOT_FOUND" and healing:
            tgt = dict(a.get("target") or {})
            h = heal(tgt, state, tau)
            rec["live_heals"].append({"selector": sel, **h})
            if h["healed"]:
                desc = descriptor_for(state, h["selector"])
                sel = h["selector"]
                r = br.act(act, sel, val)
        hist.append({"action": act, "selector": sel, "value": val, "result": "ok" if r["ok"] else r["error"]})
        if r["ok"]:
            mock_k[0] += 1
            if memory_out is not None and act in ("click", "fill", "press") and desc:
                memory_out.append({"action": act, "selector": sel, "value": val, "desc": desc})
    rec["abort"] = "STEP_BUDGET"
    return None


# ---------------------------------------------------------------- single agent
def run_single(task, br: Browser, llm: Provider, site: str) -> dict[str, Any]:
    rec, t0, c0 = new_record("single", task, site), time.time(), llm.calls
    br.goto(task["start"])
    hist: list = []
    done = actor_loop(task, br, llm, rec, hist, "", gate=False, healing=False, tau=TAU, memory_out=None, mock_k=[0])
    ev = br.evidence()
    rec["final_url"] = ev["url"]
    if done:
        rec["actor_claim"] = str(done.get("verdict", "")).upper()
    rec["verdict"] = "PASS" if rec["actor_claim"] == "PASS" else "DEFECT"   # actor is its own judge
    rec["classification"] = rec["verdict"] if done else rec["abort"]
    rec["llm_calls"] = llm.calls - c0
    rec["seconds"] = round(time.time() - t0, 2)
    return rec


# ---------------------------------------------------------------- pipeline (no_verifier / full)
CAPTCHA_MARKERS = ("captcha", "verify you are human", "are you a robot")
AUTH_MARKERS = ("session expired", "401", "unauthorized", "please log in to continue", "access denied")


def bug_analyzer(task, rec, ev) -> dict[str, Any]:
    return {"title": f"{task['id']}: application behaviour does not match the expected result",
            "expected_result": rec["expected_result"], "actual_url": ev["url"],
            "evidence": {"text": ev["text"][:300], "dialogs": ev["dialogs"]},
            "verification_status": "CONFIRMED_EVIDENCE" if rec["config"] == "full" else "AI_HYPOTHESIS"}


def run_pipeline(task, br: Browser, llm: Provider, site: str, use_verifier: bool, memory: dict, tau: float = TAU) -> dict[str, Any]:
    cfg = "full" if use_verifier else "no_verifier"
    rec, t0, c0 = new_record(cfg, task, site), time.time(), llm.calls
    br.goto(task["start"])
    # 1. Planner
    if llm.name == "mock":
        llm.hint = {"kind": "plan", "expected": task["check"].get("text_contains", "ok")}
    try:
        plan = llm.json(PLANNER_PROMPT.format(start=task["start"], instruction=task["instruction"]))
        rec["expected_result"] = str(plan.get("expected_result") or plan.get("goal") or "")
        plan_txt = "Test plan:\n" + "\n".join(f"{t.get('id')}. {t.get('description')} (expect: {t.get('expected_result')})"
                                              for t in plan.get("tasks", [])[:10])
    except LLMError as exc:
        rec["abort"], rec["error"], plan_txt = "LLM_ERROR", str(exc)[:200], ""
    hist: list = []
    mock_k = [0]
    # 2. Memory replay of the steps recorded on the clean site in this repetition
    recorded = memory.get(task["id"]) if site != "clean" else None
    if rec["abort"] is None and recorded:
        for st in recorded:
            sel = st["selector"]
            if not br.resolves(sel):
                state = br.perceive()
                h = heal(st["desc"], state, tau)
                correct = h["gt"] is not None and h["gt"] == st["desc"].get("gt")
                rec["locator_failures"].append({"selector": sel, **h, "correct": bool(h["healed"] and correct),
                                                "best_is_correct": bool(correct), "expected_gt": st["desc"].get("gt")})
                if not h["healed"]:
                    break                                  # hand over to the live actor from here
                sel = h["selector"]
            r = br.act(st["action"], sel, st.get("value"))
            rec["steps"] += 1
            rec["replayed_steps"] += 1
            hist.append({"action": st["action"], "selector": sel, "value": st.get("value"),
                         "result": ("ok (replayed from memory)" if r["ok"] else r["error"])})
            if not r["ok"]:
                break
            mock_k[0] += 1
    # 3. Live actor (finishes remaining work and states its own verdict)
    mem_out: list | None = [] if site == "clean" else None
    done = None
    if rec["abort"] is None:
        done = actor_loop(task, br, llm, rec, hist, plan_txt, gate=True, healing=True, tau=tau, memory_out=mem_out, mock_k=mock_k)
    if done:
        rec["actor_claim"] = str(done.get("verdict", "")).upper()
    if site == "clean" and done and rec["actor_claim"] == "PASS" and mem_out:
        memory[task["id"]] = mem_out                      # remember the successful path
    ev = br.evidence()
    rec["final_url"] = ev["url"]

    if not use_verifier:
        rec["verdict"] = "PASS" if rec["actor_claim"] == "PASS" else "DEFECT"
        rec["classification"] = rec["verdict"] if done else rec["abort"]
    else:
        # 4. Independent verification: environmental explanations first, application defect last
        blob = (ev["text"] + " " + " ".join(ev["dialogs"])).lower()
        if rec["abort"] in ("STEP_BUDGET", "LOW_CONFIDENCE", "TIMEOUT"):
            rec["classification"] = "TIMEOUT"
        elif rec["abort"] == "LLM_ERROR" or ev["network_failures"]:
            rec["classification"] = "NETWORK_FAILURE"
        elif any(m in blob for m in CAPTCHA_MARKERS):
            rec["classification"] = "CAPTCHA"
        elif any(m in blob for m in AUTH_MARKERS):
            rec["classification"] = "AUTHENTICATION_FAILURE"
        else:
            if llm.name == "mock":
                llm.hint = {"kind": "judge", "met": check_passes(task["check"], ev)}
            try:
                j = llm.json(JUDGE_PROMPT.format(instruction=task["instruction"], expected=rec["expected_result"],
                                                 log=fmt_history(hist), evidence=json.dumps(ev, ensure_ascii=False)[:2500]))
                rec["judge"] = j
                rec["classification"] = "PASS" if bool(j.get("expected_met")) else "WEBSITE_DEFECT"
            except LLMError as exc:
                rec["classification"], rec["error"] = "NETWORK_FAILURE", str(exc)[:200]
        rec["verdict"] = "DEFECT" if rec["classification"] == "WEBSITE_DEFECT" else ("PASS" if rec["classification"] == "PASS" else "NOT_A_DEFECT")
    if rec["verdict"] == "DEFECT":
        rec["bug_report"] = bug_analyzer(task, rec, ev)
    rec["llm_calls"] = llm.calls - c0
    rec["seconds"] = round(time.time() - t0, 2)
    return rec
