@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo [1/2] 正在抓取全台股上市櫃最新資料（約 15~30 秒）...
python main_pipeline.py

echo [2/2] 正在啟動本機儀表板...
start /b python -m http.server 8000
timeout /t 1 /nobreak >nul
start http://localhost:8000/index.html
