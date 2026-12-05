@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
title Aiyori - Gerar executavel
set "DIST=dist\Aiyori"
if /i "%~1"=="/syncOnly" goto :only_sync

if not exist "venv\Scripts\python.exe" (
  echo [ERRO] Rode primeiro 1_Instalar_Dependencias.bat
  if /i not "%~1"=="/nopause" pause
  exit /b 1
)
call "venv\Scripts\activate.bat"

if not exist "app\icone.ico" (
  echo Gerando icones a partir de assets\nova_logo.png...
  python app\gerar_icones.py || goto :erro
)
if not exist "models\argos" (
  echo [AVISO] Modelos ainda nao baixados. Baixando agora...
  python app\setup_models.py --whisper small || goto :erro
)

echo Empacotando o Aiyori.exe com PyInstaller (pode demorar varios minutos)...
pyinstaller --noconfirm --clean --noconsole --onedir ^
  --name "Aiyori" ^
  --icon="app\icone.ico" ^
  --add-data "app\icone.ico;." ^
  --add-data "app\logo.png;." ^
  --add-data "app\locales;locales" ^
  --add-data "app\player_ui;player_ui" ^
  --add-data "extension\fonts;fonts" ^
  --paths app ^
  --collect-all customtkinter ^
  --collect-all tkinterdnd2 ^
  --collect-all argostranslate ^
  --collect-all stanza ^
  --collect-all sacremoses ^
  --collect-all sentencepiece ^
  --collect-all ctranslate2 ^
  --collect-all faster_whisper ^
  --collect-all onnxruntime ^
  --collect-all tokenizers ^
  --collect-all pyaudiowpatch ^
  --collect-all imageio_ffmpeg ^
  --collect-all pysubs2 ^
  --collect-submodules uvicorn ^
  --collect-submodules yt_dlp ^
  --hidden-import PIL._tkinter_finder ^
  --hidden-import app_paths ^
  --hidden-import bridge_server ^
  --hidden-import translator_engine ^
  --hidden-import whisper_engine ^
  --hidden-import glossary_manager ^
  --hidden-import overlay_window ^
  --hidden-import llm_client ^
  --hidden-import config_manager ^
  --hidden-import i18n ^
  --hidden-import vocab_manager ^
  --hidden-import support ^
  --hidden-import theme ^
  --hidden-import video_subtitle_extractor ^
  --hidden-import local_player ^
  app\main.py || goto :erro

echo Copiando modelos, glossarios e extensao para %DIST% ...
xcopy "models" "%DIST%\models\" /E /I /Y /Q >nul || goto :erro
call :sync_dist || goto :erro
if exist "app\pix_qr.png" copy /Y "app\pix_qr.png" "%DIST%\pix_qr.png" >nul

echo.
echo ============================================================
echo  Pronto! Abra "%DIST%\Aiyori.exe" (sem terminal).
echo  Para outro PC, copie a pasta "%DIST%" inteira.
echo  O pacote nao leva config.json nem vocabulario.json (sem chaves).
echo ============================================================
if /i not "%~1"=="/nopause" pause
exit /b 0

:only_sync
call :sync_dist || goto :erro
exit /b 0

rem ---- sincronizacao limpa (sem dados pessoais); reutilizada por tools\gerar_release.py
:sync_dist
if exist "%DIST%\extension" rmdir /S /Q "%DIST%\extension"
xcopy "extension" "%DIST%\extension\" /E /I /Y /Q >nul || exit /b 1
if exist "%DIST%\glossarios" rmdir /S /Q "%DIST%\glossarios"
mkdir "%DIST%\glossarios"
for %%F in (glossarios\*.json) do (
  echo %%~nxF | findstr /B /I "obra-" >nul || copy /Y "%%F" "%DIST%\glossarios\" >nul
)
if exist "%DIST%\locales" rmdir /S /Q "%DIST%\locales"
xcopy "app\locales" "%DIST%\locales\" /E /I /Y /Q >nul || exit /b 1
if not exist "%DIST%\cache" mkdir "%DIST%\cache"
rem NUNCA levar config.json / vocabulario.json: o app cria os dois no 1o uso (padrao: motor offline, sem chaves)
if exist "%DIST%\config.json" del /Q "%DIST%\config.json"
if exist "%DIST%\vocabulario.json" del /Q "%DIST%\vocabulario.json"
if exist "support_config.json" copy /Y "support_config.json" "%DIST%\support_config.json" >nul
exit /b 0

:erro
echo [ERRO] Falha ao gerar o Aiyori.exe.
if /i not "%~1"=="/nopause" pause
exit /b 1
