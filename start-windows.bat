@echo off
rem Starts the reader app on this computer only, then opens it in your browser.
rem Leave this window open while you add books. Close it to stop.
cd /d "%~dp0"
set PORT=8780
curl -s http://localhost:%PORT%/ | find "manifest.webmanifest" >nul 2>nul
if not errorlevel 1 (
  echo The reader app is already running at http://localhost:%PORT%/ ^(started earlier^). Opening it.
  start "" "http://localhost:%PORT%/"
  goto :eof
)
echo Novel reader is at http://localhost:%PORT%/ (always use this exact address so your books stay in one place)
start "" "http://localhost:%PORT%/"
where py >nul 2>nul && (py -3 server.py & goto :eof)
where python >nul 2>nul && (python server.py & goto :eof)
echo Python is needed to start the app. Install Python 3 from python.org, then run this again.
pause
