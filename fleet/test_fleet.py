"""통합 조종 시험. 가짜 로봇 7대와 조종 프로그램을 다른 포트에 따로 띄워 화면처럼 명령을 보낸다. 사용: python test_fleet.py"""
import asyncio, json, os, signal, subprocess, sys, tempfile, time
from pathlib import Path
from websockets.asyncio.client import connect
H = Path(__file__).parent; bad = 0
def check(name, ok, info=""):
    global bad; bad += not ok; print(("통과 " if ok else "실패 ") + name, info, flush=True)
async def main():
    tmp = Path(tempfile.mkdtemp()) / "r.json"; tmp.write_text(json.dumps([dict(name=str(n), host=f"127.0.0.1:{9200+n}") for n in range(1, 8)]))
    env = dict(os.environ, PYTHONUNBUFFERED="1")
    ps = [subprocess.Popen([sys.executable, str(H / "fake_robots.py"), "--port", "9201", "--view-port", "8781"], env=env),
          subprocess.Popen([sys.executable, str(H / "fleet.py"), "--robots", str(tmp), "--port", "8780"], env=env)]
    fake, ui = {}, {}
    try:
        await asyncio.sleep(2.5)
        V = await connect("ws://127.0.0.1:8781/ws", max_size=None); U = await connect("ws://127.0.0.1:8780/ws", origin="http://127.0.0.1:8780")
        async def listen(s, d):
            async for t in s: d.update(json.loads(t))
        tasks = [asyncio.create_task(listen(V, fake)), asyncio.create_task(listen(U, ui))]
        R = lambda n: fake["robots"][n - 1]; C = lambda n: ui["robots"][n - 1]; ALL = list(range(1, 8))
        say = lambda **m: U.send(json.dumps(m)); set_ = lambda **m: V.send(json.dumps(m))
        moving = lambda n: any(abs(v) > .001 for v in R(n)["v"])
        async def hold(ids, v, sec, speed=1.):
            end = time.time() + sec
            while time.time() < end: await say(t="move", ids=ids, v=v, speed=speed); await asyncio.sleep(.08)
        async def let_go(): await say(t="move", ids=ALL, v=[0, 0, 0], speed=1)
        await asyncio.sleep(.6)
        check("7대 연결", all(C(n)["connected"] and C(n)["can_move"] for n in ALL))
        try: await connect("ws://127.0.0.1:8780/ws", origin="http://evil.example"); blocked = False
        except Exception: blocked = True
        check("다른 웹사이트의 연결 차단", blocked)
        # 걷기: 선택한 로봇만, 방향과 속도
        a = [(R(n)["x"], R(n)["y"], R(n)["yaw"]) for n in ALL]; await hold([1, 3], [1, 0, 0], 1.5); v = R(1)["v"]
        check("선택한 1, 3번만 걷고 속도 0.20", all(moving(n) == (n in (1, 3)) for n in ALL) and abs(v[0] - .2) < .005, v)
        t = time.time(); await let_go()
        while moving(1) and time.time() - t < 2: await asyncio.sleep(.01)
        check("떼면 멈춤", time.time() - t < .3, f"{time.time()-t:.2f}초"); check("앞으로 간 거리", R(1)["x"] - a[0][0] > .2 and R(2)["x"] == a[1][0], f"{R(1)['x']-a[0][0]:.2f}m")
        await hold([2], [0, 1, 0], .8); v = R(2)["v"]; await let_go(); check("왼쪽 걸음은 왼쪽(+y)", v[1] > .1 and v[0] == 0, v)
        await hold([2], [0, 0, 1], .8); v = R(2)["v"]; await let_go(); check("왼쪽 돌기는 왼쪽(+), 최고 1.0", .95 < v[2] < 1.05, v)
        await hold([2], [0, 0, -1], .8, speed=.25); v = R(2)["v"]; await let_go(); check("느린 속도에서도 제자리 돌기는 0.6", -.65 < v[2] < -.55 and v[0] == 0, v)
        # 방향: 기준을 맞추기 전에는 없음, 맞추면 0도, 오른쪽으로 돌면 커짐
        await asyncio.sleep(.5); before = C(2)["heading"]; await say(t="north", ids=[2]); await asyncio.sleep(.5); h0 = C(2)["heading"]
        check("방향: 기준 전에는 없음, 맞추면 0도", before is None and h0 is not None and min(h0, 360 - h0) < 3 and C(3)["heading"] is None, (before, h0))
        await hold([2], [0, 0, -1], .8); await let_go(); await asyncio.sleep(.5); h1 = C(2)["heading"]
        check("방향: 오른쪽으로 돌면 커짐(+)", h1 is not None and 25 < h1 < 70, h1)
        # 화면 신호가 끊기면 멈춤
        await hold(ALL, [1, 0, 0], .8); go = all(moving(n) for n in ALL); t = time.time()
        while any(moving(n) for n in ALL) and time.time() - t < 3: await asyncio.sleep(.01)
        check("화면 신호가 끊기면 7대 모두 멈춤", go and time.time() - t < .7, f"{time.time()-t:.2f}초")
        # 끄덕임: 한 번에 / 파도타기
        await asyncio.sleep(.5); q0 = {n: len(R(n)["quacks"]) for n in ALL}; low = {n: 0 for n in ALL}
        await say(t="do", name="nod", ids=ALL); t = time.time()
        while time.time() - t < 2.6:
            for n in ALL: low[n] = min(low[n], R(n)["head"])
            await asyncio.sleep(.03)
        q = [R(n)["quacks"][q0[n]:] for n in ALL]
        check("7대 끄덕임: 각자 꽥 3번", all(len(k) == 3 for k in q), [len(k) for k in q]); check("고개 숙임 -0.4 후 제자리", all(l < -.37 for l in low.values()) and all(abs(R(n)["head"]) < .01 for n in ALL), round(min(low.values()), 2))
        check("동시에 시작한 차이", max(k[0] for k in q) - min(k[0] for k in q) < .15, f"{(max(k[0] for k in q)-min(k[0] for k in q))*1000:.0f}ms")
        await say(t="do", name="quack", ids=ALL, wave=True); await asyncio.sleep(3.4); w = [R(n)["quacks"][-1] for n in ALL]; gaps = [b - a for a, b in zip(w, w[1:])]
        check("파도타기 간격 0.35초", all(abs(g - .35) < .1 for g in gaps), [round(g, 2) for g in gaps])
        # 인사: 고개만 숙이고 부리(꽥)는 안 씀. 가짜 로봇에는 SSH가 없으니 소리는 실패로 표시되어야 함
        q0 = len(R(2)["quacks"]); low = beak = other = 0; await say(t="leader", id=2); await say(t="do", name="hello", ids=[2]); await say(t="hello", ids=ALL); t = time.time()
        while time.time() - t < 14 and (time.time() - t < 1 or C(2)["working"]):
            low = min(low, R(2)["head"]); beak = max(beak, R(2)["mouth"]); other = min([other] + [R(n)["head"] for n in ALL if n != 2]); await asyncio.sleep(.03)
        kicked = any(l[1] == "kick_right" and l[0] > R(2)["log"][-1][0] - 15 for l in R(2)["log"])
        check("인사: 끄덕이며 부리 뻐끔(꽥 없음), 이어서 오른발 차기", low < -.37 and beak > .7 and kicked and abs(R(2)["head"]) < .01
              and len(R(2)["quacks"]) == q0 and not C(2)["working"], (round(low, 2), round(beak, 2), kicked))
        check("인사: 기준 오리(2번)만 함, 선택은 무시", other == 0 and not any(C(n)["working"] for n in ALL), other)
        check("인사: 소리 실패를 알려줌", C(2)["message"].startswith("인사함 (소리 안 됨"), C(2)["message"])
        # 양해: 기준 오리만, 화면에 글, 부리 뻐끔(꽥 없음), 앉아서 끝
        q0 = len(R(2)["quacks"]); beak = 0; shown = ""; await say(t="excuse"); t = time.time()
        while time.time() - t < 14 and (time.time() - t < 1 or C(2)["working"]):
            beak = max(beak, R(2)["mouth"]); shown = shown or C(2)["banner"]; await asyncio.sleep(.03)
        check("양해: 글 띄우고 부리 뻐끔, 꽥 없음, 앉아서 끝", "쉬겠" in shown and R(2)["sitting"] and len(R(2)["quacks"]) == q0
              and not any(R(n)["sitting"] for n in ALL if n != 2), (shown, R(2)["sitting"]))
        await say(t="do", name="stand", ids=[2]); await asyncio.sleep(2.2)
        # 끄덕임 중 정지 뒤 걷기가 고개로 가지 않음
        await say(t="do", name="nod", ids=[4]); await asyncio.sleep(.8); await say(t="stop"); await asyncio.sleep(.8); n0 = len(R(4)["quacks"]); await asyncio.sleep(.8)
        check("끄덕임 중 정지: 소리와 고개 멈춤", len(R(4)["quacks"]) == n0 and abs(R(4)["head"]) < .01 and not C(4)["working"])
        await hold([4], [1, 0, 0], .8); ok = moving(4) and abs(R(4)["head"]) < .01; await let_go(); check("그 뒤 걷기 정상", ok, R(4)["v"])
        # 걷는 중 정지
        h = asyncio.create_task(hold(ALL, [1, 0, 0], .8)); await asyncio.sleep(.7); h.cancel(); t = time.time(); await say(t="stop")
        while any(moving(n) for n in ALL) and time.time() - t < 2: await asyncio.sleep(.005)
        check("전체 정지", time.time() - t < .25, f"{time.time()-t:.2f}초"); check("정지 명령이 7대에 도착", all(R(n)["log"][-1][1] == "stop" for n in ALL))
        # 섞인 자세에서 앉기: 이미 앉은 로봇이 일어서면 안 됨
        await asyncio.sleep(.5); await say(t="do", name="sit", ids=[1, 2]); await asyncio.sleep(2.2); await say(t="do", name="sit", ids=ALL); await asyncio.sleep(2.2)
        check("일부가 앉은 상태에서 모두 앉기", all(R(n)["sitting"] for n in ALL), [R(n)["sitting"] for n in ALL])
        await hold(ALL, [1, 0, 0], .5); check("앉은 로봇은 걷기 무시", not any(moving(n) for n in ALL)); await let_go()
        await say(t="do", name="stand", ids=ALL); await asyncio.sleep(2.3); check("모두 일어서기", not any(R(n)["sitting"] for n in ALL))
        await say(t="do", name="rest", ids=ALL); await asyncio.sleep(2.8); check("모두 쉬기: 힘 풀림", not any(R(n)["enabled"] for n in ALL))
        await say(t="do", name="stand", ids=ALL); await asyncio.sleep(1.); check("쉬다가 일어서기", all(C(n)["can_move"] for n in ALL))
        # 커스텀 동작: 가짜 로봇에는 bow.onnx, 춤.onnx만 있다
        await say(t="do", name="custom_1", ids=[1]); await asyncio.sleep(.5); check("커스텀: 빈 단추는 아무것도 안 함", "비어 있음" in C(1)["message"] and not R(1)["skill"], C(1)["message"])
        await say(t="custom", slots=[dict(name="인사 절", file="bow.onnx"), dict(name="", file="춤.onnx"), dict(name="없는 것", file="none.onnx")]); await asyncio.sleep(.4)
        saved = json.loads(tmp.read_text(encoding="utf-8")); check("커스텀: 5칸이 화면과 파일에 저장", len(ui["custom"]) == 5 and saved["custom"] == ui["custom"] and saved["custom"][0] == dict(name="인사 절", file="bow.onnx") and len(saved["robots"]) == 7)
        await say(t="custom", slots=[dict(name="x", file="../a.onnx")]); await asyncio.sleep(.3); await say(t="custom", slots=[dict(name="x", file="a.txt")]); await asyncio.sleep(.3)
        check("커스텀: 잘못된 파일 이름은 저장 안 함", ui["custom"][0]["file"] == "bow.onnx")
        await say(t="do", name="custom_1", ids=[1, 3]); await asyncio.sleep(1.); on = [bool(R(n)["skill"]) for n in ALL]; one = R(1)["skill"]; await hold([1], [1, 0, 0], .5); mid = moving(1); await let_go(); await asyncio.sleep(2.6)
        check("커스텀 1: 선택한 1, 3번만 실행, 도중 걷기 무시, 끝까지 기다림", on == [n in (1, 3) for n in ALL] and not mid and not R(1)["skill"] and C(1)["message"] == "인사 절 끝남", (on, C(1)["message"]))
        await say(t="do", name="custom_2", ids=[2]); await asyncio.sleep(1.); two = R(2)["skill"]; await asyncio.sleep(3.); check("커스텀 2: 한글 파일 이름, 1번과 다른 모델", bool(two) and two != one, C(2)["message"])
        await say(t="do", name="custom_3", ids=[2]); await asyncio.sleep(.8); check("커스텀 3: 로봇에 없는 모델이면 이유 표시", "이 모델이 없음" in C(2)["message"] and C(2)["can_move"], C(2)["message"])
        await say(t="do", name="sit", ids=[2]); await asyncio.sleep(2.2); await say(t="do", name="custom_1", ids=[2]); await asyncio.sleep(.6); check("커스텀: 앉은 로봇은 실행 안 함", not R(2)["skill"] and "서 있는" in C(2)["message"], C(2)["message"])
        await say(t="do", name="stand", ids=[2]); await asyncio.sleep(2.2)
        # 고장: 5번 끊김, 6번 넘어짐, 7번 게임패드. 나머지는 계속
        await set_(number=5, online=False); await set_(number=6, fallen=True); await set_(number=7, gamepad=True); await asyncio.sleep(.6)
        await hold(ALL, [1, 0, 0], .8); m = [moving(n) for n in ALL]; await let_go(); check("고장난 로봇만 빠지고 나머지는 걷기", m == [True] * 4 + [False] * 3, m)
        check("화면 표시", not C(5)["connected"] and C(6)["fallen"] and C(7)["owner"] == "gamepad", C(5)["error"])
        await set_(number=5, online=True); await asyncio.sleep(2.5); check("5번 자동 재연결", C(5)["connected"]); await set_(number=6, fallen=False); await set_(number=7, gamepad=False)
        # 산책: 체크한 3번만, 조종이 없을 때만. 조종하면 하던 산책 동작을 마치고 명령대로
        await say(t="stroll", id=3, on=True); t = time.time(); seen = set()
        while time.time() - t < 8 and not C(3)["strolling"]: await asyncio.sleep(.05)
        check("산책 시작 (체크한 3번)", C(3)["strolling"] and C(3)["stroll"], f"{time.time()-t:.1f}초")
        h = asyncio.create_task(hold([3], [1, 0, 0], 12.)); t = time.time(); ended, again, others = None, False, False
        while not h.done():
            if not C(3)["strolling"] and ended is None: ended = time.time() - t
            if ended is not None and C(3)["strolling"]: again = True
            others |= any(C(n)["strolling"] for n in ALL if n != 3); await asyncio.sleep(.05)
            if ended is not None and time.time() - t > ended + 1.5: h.cancel(); break
        v = R(3)["v"]; await let_go()
        check("조종하면 산책 동작을 마친 뒤 명령대로 (속도 0.20)", ended is not None and not again and abs(v[0] - .2) < .01, (ended, v))
        check("체크 안 한 로봇은 산책 안 함", not others)
        t = time.time(); back = False
        while time.time() - t < 8 and not back: back = C(3)["strolling"]; await asyncio.sleep(.05)
        check("조종이 끝나면 다시 산책", back, f"{time.time()-t:.1f}초")
        await say(t="stroll", id=4, on=True); await asyncio.sleep(.5); await say(t="stop"); await asyncio.sleep(.5)
        check("전체 정지는 산책도 끔", not C(3)["stroll"] and not C(4)["stroll"] and not C(3)["strolling"])
        # 대기: 제자리에서 꽥꽥이나 끄덕만. 산책과 둘 중 하나만 켜진다
        await say(t="wait", id=4, on=True); t = time.time(); kinds, walked = set(), False
        while time.time() - t < 30 and len(kinds) < 4:
            if C(4)["strolling"] and C(4)["message"]: kinds.add(C(4)["message"])
            walked |= any(abs(x) > .001 for x in R(4)["v"][:2]); await asyncio.sleep(.05)
        check("대기는 제자리에서 네 가지 동작만 (앞뒤옆 걸음 없음)", kinds == {"대기: 꽥꽥", "대기: 왼쪽 보기", "대기: 오른쪽 보기", "대기: 좌우로 돌기"} and not walked and not C(4)["stroll"], (kinds, walked))
        await say(t="stroll", id=4, on=True); await asyncio.sleep(.3); a1 = (C(4)["stroll"], C(4)["wait"])
        await say(t="wait", id=4, on=True); await asyncio.sleep(.3); a2 = (C(4)["stroll"], C(4)["wait"])
        check("산책과 대기는 동시에 켜지지 않음", a1 == (True, False) and a2 == (False, True), (a1, a2))
        await say(t="stop"); await asyncio.sleep(.5); check("전체 정지는 대기도 끔", not C(4)["wait"])
        t = time.time()
        while C(4)["working"] and time.time() - t < 8: await asyncio.sleep(.1)
        await set_(number=3, temp=85.); await say(t="stroll", id=3, on=True); t = time.time(); warm = False
        while time.time() - t < 8 and not warm: warm = C(3)["strolling"]; await asyncio.sleep(.05)
        check("서보 90°C 미만(85°C)에서는 산책함", warm and C(3)["stroll"], C(3)["motor_temp_c"])
        await set_(number=3, temp=92.); await asyncio.sleep(1.)
        check("서보 90°C 넘으면 산책만 끔 (쉬기 안 함)", not C(3)["stroll"] and R(3)["enabled"] and not R(3)["sitting"] and C(3)["alert"], C(3)["alert"])
        t = time.time()
        while C(3)["working"] and time.time() - t < 8: await asyncio.sleep(.1)
        await set_(number=3, temp=40.)
        # 기준 방향 맞추기: 모두 같은 쪽에서 0도 기준을 맞춘 뒤 기준(1번)과 2, 4번을 돌려 두고, 맞추기를 누르면 모두 1번 방향으로
        await say(t="north", ids=ALL); await asyncio.sleep(.3); await say(t="leader", id=1)
        await hold([1], [0, 0, -1], 1.); await let_go(); await hold([2], [0, 0, 1], 1.5); await let_go(); await hold([4], [0, 0, -1], 3.); await let_go()
        await asyncio.sleep(.8); target = C(1)["heading"]; before = [C(n)["heading"] for n in ALL]
        await say(t="align"); t = time.time()
        while time.time() - t < 15 and (time.time() - t < 1 or any(C(n)["working"] for n in ALL)): await asyncio.sleep(.1)
        diff = [abs((C(n)["heading"] - target + 180) % 360 - 180) for n in ALL]
        check("기준 오리 방향으로 모두 돌기", ui["leader"] == 1 and max(diff) <= 10 and not any(C(n)["working"] for n in ALL),
              f"기준 {target}°, 전 {before}, 차이 {[round(d) for d in diff]}, {time.time()-t:.1f}초")
        check("기준 오리는 돌지 않음", abs(C(1)["heading"] - target) < 1, [C(n)["message"] for n in ALL])
        # 조종 프로그램이 죽으면 로봇이 스스로 멈춤
        h = asyncio.create_task(hold(ALL, [1, 0, 0], 1.)); await asyncio.sleep(.7); go = sum(moving(n) for n in ALL); h.cancel(); (ps[1].send_signal(signal.SIGSTOP) if hasattr(signal, "SIGSTOP") else ps[1].kill()); t = time.time()
        while any(moving(n) for n in ALL) and time.time() - t < 2: await asyncio.sleep(.005)
        check("연결은 살아 있고 신호만 끊겨도 로봇이 멈춤", go == 7 and time.time() - t < .3, f"{time.time()-t:.2f}초")
        check("로봇이 거부한 형식의 명령 없음", not any(l[1].startswith("BAD") for n in ALL for l in R(n)["log"]))
        for t in tasks: t.cancel()
    finally:
        for p in ps: p.kill()
    print("전체 통과" if not bad else f"실패 {bad}개")
asyncio.run(main())
