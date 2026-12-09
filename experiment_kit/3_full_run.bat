@echo off
cd /d "%~dp0"
call .venv\Scripts\activate.bat
echo === FULL EXPERIMENT: 4 setups x 3 sites x 10 tasks x 5 repetitions = 600 task runs ===
echo Keep the laptop plugged in and awake. With OpenAI this takes about 1-3 hours.
echo If it stops, run 4_resume.bat to continue where it left off.
python run_experiment.py --reps 5
echo.
echo FINISHED. Zip the newest folder inside "results" and send it back.
pause
