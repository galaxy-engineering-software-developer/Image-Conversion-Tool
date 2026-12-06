@echo off
rem Windows で 画像変換ソフト.exe をビルドするスクリプト
python -m pip install pillow pyinstaller tkinterdnd2
python -m PyInstaller build.spec --noconfirm
echo.
echo dist\画像変換ソフト.exe ができました
pause
