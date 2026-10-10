@echo off
rem Установка компонентов Спутника: Python и библиотеки (uv), всё внутри папки программы.
rem Запускается установщиком; можно запустить и вручную, чтобы починить установку.
chcp 65001 >nul
setlocal
set "ROOT=%~dp0.."
set "UV_PYTHON_INSTALL_DIR=%ROOT%\python"
set "UV_CACHE_DIR=%ROOT%\cache"
set "UV_PROJECT_ENVIRONMENT=%ROOT%\app\.venv"
set "UV_PYTHON_PREFERENCE=only-managed"

rem Клон голоса нужен только с видеокартой NVIDIA: без неё ставим лёгкий набор (голос Piper)
set "GROUPS="
where nvidia-smi >nul 2>nul || set "GROUPS=--no-group clone"

echo.
echo  Устанавливаю компоненты Спутника. Это займёт несколько минут
echo  (с видеокартой NVIDIA скачивается около 3 ГБ).
echo.
"%ROOT%\bin\uv.exe" sync --frozen --project "%ROOT%\app" %GROUPS%
if errorlevel 1 (
  echo.
  echo  Не получилось установить компоненты. Сфотографируйте это окно и отправьте разработчику.
  pause
  exit /b 1
)
exit /b 0
