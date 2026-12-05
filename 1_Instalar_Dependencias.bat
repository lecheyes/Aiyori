@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
title Aiyori - Instalacao

echo ============================================================
echo  Aiyori - Instalacao de dependencias (100%% offline)
echo ============================================================

rem --- Exige Python 3.11 ou 3.12 (3.13+ nao tem as versoes fixadas) ---
set "PY="
py -3.12 --version >nul 2>&1 && set "PY=py -3.12"
if not defined PY (py -3.11 --version >nul 2>&1 && set "PY=py -3.11")
if not defined PY (python -c "import sys; sys.exit(sys.version_info[:2] not in ((3,11),(3,12)))" >nul 2>&1 && set "PY=python")
if not defined PY (
  echo [ERRO] Python 3.11 ou 3.12 nao encontrado. Instale com:
  echo        winget install -e --id Python.Python.3.12
  echo        Depois feche esta janela e rode este arquivo de novo.
  pause
  exit /b 1
)
echo Usando: %PY%
%PY% --version

rem --- Recria o venv se ele foi criado com outra versao do Python ---
if exist "venv\Scripts\python.exe" (
  venv\Scripts\python.exe -c "import sys; sys.exit(sys.version_info[:2] not in ((3,11),(3,12)))" >nul 2>&1 || (
    echo Removendo ambiente virtual incompativel...
    rmdir /s /q venv || goto :erro
  )
)

if not exist "venv\Scripts\python.exe" (
  echo.
  echo [1/5] Criando ambiente virtual...
  %PY% -m venv venv || goto :erro
)

call "venv\Scripts\activate.bat" || goto :erro

echo.
echo [2/5] Atualizando pip...
python -m pip install --upgrade pip wheel setuptools || goto :erro

echo.
echo [3/5] Instalando PyTorch (CPU, exigido pelo argostranslate/stanza)...
python -m pip install torch==2.5.1 --index-url https://download.pytorch.org/whl/cpu || goto :erro

echo.
echo [4/5] Instalando requirements.txt...
python -m pip install -r requirements.txt || goto :erro

echo.
echo [5/5] Baixando modelos offline (argostranslate en-^>pt, ja-^>en e Whisper "small")...
if not exist models mkdir models
if not exist cache mkdir cache
if not exist glossarios mkdir glossarios
python app\setup_models.py --whisper small || goto :erro

echo.
echo ============================================================
echo  Instalacao concluida! Rode 2_Iniciar_App.bat
echo ============================================================
pause
exit /b 0

:erro
echo.
echo [ERRO] A instalacao falhou. Veja as mensagens acima.
pause
exit /b 1
