@echo off
chcp 65001 >nul
title Установка зависимостей ScreenTranslator Pro

echo ==================================================
echo   Установка компонентов ScreenTranslator Pro
echo ==================================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [ОШИБКА] Python не найден в системе!
    echo Установи Python 3.10 - 3.12 с python.org (обязательно поставь галочку "Add Python to PATH").
    pause
    exit /b 1
)

echo [1/2] Установка основного ядра (PyQt6, RapidOCR, Онлайн-перевод)...
python -m pip install --upgrade pip
python -m pip install PyQt6 rapidocr-onnxruntime deep-translator numpy pyinstaller
if errorlevel 1 (
    echo.
    echo [ОШИБКА] Не удалось установить основные библиотеки. Проверь интернет.
    pause
    exit /b 1
)

echo.
echo [2/2] Установка офлайн-движка Argos Translate...
python -m pip install argostranslate
if errorlevel 1 (
    echo [ВНИМАНИЕ] Офлайн-движок не установился автоматически.
    echo Онлайн-перевод уже полностью работает! Офлайн можно доустановить позже из самой программы.
)

echo.
echo ==================================================
echo   ГОТОВО! Теперь запускай файл "Старт.vbs"
echo ==================================================
pause
