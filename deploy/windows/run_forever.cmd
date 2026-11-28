@echo off
rem Keeps the bot running: restarts it 15 seconds after a crash or network loss.
rem Log: data\bot.log
set PYTHONIOENCODING=utf-8
cd /d "%~dp0..\.."
if not exist data mkdir data
:loop
echo [%date% %time%] start>> data\bot.log
".venv\Scripts\python.exe" -m salon_bot >> data\bot.log 2>&1
echo [%date% %time%] exited with code %errorlevel%, restart in 15s>> data\bot.log
timeout /t 15 /nobreak >nul
goto loop
