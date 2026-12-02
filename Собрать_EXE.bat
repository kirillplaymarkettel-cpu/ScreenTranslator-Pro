@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Сборка портативного EXE - ScreenTranslator Pro v3.3

echo ==============================================================
echo   Сборка портативной версии ScreenTranslator Pro v3.3
echo ==============================================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [ОШИБКА] Python не найден в системе! Сначала установи Python 3.10 - 3.12.
    pause
    exit /b 1
)

for %%F in (main.py core_config.py win_api.py ui_theme.py ocr_translator.py overlay_system.py dialogs_extra.py) do (
    if not exist "%%F" (
        echo [ОШИБКА] Отсутствует обязательный модуль: %%F
        echo Убедись, что все 7 .py-файлов лежат в одной папке рядом с батником.
        pause
        exit /b 1
    )
)

echo [1/2] Проверка синтаксиса всех 7 модулей...
python -m py_compile main.py core_config.py win_api.py ui_theme.py ocr_translator.py overlay_system.py dialogs_extra.py
if errorlevel 1 (
    echo [ОШИБКА] Найдена синтаксическая ошибка в исходном коде!
    pause
    exit /b 1
)

echo [2/2] Сборка PyInstaller (--onedir --windowed)... Подождите 1-3 минуты.
python -m PyInstaller --noconfirm --clean --onedir --windowed --name "ScreenTranslator" ^
  --paths "." ^
  --hidden-import core_config ^
  --hidden-import win_api ^
  --hidden-import ui_theme ^
  --hidden-import ocr_translator ^
  --hidden-import overlay_system ^
  --hidden-import dialogs_extra ^
  --collect-all PIL ^
  --hidden-import PIL.Image ^
  --hidden-import PIL.ImageEnhance ^
  --hidden-import PIL.ImageFilter ^
  --collect-all certifi ^
  --collect-all rapidocr_onnxruntime ^
  --collect-all onnxruntime ^
  --collect-all deep_translator ^
  --collect-all argostranslate ^
  --collect-all ctranslate2 ^
  --collect-all sentencepiece ^
  --collect-all winrt ^
  --collect-all winrt.runtime ^
  --collect-all winrt.windows.foundation ^
  --collect-all winrt.windows.foundation.collections ^
  --collect-all winrt.windows.globalization ^
  --collect-all winrt.windows.graphics.imaging ^
  --collect-all winrt.windows.media.ocr ^
  --collect-all winrt.windows.storage.streams ^
  --hidden-import winrt ^
  --hidden-import winrt.runtime ^
  --hidden-import winrt.system ^
  --hidden-import winrt.windows.foundation ^
  --hidden-import winrt.windows.foundation.collections ^
  --hidden-import winrt.windows.globalization ^
  --hidden-import winrt.windows.graphics.imaging ^
  --hidden-import winrt.windows.media.ocr ^
  --hidden-import winrt.windows.storage.streams ^
  main.py

if errorlevel 1 (
    echo.
    echo [ОШИБКА] Сборка не удалась. Сначала запусти "Установить_зависимости.bat".
    pause
    exit /b 1
)

echo.
echo ==============================================================
echo   ГОТОВО! Портативная программа v3.3 лежит в папке:
echo   dist\ScreenTranslator\ScreenTranslator.exe
echo ==============================================================
pause