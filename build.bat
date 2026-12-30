@echo off
rem Builds dist\ReelabelSetup.exe. Needs Python 3.13 with: pip install pyinstaller pywebview
rem and mkvpropedit.exe + mkvextract.exe (from MKVToolNix) in a folder called mkv beside this file.
cd /d "%~dp0"
if exist venv\Scripts\python.exe (set PY=venv\Scripts\python.exe) else (set PY=python)
%PY% -m PyInstaller --noconfirm --clean --onedir --windowed --noupx --name Reelabel --icon src\reelabel.ico --version-file version.txt --paths src ^
 --add-data "src\web;web" --add-data "src\reelabel.ico;." --add-data "licenses;licenses" --add-binary "mkv\mkvpropedit.exe;mkv" --add-binary "mkv\mkvextract.exe;mkv" ^
 --exclude-module tkinter --exclude-module PIL --exclude-module numpy --exclude-module setuptools src\app.py || exit /b 1
%PY% pack.py %* || exit /b 1
