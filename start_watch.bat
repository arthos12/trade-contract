@echo off
chcp 65001 >nul
cd /d D:\project\合约\信号监控
title 交易员持仓监控 - 龙王 / 熬鹰
:loop
python trader_watch.py --loop
echo.
echo [%date% %time%] 进程退出，10 秒后重启...
timeout /t 10 /nobreak >nul
goto loop