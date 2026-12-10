@echo off
rem Prints the full path of a Python 3.8+ for `mingw32-make web-setup` and `mingw32-make web`.
rem Tries the interpreter given as %1 (the Makefile's PYTHON=), then every python3, python and py
rem on PATH, in PATH order. The Microsoft Store "app execution alias" stubs, which only point to
rem the Store, fail the version check and are skipped. Prints nothing and exits 1 if none works.
setlocal
if not "%~1"=="" (
    "%~1" -c "import sys; sys.exit(sys.version_info < (3, 8))" >nul 2>&1 && (echo %~1& exit /b 0)
)
for /f "delims=" %%p in ('where python3 python py 2^>nul') do (
    "%%p" -c "import sys; sys.exit(sys.version_info < (3, 8))" >nul 2>&1 && (echo %%p& exit /b 0)
)
exit /b 1
