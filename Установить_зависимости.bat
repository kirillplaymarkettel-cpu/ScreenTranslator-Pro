@echo off
chcp 65001 >nul
title Установка зависимостей ScreenTranslator Pro v3.0

echo ======================================================
echo   Установка компонентов ScreenTranslator Pro v3.0
echo ======================================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [ОШИБКА] Python не найден в системе!
    echo Установи Python 3.10 - 3.12 с python.org (с галочкой "Add Python to PATH").
    pause
    exit /b 1
)

echo [1/3] Проверка основного ядра (PyQt6, RapidOCR, Онлайн-перевод)...
python -m pip install --upgrade pip
python -m pip install PyQt6 rapidocr-onnxruntime deep-translator numpy pyinstaller
if errorlevel 1 (
    echo.
    echo [ОШИБКА] Не удалось установить основные библиотеки. Проверь интернет.
    pause
    exit /b 1
)

echo.
echo [2/3] Установка модуля Windows OCR (чистая работа с кириллицей и 3ds Max)...
python -m pip install winrt-runtime winrt-Windows.Foundation winrt-Windows.Foundation.Collections winrt-Windows.Globalization winrt-Windows.Graphics.Imaging winrt-Windows.Media.Ocr winrt-Windows.Storage.Streams
if errorlevel 1 (
    echo [ВНИМАНИЕ] Windows OCR не установился. Программа автоматически будет использовать RapidOCR.
)

echo.
echo [3/3] Проверка офлайн-движка Argos Translate...
python -m pip install argostranslate
if errorlevel 1 (
    echo [ВНИМАНИЕ] Офлайн-движок можно доустановить позже кнопкой прямо из программы.
)

echo.
echo ======================================================
echo   ГОТОВО! Теперь запускай файл "Старт.vbs"
echo ======================================================
pause
