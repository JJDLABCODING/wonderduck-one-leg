"""윈도우 실행 파일 만들기: release/DuckFleet_windows.zip (DuckFleet.exe + robots.json + 사용법.txt).

사용: python build_windows.py   (이 폴더에서, pyinstaller와 websockets 필요)
exe에는 fleet.html, 인사/양해 소리, 지금의 robots.json이 들어간다.
"""
import shutil, subprocess, sys, zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
WORK = HERE / "build"
OUT = ROOT / "release" / "DuckFleet_windows.zip"

data = [(HERE / "fleet.html", "."), (ROOT / "sounds" / "guide_voice.mp3", "sounds"), (ROOT / "sounds" / "rest_voice.mp3", "sounds")]
if (HERE / "robots.json").exists(): data.append((HERE / "robots.json", "."))
shutil.rmtree(WORK, ignore_errors=True)
subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--console", "--name", "DuckFleet",
                "--distpath", str(WORK / "dist"), "--workpath", str(WORK / "work"), "--specpath", str(WORK),
                "--paths", str(ROOT), "--paths", str(ROOT / "robot"), "--hidden-import", "nod_quack",
                *[x for src, dst in data for x in ("--add-data", f"{src};{dst}")], str(HERE / "fleet.py")], check=True)
OUT.parent.mkdir(exist_ok=True)
with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
    z.write(WORK / "dist" / "DuckFleet.exe", "DuckFleet/DuckFleet.exe")
    z.write(HERE / "사용법.txt", "DuckFleet/사용법.txt")
    if (HERE / "robots.json").exists(): z.write(HERE / "robots.json", "DuckFleet/robots.json")   # exe 옆에 두면 이 파일을 먼저 읽는다
shutil.rmtree(WORK, ignore_errors=True)
print("만듦:", OUT)
