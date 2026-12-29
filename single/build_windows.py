"""윈도우 실행 파일 만들기: release/DuckControl_windows.zip. 사용(윈도우): python build_windows.py   (pyinstaller, websockets 필요)"""
import shutil, subprocess, sys, zipfile
from pathlib import Path
HERE = Path(__file__).resolve().parent; ROOT = HERE.parent; WORK = HERE / "build"; OUT = ROOT / "release" / "DuckControl_windows.zip"
data = [(HERE / "duck.html", "."), *((f, "models") for f in sorted((HERE / "models").glob("*.onnx")))]
shutil.rmtree(WORK, ignore_errors=True)
subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--console", "--name", "DuckControl",
                "--distpath", str(WORK / "dist"), "--workpath", str(WORK / "work"), "--specpath", str(WORK),
                "--paths", str(ROOT / "fleet"), "--paths", str(ROOT), "--paths", str(ROOT / "robot"), "--hidden-import", "nod_quack",
                *[x for src, dst in data for x in ("--add-data", f"{src};{dst}")], str(HERE / "duck.py")], check=True)
OUT.parent.mkdir(exist_ok=True)
with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
    z.write(WORK / "dist" / "DuckControl.exe", "DuckControl/DuckControl.exe"); z.write(HERE / "사용법.txt", "DuckControl/사용법.txt")
shutil.rmtree(WORK, ignore_errors=True)
print("만듦:", OUT)
