@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo 正在啟動全市場金融量化系統...
start /b python -m http.server 8000
timeout /t 1 /nobreak >nul
start http://localhost:8000/index.html
