
# 引数なしの `just` でレシピ一覧を表示
default:
    @just --list

set windows-shell := ["powershell.exe", "-NoLogo", "-NoProfile", "-Command"]

lab:
    cd robotics-hub; npm run dev:ver002

# 接続中のCoreS3を登録。例: just usb-watch-on COM10
usb-watch-on port="":
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File link/host/install_usb_watch.ps1 {{port}}

# スタートアップを解除し、監視に終了を依頼する
usb-watch-off:
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File link/host/uninstall_usb_watch.ps1
