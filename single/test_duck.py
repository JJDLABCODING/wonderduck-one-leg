"""1대용 조종 시험(약 30초). 가짜 로봇과 조종 프로그램을 다른 포트에 띄워 화면처럼 명령을 보낸다. 사용: python test_duck.py [DuckControl.exe]"""
import asyncio, json, os, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
from websockets.asyncio.client import connect
H = Path(__file__).resolve().parent; bad = 0
def check(name, ok, info=""):
    global bad; bad += not ok; print(("통과 " if ok else "실패 ") + name, info, flush=True)
async def main():
    tmp = Path(tempfile.mkdtemp()) / "duck.json"; tmp.write_text(json.dumps(dict(port=8795, host="", camera_port=9243, studio_port=9290)))
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8"); app = [sys.argv[1]] if len(sys.argv) > 1 else [sys.executable, str(H / "duck.py")]
    ps = [subprocess.Popen([sys.executable, str(H / "fake_duck.py"), "--control", "9201", "--studio", "9290", "--camera", "9243", "--source", "8782"], env=env),
          subprocess.Popen([*app, "--settings", str(tmp), "--no-browser"], env=env)]
    ui = {}
    def http(data=None): return urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8782/state", data=json.dumps(data).encode() if data else None), timeout=3).read()
    F = lambda: json.loads(http()); D = lambda: ui["duck"]
    try:
        for _ in range(60):
            try: U = await connect("ws://127.0.0.1:8795/ws", origin="http://127.0.0.1:8795", max_size=None); break
            except OSError: await asyncio.sleep(.25)
        async def listen():
            async for t in U: ui.update(json.loads(t))
        task = asyncio.create_task(listen()); say = lambda **m: U.send(json.dumps(m))
        async def until(f, limit=6):
            end = time.time() + limit
            while time.time() < end:
                try:
                    if f(): return True
                except (KeyError, IndexError): pass
                await asyncio.sleep(.05)
            return False
        async def hold(v, sec, speed=1.):
            end = time.time() + sec
            while time.time() < end: await say(t="move", v=v, speed=speed); await asyncio.sleep(.08)
            f = F(); await say(t="move", v=[0, 0, 0], speed=1); return f
        check("주소가 없으면 연결하지 않음", await until(lambda: D()["error"] == "주소 없음"))
        await say(t="host", host="http://x/y"); check("잘못된 주소 거절", await until(lambda: "잘못" in D()["message"]))
        await say(t="host", host="127.0.0.1:9201"); check("주소를 넣으면 연결되고 저장", await until(lambda: D()["can_move"]) and json.loads(tmp.read_text("utf-8"))["host"] == "127.0.0.1:9201")
        for path in ("/ws", "/camera"):
            try: await connect("ws://127.0.0.1:8795" + path, origin="http://evil.example"); blocked = False
            except Exception: blocked = True
            check("다른 웹사이트 차단 " + path, blocked)
        v = (await hold([0, 1, 0], .8))["v"]; check("앞으로 0.20", abs(v[0] - .2) < .005 and v[1] == v[2] == 0, v)
        check("떼면 멈춤", await until(lambda: not any(F()["v"]), .5))
        v = (await hold([1, 0, 0], .6))["v"]; check("오른쪽 스틱은 오른쪽(-y)", v[1] < -.19, v)
        v = (await hold([0, 0, 1], .6, .25))["v"]; check("오른쪽 돌기(-), 느려도 0.6 이상", -1 <= v[2] <= -.6, v)
        await say(t="move", v=[0, 1, 0], speed=1); await asyncio.sleep(.2); check("화면 신호가 끊기면 멈춤", any(F()["v"]) and await until(lambda: not any(F()["v"]), .8))
        await say(t="head", on=True); check("고개 모드", await until(lambda: D()["head_ready"])); await asyncio.sleep(.3)
        f = await hold([0, 1, 0], .7); check("고개: 위로 밀면 부리 위(+), 걷지 않음", f["head"] > .3 and not any(f["v"]), round(f["head"], 2)); await asyncio.sleep(.3)
        await say(t="head", on=False); check("걷기 모드로 돌아옴", await until(lambda: not D()["head_ready"])); await asyncio.sleep(.4)
        n = len(F()["quacks"]); await say(t="do", name="quack"); check("꽥", await until(lambda: len(F()["quacks"]) == n + 1)); await until(lambda: not D()["working"])
        # 모델: 서 있으면 거절, 쉬면 넣기
        await say(t="ready", name="forward_roll"); check("서 있으면 넣지 않음", await until(lambda: "쉬기" in D()["models_note"]) and not D()["tricks"])
        await say(t="do", name="rest"); await until(lambda: D()["motion_enabled"] is False and D()["rest_phase"] == "rested", 8)
        for k in ("forward_roll", "moonwalk_3s"):
            await say(t="ready", name=k); ok = await until(lambda: any(m["file"] == k + ".onnx" for m in D()["models"]) and not D()["working_on"]); check("넣기 " + k, ok, D()["models_note"])
        await say(t="file", name="내 동작.onnx"); await U.send(os.urandom(2_000_000)); check("내 파일 넣기(한글, 2MB)", await until(lambda: any(m["file"] == "내 동작.onnx" for m in D()["models"]) and not D()["working_on"]))
        await say(t="file", name="run.onnx"); await U.send((H.parent / "tricks/models/run.onnx").read_bytes()); check("3초 조건에서 안 되는 모델 막기", await until(lambda: "설치 프로그램" in D()["models_note"]) and len(D()["models"]) == 3)
        await say(t="file", name="a.txt"); await U.send(b"x" * 5000); check("onnx가 아니면 막기", await until(lambda: ".onnx" in D()["models_note"] and "a.txt" in D()["models_note"]))
        check("드롭박스 이름", await until(lambda: {t["name"] for t in D()["tricks"]} == {"앞구르기", "문워크 3초", "내 동작"}), [t["name"] for t in D()["tricks"]])
        ids = {t["name"]: t["id"] for t in D()["tricks"]}
        await say(t="trick", id=ids["앞구르기"]); check("쉬는 중에는 동작 안 함", await until(lambda: "서 있는 상태" in D()["message"])); await until(lambda: not D()["working"])
        await say(t="do", name="stand"); await until(lambda: D()["can_move"] and not D()["working"], 8); await asyncio.sleep(.5)
        await say(t="trick", id=ids["앞구르기"]); check("고르면 그 동작이 실행", await until(lambda: F()["skill"] == ids["앞구르기"], 2)); check("3초 뒤 끝남", await until(lambda: D()["message"] == "앞구르기 끝남", 6), D()["message"])
        await say(t="trick", id="custom_" + "0" * 32); await asyncio.sleep(.6); check("없는 동작은 무시", F()["skill"] is None)
        http(dict(temp=80.)); await until(lambda: D()["motor_temp_c"] >= 79); await say(t="trick", id=ids["앞구르기"]); check("70도 이상이면 거절", await until(lambda: "뜨거움" in D()["message"]) and F()["skill"] is None)
        http(dict(temp=35.)); await until(lambda: not D()["working"]); await say(t="trick", id=ids["내 동작"]); await asyncio.sleep(1); await say(t="relax"); check("동작 중 긴급 힘 풀기", await until(lambda: not F()["enabled"], 1.5), D()["message"])
        await asyncio.sleep(3); await say(t="remove", id=ids["내 동작"]); check("모델 빼기", await until(lambda: len(D()["tricks"]) == 2 and not D()["working_on"]), D()["models_note"])
        await say(t="link", on=False); check("연결 끊기", await until(lambda: D()["paused"] and not D()["connected"] and not D()["tricks"]) and "끊음" in D()["error"], D()["error"])
        await asyncio.sleep(1.5); check("끊은 뒤에는 다시 붙지 않음", not D()["connected"])
        await say(t="link", on=True); check("다시 연결", await until(lambda: D()["connected"] and not D()["paused"] and len(D()["tricks"]) == 2))
        print("거절된 신호:", [x for x in F()["log"] if x[1].startswith("BAD")]); ps[0].kill(); check("로봇이 꺼지면 알려 줌", await until(lambda: not D()["connected"] and not D()["tricks"], 6), D()["error"])
        task.cancel()
    finally:
        # exe는 자식 프로세스로 한 번 더 켜지므로 함께 끈다
        if os.name == "nt": subprocess.run(["taskkill", "/F", "/T", "/PID", str(ps[1].pid)], capture_output=True)
        for p in ps: p.kill()
    print("모두 통과" if not bad else f"{bad}개 실패"); sys.exit(bool(bad))
asyncio.run(main())
