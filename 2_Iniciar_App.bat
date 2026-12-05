@echo off
setlocal
cd /d "%~dp0"

if not exist "venv\Scripts\pythonw.exe" (
  echo [ERRO] Ambiente nao encontrado. Rode primeiro 1_Instalar_Dependencias.bat
  pause
  exit /b 1
)

rem pythonw = abre o Aiyori sem janela de terminal
start "" "venv\Scripts\pythonw.exe" "app\main.py"
