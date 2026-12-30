@echo off
chcp 65001 > nul
echo ========================================================
echo   KHOI DONG PBL6 (BACKEND 8000 + FRONTEND 5174)
echo ========================================================
echo.
start "PBL6 Backend (8000)" cmd /k ""%~dp0start_app.bat""
echo Dang cho backend san sang...
powershell -NoProfile -Command "$deadline = (Get-Date).AddSeconds(30); while ((Get-Date) -lt $deadline) { try { $response = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/api/v1/status' -UseBasicParsing -TimeoutSec 1; if ($response.StatusCode -eq 200) { exit 0 } } catch {}; Start-Sleep -Seconds 1 }; exit 1"
if errorlevel 1 (
  echo [CANH BAO] Backend chua san sang sau 30 giay. Frontend van se duoc mo.
) else (
  echo Backend da san sang.
)
start "PBL6 Frontend (5174)" cmd /k ""%~dp0start_frontend.bat""
echo Da mo 2 cua so: backend va frontend.
echo Doi backend bao "Uvicorn running" roi mo http://localhost:5174
pause
