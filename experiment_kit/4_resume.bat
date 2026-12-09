@echo off
cd /d "%~dp0"
call .venv\Scripts\activate.bat
for /f "delims=" %%d in ('dir /b /ad /o-d results') do (set LAST=%%d & goto found)
:found
set LAST=%LAST: =%
echo Resuming results\%LAST%
python run_experiment.py --reps 5 --resume "results\%LAST%"
pause
