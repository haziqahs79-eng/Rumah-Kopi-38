@echo off
cd /d "%~dp0"
echo Installing project dependencies...
python -m pip install -r requirements.txt
if errorlevel 1 (
  echo Installation failed. Open Anaconda Prompt and run pip install -r requirements.txt
  pause
  exit /b 1
)
echo.
python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501
pause
