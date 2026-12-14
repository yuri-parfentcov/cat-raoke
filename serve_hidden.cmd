@echo off
rem Запуск веб-сервера караоке без окна (используется задачей планировщика "Karaoke server").
rem Лог: work\serve.log
cd /d "%~dp0"
if not exist work mkdir work
.venv\Scripts\python.exe -m karaoke serve >> work\serve.log 2>&1
