@echo off
rem Запуск караоке в консоли (для отладки): приложение со значком в трее, оно запускает веб-сервер; окно панели откроется само.
rem Обычно не нужен: приложение стартует при входе в Windows (задача "Karaoke server"); вручную — ярлык «Караоке».
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Нет .venv — см. README.md, раздел "Установка"
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m karaoke control --open
pause
