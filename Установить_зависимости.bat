@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Установка зависимостей ScreenTranslator Pro v3.3

echo ==============================================================
echo   Установка компонентов ScreenTranslator Pro v3.3
echo ==============================================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [ОШИБКА] Python не найден в системе!
    echo Установи Python 3.10 - 3.12 с https://www.python.org/downloads/
    echo Обязательно отметь галочку "Add Python to PATH" при установке.
    echo.
    pause
    exit /b 1
)

for /f "tokens=*" %%v in ('python --version') do echo Найден: %%v
echo.

echo [1/4] Обновление pip и установка ядра (PyQt6, RapidOCR, Pillow, Онлайн-перевод, PyInstaller)...
python -m pip install --upgrade pip
python -m pip install PyQt6 rapidocr-onnxruntime deep-translator numpy Pillow certifi pyinstaller
if errorlevel 1 (
    echo.
    echo [ОШИБКА] Не удалось установить основные библиотеки. Проверь интернет-соединение.
    pause
    exit /b 1
)

echo.
echo [2/4] Установка модулей Windows OCR (быстрое распознавание RU/EN/DE и 3ds Max)...
python -m pip install ^
  winrt-runtime ^
  winrt-Windows.Foundation ^
  winrt-Windows.Foundation.Collections ^
  winrt-Windows.Globalization ^
  winrt-Windows.Graphics.Imaging ^
  winrt-Windows.Media.Ocr ^
  winrt-Windows.Storage.Streams
if errorlevel 1 (
    echo [ВНИМАНИЕ] Windows OCR не установился. Программа автоматически будет использовать RapidOCR.
)

echo.
echo [3/4] Установка офлайн-движка Argos Translate и зависимостей...
python -m pip install argostranslate sentencepiece
if errorlevel 1 (
    echo [ВНИМАНИЕ] Офлайн-движок не установился сейчас. Его можно доустановить позже кнопкой в программе.
)

echo.
echo [4/4] Проверка Windows OCR и Pillow (апскейл OCR + размытие матового стекла)...
python -c "from PIL import Image, ImageEnhance, ImageFilter; print('[OK] Pillow готов')" 2>nul
if errorlevel 1 (
    echo [ОШИБКА] Модуль Pillow не найден! Проверь установку шага 1.
)
python -c "from winrt.windows.media.ocr import OcrEngine; langs=[l.language_tag for l in OcrEngine.available_recognizer_languages]; print('[OK] Windows OCR готов. Языки:', ', '.join(langs) if langs else 'нет установленных языков OCR в Windows')" 2>nul
if errorlevel 1 (
    echo [ИНФО] Windows OCR недоступен, активен запасной движок RapidOCR.
)

echo.
echo ==============================================================
echo   ГОТОВО! Теперь можно запускать "Старт.vbs"
echo   или собрать портативный EXE через "Собрать_EXE.bat"
echo ==============================================================
pause