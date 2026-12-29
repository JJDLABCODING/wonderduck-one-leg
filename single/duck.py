"""오리 한 마리를 조종하는 프로그램. 화면: http://localhost:8790

사용: python duck.py [--settings duck.json]
로봇의 세 통로를 쓴다: 조종 ws://주소:8081/control, 카메라 신호 ws://주소:8443, 모델 관리 http://주소:8090(Studio).
조종 규칙과 안전 장치는 여러 대용 프로그램(../fleet/fleet.py)의 Robot을 그대로 쓴다.
"""
import argparse, asyncio, errno, hashlib, json, re, sys, time, urllib.error, urllib.request, uuid
from http import HTTPStatus
from pathlib import Path
from urllib.parse import quote, urlsplit
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.datastructures import Headers
from websockets.http11 import Response

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "fleet"))
import fleet
from fleet import Refused, custom_id

FROZEN = fleet.FROZEN
RES = Path(getattr(sys, "_MEIPASS", HERE)) if FROZEN else HERE   # 화면과 모델
HOME = Path(sys.executable).resolve().parent if FROZEN else HERE  # 설정 파일
MAX_MODEL = 32 * 1024 * 1024
HOT = 70            # 서보가 이 온도(°C) 이상이면 추가 동작을 시작하지 않는다
HEAD_REACH = .4     # 고개 모드에서 스틱을 끝까지 밀었을 때의 값
# 추가 동작 표시: 파일 이름(확장자 제외) -> (이름, 주의점, 실행 전에 한 번 더 물을지)
LABELS = {
    "forward_roll": ("앞구르기", "푹신한 매트, 앞으로 0.5m", False),
    "moonwalk": ("문워크", "매끈한 바닥, 뒤로 1m", False),
    "moonwalk_3s": ("문워크 3초", "매끈한 바닥, 뒤로 1m", False),
    "run": ("달리기", "앞으로 3m 이상 비우기", False),
    "cartwheel": ("옆돌기", "두꺼운 매트. 머리 충격이 큽니다", True),
    "breakdance": ("브레이크 댄스", "두꺼운 매트. 고장 위험이 큽니다", True),
    "front_flip": ("공중제비", "두꺼운 매트. 고장 위험이 가장 큽니다", True),
}
READY = ("forward_roll", "moonwalk_3s", "breakdance")   # 프로그램에 들어 있는 모델 (models/)
KNOWN = {custom_id(k + ".onnx"): k for k in LABELS}
# Studio로 올린 모델은 항상 3초, 명령 0으로 실행된다(로봇 코드 custom_skill). 그 조건에서 안 되는 모델은 막는다.
INSTALLER = "이 모델은 실행 시간이나 명령을 따로 정해야 해서 여기서 넣으면 실패합니다. tricks 폴더의 설치 프로그램으로 넣으면 드롭박스에 나옵니다."
BLOCKED = {
    "a2fcf7e52ca00b244320631856ddfbfb2ac61e26a91c4127cf6da3b041ce3004": "한 발 서기는 명령을 따로 줘야 해서 여기서 넣으면 발을 들지 않습니다.",
    "c080a7494380262ae2cf63be665dffadf680791714325097028fb56b98ca9b47": "이 문워크는 그대로 넣으면 제자리에 섭니다. 대신 \"문워크 3초\"를 넣으세요.",
    "fe0c8c99c4e66525c72adf5b1d9fb12d26d4c2b76f7b4620afea08728b2d2b38": INSTALLER,
    "0ef6d91b9981672b1e5937ffa3f83c3e686a27c549c8b7be5b20dc81abe53872": INSTALLER,
    "cc5628124815bd24ac47dfbd890cd2f96cea62459e03b5c32c2d6f1a7fe31035": INSTALLER,
}


# Studio의 중국어 답 가운데 자주 나올 것
STUDIO_SAYS = {"该自定义模型未登记在模型管理中": "설치 프로그램으로 넣은 동작이라 여기서 뺄 수 없음 (tricks_install.py remove를 쓰세요)",
               "停用策略后才能删除自定义模型": "먼저 쉬기를 눌러 힘을 푸세요", "模型已变化": "그사이 모델이 바뀜. 새로 고침 뒤 다시 하세요",
               "已有模型更新正在进行": "다른 모델 작업이 진행 중", "另一项模型更新正在进行": "다른 모델 작업이 진행 중",
               "舵机维护或标定正在进行": "서보 점검이나 보정이 진행 중", "当前控制服务不支持自定义模型": "이 로봇 버전은 추가 모델을 지원하지 않음",
               "请重启服务后再操作": "앞의 모델 작업 결과를 알 수 없음. 로봇을 다시 켠 뒤 하세요",
               "请求大小无效": "요청 크기가 잘못됨"}


class Studio:
    """로봇의 WonderDuck Studio(8090)에 모델 목록, 넣기, 빼기를 부탁한다."""
    def __init__(self, host, port):
        self.base, self.client, self.token = f"http://{host.split(':')[0]}:{port}", "duck-" + uuid.uuid4().hex, None

    def ask(self, path, data=None, kind="application/json", timeout=15, **headers):
        headers = {"X-Console-Client": self.client, "X-Studio-Workspace": "models", **headers}
        if self.token: headers["X-Console-Token"] = self.token
        if data is not None: headers["Content-Type"] = kind
        try:
            with fleet.NO_PROXY.open(urllib.request.Request(self.base + path, data=data, headers=headers), timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            try: why = json.loads(e.read()).get("error")
            except (ValueError, AttributeError): why = None
            why = next((ko for zh, ko in STUDIO_SAYS.items() if zh in str(why)), why)
            raise Refused(f"로봇의 Studio가 거절함 ({e.code}): {why or '이유 없음'}")
        except TimeoutError: raise Refused("로봇의 Studio가 제때 답하지 않음. 목록을 새로 고쳐 결과를 확인하세요")
        except (OSError, ValueError) as e: raise Refused(f"로봇의 Studio(8090)에 접속 안 됨: {getattr(e, 'reason', e)}")

    def open(self):
        self.token = None; self.token = self.ask("/api/info").get("token")
        if not self.token: raise Refused("로봇의 Studio가 접속 번호를 주지 않음")

    def models(self):
        self.open(); m = self.ask("/api/models")
        if not m.get("supports_custom_models"): raise Refused("이 로봇 버전은 추가 모델을 지원하지 않음")
        return [dict(id=x["id"], file=x.get("original_name") or x.get("name") or "", sha256=x["sha256"])
                for x in m["models"] if x.get("loaded") and x["id"].startswith("custom_")]

    def insert(self, name, data):
        """새 Studio: 파일을 대기 목록에 올리고(stage) 바로 적용(apply-pending)한다. 옛 Studio(stage가 없음)는 import 한 번."""
        self.open(); digest = hashlib.sha256(data).hexdigest()
        try: staged = self.ask(f"/api/models/stage?slot=custom&name={quote(name, safe='')}", data, "application/octet-stream", 180)
        except Refused as e:
            if "(404)" not in str(e) and "(405)" not in str(e): raise
            return self.ask(f"/api/models/import?slot={custom_id(name)}&name={quote(name, safe='')}", data, "application/octet-stream", 180,
                            **{"X-Model-SHA256": digest})
        slot = (staged.get("model") or {}).get("id")
        if staged.get("status") != "staged" or not re.fullmatch(r"custom_[0-9a-f]{32}", str(slot)): raise Refused("로봇의 Studio가 이상한 답을 줌. 목록을 새로 고쳐 확인하세요")
        # 대기 목록에 적힌 sha256으로 적용을 부탁한다(그사이 다른 파일로 바뀌었으면 Studio가 거절한다)
        pending = self.ask("/api/models").get("pending")
        sha = next((p.get("sha256") for p in pending if isinstance(p, dict) and p.get("id") == slot), None) if isinstance(pending, list) else None
        try:
            done = self.ask("/api/models/apply-pending", json.dumps(dict(pending={slot: sha or digest})).encode(), timeout=180)
            item = next((i for i in done.get("items") or [] if i.get("id") == slot), None)
            if not item: raise Refused("로봇의 Studio가 적용 결과를 주지 않음. 목록을 새로 고쳐 확인하세요")
            if item.get("status") == "failed": raise Refused("적용 실패: " + str(item.get("error") or item.get("message") or "이유 없음"))
        except Refused:
            try: self.ask("/api/models/discard-pending", json.dumps(dict(slot=slot, sha256=sha or digest)).encode())   # 대기 목록에 남기지 않는다
            except Refused: pass
            raise
        return done

    def delete(self, slot, sha256):
        self.open(); self.ask("/api/models/delete", json.dumps(dict(slot=slot, sha256=sha256)).encode(), timeout=180)


def check_model(name, data):
    """로봇에 보내기 전에 걸러낸다. 자세한 검사(입력 크기, 관절 순서)는 로봇이 다시 한다."""
    if not name.lower().endswith(".onnx") or re.search(r'[/\\\x00-\x1f]', name) or len(name.encode()) > 255: raise Refused(".onnx 파일만 넣을 수 있음")
    if not 1000 < len(data) <= MAX_MODEL: raise Refused("파일 크기가 모델 같지 않음")
    if why := BLOCKED.get(hashlib.sha256(data).hexdigest()): raise Refused(why)


class Duck(fleet.Robot):
    def __init__(self, settings):
        super().__init__(1, "오리", settings["host"])
        self.settings, self.head_on, self.look, self.look_until = settings, False, (0., 0.), 0
        self.models, self.models_note, self.working_on, self.trick, self.read_error = [], "", "", None, None
        self.paused = False   # 화면에서 "연결 끊기"를 눌렀음

    def studio(self):
        if not self.host: raise Refused("로봇 주소를 먼저 넣으세요")
        return Studio(self.host, self.settings["studio_port"])

    async def send_input(self, socket):
        if self.job or not self.head_on: return await super().send_input(socket)
        x = dict(left_x=0., left_y=0., right_x=0., right_y=0., left_trigger=0., right_trigger=0.)
        if self.controls.get("mode") != "head":
            if time.monotonic() > self.mode_retry and self.can_move():
                self.mode_retry = time.monotonic() + .5; self.request += 1
                await socket.send(json.dumps(dict(type="action", name="head_mode", request_id=self.request)))
        elif time.monotonic() < self.look_until and self.can_move():
            # 스틱을 위로 밀면 부리가 위로: 머리 값은 left_y의 반대 방향이다
            x.update(right_x=self.look[0] * HEAD_REACH, left_y=-self.look[1] * HEAD_REACH)
        self.seq += 1
        await socket.send(json.dumps(dict(type="input", seq=self.seq, buttons=[], active=True, mouth_held=False, **x)))

    def halt(self):
        super().halt(); self.look_until = 0

    async def do_ground_pick(self):
        await self.skill("ground_pick"); await self.wait_skill()

    async def do_trick(self):
        name = self.label(self.trick)[0]; self.need_standing()
        t = self.status.get("motor_temp_c")
        if t is not None and t >= HOT: raise Refused(f"서보가 {round(t)}°C로 뜨거움. {HOT}°C 아래로 식힌 뒤 하세요")
        if self.controls.get("mode", "drive") != "drive": await self.act("drive_mode")
        self.message = f"{name} 실행 중"; await self.act("custom_model", model_id=self.trick); await self.wait_skill()
        return f"{name} 끝남"

    async def relax(self):
        """긴급: 하던 것을 버리고 관절 힘을 푼다. 서 있으면 주저앉는다."""
        self.halt(); self.head_on = False
        for _ in range(3):
            try: await self.act("relax", 1); self.message = "힘을 풀었음"; return
            except Refused as e: self.message = "힘 풀기 안 됨: " + str(e)

    # ---- 추가 동작 ----
    def label(self, slot):
        file = next((m["file"] for m in self.models if m["id"] == slot), "")
        key = KNOWN.get(slot) or re.sub(r"\.onnx$", "", file, flags=re.I)
        return LABELS.get(key) or (key if key and not key.startswith("custom_") else f"이름 모름 ({slot[7:13]})", "", False)

    def tricks(self):
        """드롭박스에 나올 동작(custom_...): Studio에 불러 둔 모델과 조종 통로의 skills를 합친다.
        실제 로봇(robotd 0.1.6)은 Studio로 넣은 모델을 조종 통로의 skills에 적지 않으므로 skills만 보면 비어 있다."""
        if not self.socket: return []
        slots = dict.fromkeys([m["id"] for m in self.models] + [s for s in self.status.get("skills") or [] if s.startswith("custom_")])
        return [dict(id=s, name=n, note=note, risky=risky) for s in slots for n, note, risky in [self.label(s)]]

    async def refresh(self):
        """이름 목록을 다시 읽는다. 성공하면 앞서 읽기에 실패했다는 글만 지운다(넣기 결과 글은 둔다)."""
        try:
            self.models = await asyncio.to_thread(self.studio().models)
            if self.models_note == self.read_error: self.models_note = ""
            self.read_error = None
        except Refused as e: self.models_note = self.read_error = str(e)

    async def change(self, text, work):
        """모델 넣기/빼기. 로봇이 힘을 뺀 상태에서만 한다(서 있으면 Studio가 앉혔다가 다시 일으키기 때문)."""
        if self.working_on: self.models_note = "앞의 작업이 아직 안 끝남"; return
        if not self.socket or self.status.get("motion_enabled") is not False or self.status.get("rest_phase") == "resting":
            self.models_note = "먼저 \"쉬기\"를 눌러 로봇을 앉히고 힘을 풀어 주세요"; return
        self.working_on = text
        try: await asyncio.to_thread(work); await self.refresh(); self.models_note = text + " 끝남" + (f" (목록은 못 읽음: {self.read_error})" if self.read_error else "")
        except Refused as e: why = str(e); await self.refresh(); self.models_note = f"{text} 안 됨: {why}"
        finally: self.working_on = ""

    async def insert(self, name, data):
        try: check_model(name, data); studio = self.studio()
        except Refused as e: self.models_note = f"{name}: {e}"; return
        await self.change(f"{name} 넣기", lambda: studio.insert(name, data))

    async def remove(self, slot):
        m = next((m for m in self.models if m["id"] == slot), None)
        if m: await self.change(f"{self.label(slot)[0]} 빼기", lambda: self.studio().delete(slot, m["sha256"]))

    async def watch(self):
        """로봇에 연결되거나 불러 둔 동작이 바뀌면 이름 목록을 다시 읽는다."""
        before = None
        while True:
            await asyncio.sleep(.5)
            now = (self.host, tuple(sorted(s for s in self.status.get("skills") or [] if s.startswith("custom_")))) if self.socket and self.status else None
            if now and now != before and not self.working_on: await self.refresh()
            before = now

    def public(self):
        return dict(super().public(), head_on=self.head_on, tricks=self.tricks(), models_note=self.models_note, working_on=self.working_on,
                    models=[dict(id=m["id"], file=m["file"], name=self.label(m["id"])[0]) for m in self.models], paused=self.paused,
                    head_ready=self.controls.get("mode") == "head")


COMMANDS = ("quack", "nod", "kick_left", "kick_right", "ground_pick", "sit", "stand", "rest")


def load(path):
    s = dict(port=8790, host="", camera_port=8443, studio_port=8090)
    if path.exists():
        d = json.loads(path.read_text(encoding="utf-8-sig"))   # 메모장이 붙이는 BOM도 읽는다
        if not isinstance(d, dict): raise ValueError("중괄호로 시작해야 함")
        s.update({k: type(s[k])(d[k]) for k in s if k in d})
    if s["host"] and not fleet.ADDRESS.fullmatch(s["host"]): raise ValueError("로봇 주소 형식이 잘못됨")
    return s


async def main():
    p = argparse.ArgumentParser(); p.add_argument("--settings", default=str(HOME / "duck.json")); p.add_argument("--port", type=int); p.add_argument("--no-browser", action="store_true")
    a = p.parse_args(); path = Path(a.settings); settings = load(path); duck = Duck(settings); port = wanted = a.port or settings["port"]
    duck.task = asyncio.create_task(duck.run()); keep = {asyncio.create_task(duck.watch())}
    def later(work): t = asyncio.create_task(work); keep.add(t); t.add_done_callback(keep.discard)

    def http(connection, request):
        # 다른 웹사이트가 몰래 로봇을 움직이거나 카메라를 보지 못하게, 이 화면에서 온 연결만 받는다.
        origin, host = request.headers.get("Origin"), request.headers.get("Host")
        if host not in (f"localhost:{port}", f"127.0.0.1:{port}"): return connection.respond(HTTPStatus.FORBIDDEN, "forbidden\n")
        if request.path in ("/ws", "/camera"):
            return None if origin and urlsplit(origin).netloc == host else connection.respond(HTTPStatus.FORBIDDEN, "forbidden\n")
        if request.path != "/": return connection.respond(HTTPStatus.NOT_FOUND, "not found\n")
        return Response(HTTPStatus.OK, "OK", Headers({"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"}), (RES / "duck.html").read_bytes())

    async def camera(browser):
        """카메라 연결 신호만 중계한다. 영상은 로봇에서 브라우저로 바로 온다(WebRTC)."""
        if not duck.host: return
        try:
            async with connect(f"ws://{duck.host.split(':')[0]}:{settings['camera_port']}/", open_timeout=4, proxy=None, max_size=2 ** 22) as robot:
                async def pump(a, b):
                    async for text in a: await b.send(text)
                jobs = [asyncio.create_task(pump(browser, robot)), asyncio.create_task(pump(robot, browser))]
                try: await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    for j in jobs: j.cancel()
                    await asyncio.gather(*jobs, return_exceptions=True)
        except Exception: pass   # 화면이 다시 연결을 시도한다

    async def handle(m):
        kind = m["t"]
        if kind == "stop": duck.head_on = False; await duck.stop()
        elif kind == "relax": await duck.relax()
        elif kind == "move":
            x, y, turn = (max(-1., min(1., float(k))) for k in m["v"]); scale = max(0., min(1., float(m["speed"])))
            on = bool(x or y or turn); until = time.monotonic() + fleet.HOLD_TTL if on else 0
            if duck.head_on: duck.look, duck.look_until = (turn, y), until; duck.want_until = 0; return
            # 화면의 스틱은 오른쪽이 +, 로봇은 왼쪽이 +. 느린 제자리 돌기는 실제 로봇이 돌지 않아 0.6부터 시작한다.
            spin = fleet.MAX_TURN * (fleet.TURN_MIN_SCALE + (1 - fleet.TURN_MIN_SCALE) * abs(turn) * scale) if turn else 0
            duck.want = (y * fleet.MAX_SPEED * scale, -x * fleet.MAX_SPEED * scale, -spin if turn > 0 else spin); duck.want_until = until
        elif kind == "head": duck.head_on = bool(m["on"]); duck.want_until = duck.look_until = 0; duck.mode_retry = 0
        elif kind == "do" and m["name"] in COMMANDS: duck.head_on = False; duck.start(m["name"], 0)
        elif kind == "trick" and any(t["id"] == m["id"] for t in duck.tricks()):
            if duck.job: duck.message = "앞 동작이 아직 안 끝남"; return
            duck.head_on, duck.trick = False, m["id"]; duck.start("trick", 0)
        elif kind == "ready" and m["name"] in READY: later(duck.insert(m["name"] + ".onnx", (RES / "models" / (m["name"] + ".onnx")).read_bytes()))
        elif kind == "remove": later(duck.remove(str(m["id"])))
        elif kind == "refresh": later(duck.refresh())
        elif kind == "link":
            if duck.working_on: duck.message = "모델 작업이 끝난 뒤 하세요"; return
            if not m["on"] and not duck.paused:
                # 걷던 것을 멈추게 한 뒤 끊는다. 로봇은 그 자리에서 서 있거나 앉아 있는 그대로 둔다.
                duck.head_on = False; await duck.stop()
                duck.task.cancel(); await asyncio.gather(duck.task, return_exceptions=True)
                duck.paused, duck.error, duck.message = True, "연결 끊음", "연결을 끊었습니다"
            elif m["on"] and duck.paused and duck.host:
                duck.paused, duck.message = False, ""; duck.task = asyncio.create_task(duck.run())
        elif kind == "host":
            host = str(m["host"]).strip()
            if host and not fleet.ADDRESS.fullmatch(host): duck.message = "주소 형식이 잘못됨"; return
            if duck.working_on: duck.message = "모델 작업이 끝난 뒤 바꾸세요"; return
            settings["host"] = host; path.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            if host != duck.host or duck.paused:
                duck.task.cancel(); await asyncio.gather(duck.task, return_exceptions=True)
                duck.host, duck.models, duck.models_note, duck.message, duck.head_on, duck.paused = host, [], "", "", False, False
                duck.task = asyncio.create_task(duck.run())

    async def screen(socket):
        name = None; moved = False
        async def push():
            while True:
                await socket.send(json.dumps(dict(duck=duck.public(), max_speed=fleet.MAX_SPEED, hot=HOT,
                                                  ready=[dict(key=k, name=LABELS[k][0], note=LABELS[k][1]) for k in READY]))); await asyncio.sleep(.2)
        pusher = asyncio.create_task(push())
        try:
            async for text in socket:
                try:
                    if isinstance(text, bytes):   # 바로 앞에서 알려 준 이름의 모델 파일
                        if name: later(duck.insert(name, text)); name = None
                        continue
                    m = json.loads(text)
                    if m["t"] == "file": name = str(m["name"])
                    else: moved |= m["t"] == "move"; await handle(m)
                except (KeyError, TypeError, ValueError) as e: print("잘못된 화면 명령:", repr(e), flush=True)
        except Exception: pass
        finally:
            pusher.cancel()
            if moved: duck.want_until = duck.look_until = 0

    async def session(socket): await (camera if socket.request.path == "/camera" else screen)(socket)

    for port in range(wanted, wanted + fleet.PORT_TRIES):
        try: server = await serve(session, "127.0.0.1", port, process_request=http, ping_interval=2, ping_timeout=4, max_size=MAX_MODEL + 1024); break
        except OSError as e:
            if e.errno not in (errno.EADDRINUSE, 10048): raise
    else: raise OSError(f"{wanted}~{wanted + fleet.PORT_TRIES - 1}번 포트가 모두 사용 중")
    async with server:
        if port != wanted: print(f"{wanted}번 포트가 사용 중이라 {port}번으로 켰습니다. 같은 프로그램이 이미 켜져 있는지 확인하세요.", flush=True)
        print(f"오리 조종 화면 http://localhost:{port}", flush=True)
        if FROZEN: print("이 창을 닫거나 Ctrl+C를 누르면 꺼집니다.", flush=True)
        if FROZEN and not a.no_browser:
            import webbrowser; webbrowser.open(f"http://localhost:{port}")
        await asyncio.Future()

if __name__ == "__main__":
    if FROZEN:   # 윈도우 콘솔에서 한글이 깨지지 않게
        try: import ctypes; ctypes.windll.kernel32.SetConsoleOutputCP(65001)
        except Exception: pass
        for f in (sys.stdout, sys.stderr):
            try: f.reconfigure(encoding="utf-8")
            except Exception: pass
    try: asyncio.run(main())
    except KeyboardInterrupt: pass
    except (OSError, ValueError) as e:
        print("시작하지 못함:", ("duck.json 형식이 잘못됨: " if isinstance(e, ValueError) else "") + str(e))
        if FROZEN:
            try: input("Enter를 누르면 닫힙니다.")
            except EOFError: pass
