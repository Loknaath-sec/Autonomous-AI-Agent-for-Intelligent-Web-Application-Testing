@echo off
cd /d "%~dp0"
call .venv\Scripts\activate.bat
echo === Quick test: 2 tasks, 1 repetition, all AI setups (a few cents, 2-5 minutes) ===
python run_experiment.py --reps 1 --tasks T1,T2 --configs single,no_verifier,full
echo.
echo If you see lines ending in PASS / DEFECT above, the AI connection works.
echo If you see LLM_ERROR or a red error, send a screenshot.
echo Next: double-click 3_full_run.bat
pause
