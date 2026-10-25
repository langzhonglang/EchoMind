@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================
echo EchoMind 2.0 - AI 歌单生成器
echo ============================================================
echo.
echo 如果使用云端模型，请先复制 .env.example 为 .env 并填写配置。
echo 没有网络时可以先运行: set ECHOMIND_PROVIDER=mock
echo.
python app.py
pause
