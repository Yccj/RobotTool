@echo off
chcp 65001 >nul
echo 开始打包机械臂备份工具...
echo.

if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

python -m PyInstaller --onefile --windowed --name "机械臂备份工具0312" ^
--add-data "config.py;." ^
--add-data "models.py;." ^
--add-data "utils.py;." ^
--add-data "services;services" ^
--add-data "widgets;widgets" ^
--add-data "ui;ui" ^
--hidden-import paramiko ^
--hidden-import tkinter ^
--hidden-import tkinter.scrolledtext ^
--hidden-import tkinter.filedialog ^
--hidden-import tkinter.messagebox ^
--hidden-import tkinter.ttk ^
mian.py

if %errorlevel% equ 0 (
    echo.
    echo 打包成功！
    echo 输出文件: dist\机械臂备份工具0312.exe
) else (
    echo.
    echo 打包失败！
)

echo.
pause