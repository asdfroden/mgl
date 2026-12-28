@echo off
cd /d "%~dp0"
set PY=py -3.13
%PY% -m venv build\env || goto fail
build\env\Scripts\python -m pip install pywebview==5.4 pyinstaller==6.11.1 || goto fail
build\env\Scripts\pyinstaller --noconfirm --windowed --name mgl --contents-directory internal --distpath build\out --workpath build\work --specpath build ^
 --hidden-import configparser --hidden-import uuid --hidden-import zipfile --hidden-import shlex --hidden-import secrets ^
 --hidden-import webbrowser --hidden-import http.server --hidden-import urllib.request --hidden-import winreg --hidden-import _winapi ^
 --hidden-import ctypes.wintypes mgl.py || goto fail
xcopy /e /i /y build\out\mgl mgl >nul || goto fail
xcopy /i /y modules\engine mgl\modules\engine >nul || goto fail
xcopy /i /y modules\web mgl\modules\web >nul || goto fail
xcopy /i /y modules\steam mgl\modules\steam >nul || goto fail
xcopy /i /y modules\webservices mgl\modules\webservices >nul || goto fail
for %%F in (code\mAIO_engine.py code\maio.py code\nexus.html code\index.html app\mAIO_engine.py app\nexus.html) do if exist mgl\%%F del mgl\%%F
if exist mgl\_internal rmdir /s /q mgl\_internal
echo Done. Your app is mgl\mgl.exe
pause
exit /b
:fail
echo Build failed. See the messages above.
pause
