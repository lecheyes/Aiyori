@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
title Aiyori - Gerar release v1.0.0

set "PY="
if exist "venv\Scripts\python.exe" set "PY=venv\Scripts\python.exe"
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo [ERRO] Python nao encontrado. Rode 1_Instalar_Dependencias.bat primeiro.
  pause
  exit /b 1
)

"%PY%" "tools\gerar_release.py" || goto :erro
echo.
echo Release pronto em dist\release\  (confira SHA256SUMS.txt)
if /i not "%~1"=="/nopause" pause
exit /b 0

:erro
echo [ERRO] Release abortado (veja as mensagens acima).
if /i not "%~1"=="/nopause" pause
exit /b 1
