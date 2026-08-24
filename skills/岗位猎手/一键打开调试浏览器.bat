@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
title 求职助手 - 调试浏览器启动器
echo ============================================
echo   求职套件 - 一键打开调试浏览器
echo ============================================
echo.

rem ---- 定位 Edge 可执行文件 ----
set "EDGE_CMD=msedge"
if exist "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" set "EDGE_CMD=C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
if exist "C:\Program Files\Microsoft\Edge\Application\msedge.exe" set "EDGE_CMD=C:\Program Files\Microsoft\Edge\Application\msedge.exe"
if exist "%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe" set "EDGE_CMD=%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"

rem ---- 独立配置目录（不碰用户自己的 Edge，登录态保留在这里）----
set "PROFILE=%LOCALAPPDATA%\JobHunterEdgeProfile"

rem ---- 判断 9222 当前状态 ----
netstat -ano | findstr ":9222" >nul 2>&1
if %errorlevel%==0 (
    rem 端口被占：检查是不是正常的 DevTools 服务
    curl -s --max-time 2 "http://127.0.0.1:9222/json/version" | findstr "Browser" >nul 2>&1
    if %errorlevel%==0 (
        echo [提示] 调试浏览器已在运行，可直接使用，无需重复打开。
    ) else (
        echo [提示] 端口 9222 被占用但不是调试服务（可能是残留进程）。
        echo   请按 Ctrl+Shift+Esc 打开任务管理器，结束占用 9222 端口的进程后重试；
        echo   或重启电脑后直接双击本文件即可。
    )
    pause
    exit /b 1
)

echo [1/3] 正在打开浏览器（独立窗口，不影响您正在使用的浏览器）...
start "" "%EDGE_CMD%" --remote-debugging-port=9222 --remote-allow-origins=* --user-data-dir="%PROFILE%" "https://www.zhipin.com/"

echo [2/3] 等待调试端口就绪（最多 20 秒）...
set /a n=0
:waitloop
timeout /t 1 /nobreak >nul
netstat -ano | findstr ":9222" >nul 2>&1
if %errorlevel%==0 goto ok
set /a n+=1
if %n% lss 20 goto waitloop

echo.
echo [失败] 20 秒内未检测到调试端口。请关闭冲突程序后重试。
pause
exit /b 1

:ok
echo [3/3] 调试端口已就绪！请在独立窗口中完成登录（只需登录一次，以后自动保持）：
echo   - Boss直聘:   https://www.zhipin.com/
echo   - 粤就业:     https://ggfw.hrss.gd.gov.cn/recruitment/internet/main/#/home
echo   - 国家24365:  https://job.ncss.cn/
echo.
echo 登录完成后，回到对话告诉助手即可自动继续，无需其它操作。
echo 本窗口可以关闭。
pause
