@echo off
cd /d "%~dp0"
echo === Setting up the experiment kit (one time, about 3-5 minutes) ===
python --version || (echo Python is not installed. Install Python 3.10+ from python.org and tick "Add to PATH". & pause & exit /b 1)
if not exist .venv python -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
python -m playwright install chromium
if not exist .env copy config.example.env .env
echo.
echo === Checking the benchmark with the scripted baseline (no AI, about 1 minute) ===
python run_experiment.py --configs scripted --reps 1
echo.
echo Setup finished. Now open the file ".env" in Notepad, paste your API key, save it,
echo then double-click 2_quick_test.bat
pause
