@echo off
rem Lance l API sur ce PC (necessaire pour LLM_PROVIDER=claude_code). Docker Desktop doit etre ouvert.
cd /d "%~dp0"
docker compose up -d --wait db || goto :error
docker compose stop api
.venv\Scripts\python.exe -m alembic upgrade head || goto :error
echo.
echo Interface : http://localhost:8000/   (Ctrl+C pour arreter)
.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
goto :eof
:error
echo.
echo Echec : verifie que Docker Desktop est ouvert, puis relance.
pause
exit /b 1
