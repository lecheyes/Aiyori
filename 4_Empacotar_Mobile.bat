@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
title Aiyori - Empacotar para celular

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

echo Gerando pacotes em dist\mobile ...
"%PY%" "tools\empacotar_mobile.py" || goto :erro

echo.
echo ============================================================
echo  Pronto! Pacotes em dist\mobile\
echo   - Aiyori-Android-Chromium.zip  (Quetta, Mises etc.: Extensoes ^> modo desenvolvedor ^> + (from .zip))
echo   - Aiyori-Android-Firefox.zip   (RECOMENDADO - Firefox Android 142+: assine em addons.mozilla.org e instale o .xpi pelo arquivo)
echo  A traducao por IA funciona direto no celular com a sua chave (Gemini/Groq);
echo  o app desktop nao e necessario.
echo ============================================================
if /i not "%~1"=="/nopause" pause
exit /b 0

:erro
echo [ERRO] Falha ao gerar os pacotes.
if /i not "%~1"=="/nopause" pause
exit /b 1
