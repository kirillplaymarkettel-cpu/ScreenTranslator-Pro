@echo off
chcp 65001 >nul
title Сборка портативного EXE - ScreenTranslator Pro v3.0

echo Сборка портативной версии v3.0... Подождите 1-2 минуты.
python -m PyInstaller --noconfirm --onedir --windowed --name "ScreenTranslator" ^
  --collect-all rapidocr_onnxruntime ^
  --collect-all deep_translator ^
  --collect-all winrt ^
  main.py

if errorlevel 1 (
    echo.
    echo [ОШИБКА] Сборка не удалась. Сначала запусти "Установить_зависимости.bat".
    pause
    exit /b 1
)

echo.
echo ==========================================================
echo   ГОТОВО! Портативная программа v3.0 лежит в папке:
echo   dist\ScreenTranslator\ScreenTranslator.exe
echo ==========================================================
pause
