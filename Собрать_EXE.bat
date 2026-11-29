@echo off
chcp 65001 >nul
title Сборка портативного EXE - ScreenTranslator Pro

echo Сборка портативной версии... Подождите 1-2 минуты.
python -m PyInstaller --noconfirm --onedir --windowed --name "ScreenTranslator" ^
  --collect-all rapidocr_onnxruntime ^
  --collect-all deep_translator ^
  main.py

if errorlevel 1 (
    echo.
    echo [ОШИБКА] Сборка не удалась. Убедитесь, что запускали "Установить_зависимости.bat".
    pause
    exit /b 1
)

echo.
echo ==========================================================
echo   ГОТОВО! Портативная программа лежит в папке:
echo   dist\ScreenTranslator\ScreenTranslator.exe
echo ==========================================================
pause
