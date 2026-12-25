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
        # 방향: 기준을 맞추기 전에는 없음, 맞추면 북 0도, 오른쪽으로 돌면 동쪽으로
        await asyncio.sleep(.5); before = C(2)["heading"]; await say(t="north", ids=[2]); await asyncio.sleep(.5); h0 = C(2)["heading"]
        check("방향: 기준 전에는 없음, 맞추면 북(0도)", before is None and h0 is not None and min(h0, 360 - h0) < 3 and C(3)["heading"] is None, (before, h0))
        await hold([2], [0, 0, -1], .8); await let_go(); await asyncio.sleep(.5); h1 = C(2)["heading"]
        check("방향: 오른쪽으로 돌면 동쪽(+)", h1 is not None and 25 < h1 < 70, h1)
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
        # 고장: 5번 끊김, 6번 넘어짐, 7번 게임패드. 나머지는 계속
        await set_(number=5, online=False); await set_(number=6, fallen=True); await set_(number=7, gamepad=True); await asyncio.sleep(.6)
        await hold(ALL, [1, 0, 0], .8); m = [moving(n) for n in ALL]; await let_go(); check("고장난 로봇만 빠지고 나머지는 걷기", m == [True] * 4 + [False] * 3, m)
        check("화면 표시", not C(5)["connected"] and C(6)["fallen"] and C(7)["owner"] == "gamepad", C(5)["error"])
        await set_(number=5, online=True); await asyncio.sleep(2.5); check("5번 자동 재연결", C(5)["connected"]); await set_(number=6, fallen=False); await set_(number=7, gamepad=False)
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
