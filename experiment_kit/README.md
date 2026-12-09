# Experiment kit – Autonomous Multi-Agent LLM Web Testing (ICMMCS paper)

This kit produces the **real** numbers for Table 3 and Figs. 2–3 of the paper.
It runs 4 setups × 3 versions of the demo store × 10 test tasks × 5 repetitions = **600 task runs**,
and writes every action, healing event and verdict to a results folder.

## What you need
- A Windows laptop with **Python 3.10 or newer** (python.org; tick "Add Python to PATH" when installing).
- **Internet** (to download packages once, and to reach the AI model).
- **One AI model**. OpenAI is recommended:
  1. Go to platform.openai.com → sign in → *Billing* → add $5 credit.
  2. *API keys* → *Create new secret key* → copy it (starts with `sk-`).
  The full run uses `gpt-4o-mini` and should cost about $1–3.
  (Ollama is free but on a normal laptop the full run can take more than a day.)

## Steps
1. Unzip this folder anywhere, for example on the Desktop.
2. Double-click **`1_setup.bat`**. Wait 3–5 minutes. At the end it runs the scripted baseline
   (no AI) and prints a small table – that means the browser and demo sites work.
3. Open **`.env`** with Notepad, replace `sk-paste-your-key-here` with your key, save.
4. Double-click **`2_quick_test.bat`** (2–5 minutes, a few cents). You should see lines ending in
   `PASS` or `DEFECT`. If you see `LLM_ERROR`, the key or credit is wrong.
5. Double-click **`3_full_run.bat`**. Keep the laptop plugged in and awake (about 1–3 hours).
   If it stops (sleep, internet cut), double-click **`4_resume.bat`** – it continues where it stopped.
6. When it says **FINISHED**, open the `results` folder, right-click the newest folder
   (its name ends in `_openai`) → *Send to* → *Compressed (zipped) folder*, and send that zip back.

Short on time? In `3_full_run.bat` change `--reps 5` to `--reps 3` (the paper will then say 3 repetitions).

## What the kit does (for the authors to review)
- `sites/` – three versions of the DemoStore (built by `make_sites.py`):
  - `clean` – no known defects;
  - `faulty` – five seeded faults: F1 contact form accepts empty input, F2 cart total ignores quantity,
    F3 home-page Products link goes to the wrong page, F4 login accepts invalid credentials,
    F5 empty-login validation message never appears;
  - `mutated` – same behaviour as `clean`, but with five locator-mutation families:
    M1 class renaming, M2 wrapper insertion, M3 sibling reordering, M4 identifier renaming,
    M5 attribute reshuffling.
- `tasks.json` – the ten natural-language tasks (the AI only sees `instruction` and `start`).
- `agents.py` – the four compared setups:
  - **scripted**: hand-written Playwright suite with clean-site CSS selectors; any failure is reported as a defect;
  - **single**: one LLM agent that acts and judges its own result;
  - **no_verifier**: Planner + confidence-gated Action Engine (τ = 0.85) + Selector Healer (Eq. 1) + memory replay;
    the actor's own verdict decides;
  - **full**: the same plus the independent Verification agent (environment checks first, then an
    evidence-only judgement of the planned expected result).
- `metrics.py` – task success rate, defect precision/recall, false-positive rate, selector recovery rate,
  and the healing-threshold sweep; writes `summary.json`, `table3.txt`, `table3.tex` and the figures.

`results_SMOKE_TEST_NOT_REAL/` (if present) comes from an offline mock used only to test the code.
Those numbers are **not results** and must never be used.
