"""여러 오리를 한 화면에서 조종하는 프로그램. 화면: http://localhost:8770

사용: python fleet.py [--robots robots.json]
로봇마다 조종 통로(ws://주소:8081/control)에 하나씩 연결하고 초당 25번 신호를 보낸다.
브라우저 신호가 0.3초 끊기면 이 프로그램이 멈추고, 이 프로그램이 끊기면 로봇이 0.15초 뒤 스스로 멈춘다.
"""
import argparse, asyncio, json, logging, math, re, sys, time
from http import HTTPStatus
from pathlib import Path
from urllib.parse import urlsplit
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.datastructures import Headers
from websockets.http11 import Response

logging.getLogger("websockets").setLevel(logging.CRITICAL)  # 브라우저가 미리 열었다 닫는 연결은 오류가 아니다
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "robot"), str(HERE.parent)]  # nod_quack.py는 학습 PC와 깃허브에서 위치가 다르다
import nod_quack as nod

PERIOD, HOLD_TTL, HEAD_SCALE = .04, .3, 2.5
MAX_SPEED, MAX_TURN = .20, 1.     # 이 화면에서 허용하는 최고 속도 (로봇 자체 한계는 0.3 m/s, 1.0 rad/s)
# 회전은 속도 막대를 낮춰도 이 비율 아래로 줄이지 않는다. 실제 로봇은 0.3 rad/s 이하의 제자리 돌기를 받아도
# 제자리걸음만 하고 몸이 돌지 않았다(2026-12-25). 순정 컨트롤러는 최대 1.0 rad/s로 돌린다.
TURN_MIN_SCALE = .6
WAVE = .35
ADDRESS = re.compile(r"[A-Za-z0-9.-]+(:\d{1,5})?")
REASONS = {"控制权已被其他设备占用": "게임패드나 Studio가 조종 중", "请等待连接并松开所有控制后重新操作": "로봇이 아직 준비 안 됨",
           "机器人正在执行动作或尚未准备好": "다른 동작 중이거나 준비 안 됨", "机器人正在休息，请等待休息完成": "쉬는 자세로 가는 중",
           "the policy is not driving": "힘이 풀린 상태", "a skill is already running": "다른 동작 중"}


class Refused(Exception): pass


class Robot:
    def __init__(self, number, name, host):
        self.number, self.name, self.host = number, name, host
        self.socket, self.status, self.controls, self.status_at = None, {}, {}, 0
        self.want, self.want_until, self.job, self.message, self.error = (0, 0, 0), 0, None, "", ""
        self.overlay, self.seq, self.request, self.replies, self.task, self.mode_retry = {}, 0, 0, {}, None, 0
        # "북쪽" 기준일 때의 yaw. 로봇에 지자기 센서가 없어 yaw의 0은 켤 때마다 임의로 정해진다.
        # 그래서 연결이 끊기면(로봇을 다시 켰을 수 있음) 기준을 지운다.
        self.north = None

    # ---- 연결 ----
    async def run(self):
        while True:
            if not self.host: self.error = "주소 없음"; await asyncio.sleep(.5); continue
            try:
                host = self.host if ":" in self.host else self.host + ":8081"
                async with connect(f"ws://{host}/control?client=web", open_timeout=3, ping_interval=1, ping_timeout=3,
                                   max_size=2 ** 22, proxy=None, compression=None) as socket:
                    self.socket, self.error = socket, ""; pulse = asyncio.create_task(self.pulse(socket))
                    try:
                        async for text in socket: self.receive(json.loads(text))
                    finally: pulse.cancel()
                self.error = "연결 끊김"
            except asyncio.CancelledError: raise
            except Exception as e: self.error = "연결 안 됨" if self.socket is None else "연결 끊김"; self.detail = repr(e)
            finally:
                self.socket, self.status, self.controls, self.overlay, self.north = None, {}, {}, {}, None
                self.halt()
                for f in self.replies.values():
                    if not f.done(): f.set_exception(Refused("연결 끊김"))
                self.replies.clear()
            await asyncio.sleep(1)

    def receive(self, m):
        if m.get("controls"): self.controls = m["controls"]
        if m["type"] == "status": self.status, self.status_at = m["status"], time.monotonic()
        f = self.replies.pop(m.get("request_id"), None)
        if f and not f.done(): f.set_result(m)

    async def pulse(self, socket):
        try:
            while True:
                began = time.monotonic(); await self.send_input(socket)
                await asyncio.sleep(max(.005, PERIOD - (time.monotonic() - began)))
        except asyncio.CancelledError: raise
        except Exception: await socket.close()

    async def send_input(self, socket):
        x = dict(left_x=0., left_y=0., right_x=0., right_y=0., left_trigger=0., right_trigger=0.)
        if self.job: x.update(self.overlay)
        elif self.controls.get("mode", "drive") != "drive":
            # 끄덕임 도중에 멈추면 고개 모드가 남는다. 그대로 두면 걷기 신호가 고개로 간다.
            if time.monotonic() > self.mode_retry:
                self.mode_retry = time.monotonic() + .5; self.request += 1
                await socket.send(json.dumps(dict(type="action", name="drive_mode", request_id=self.request)))
        elif time.monotonic() < self.want_until and self.can_move():
            vx, vy, turn = self.want
            top, spin = self.controls.get("linear_speed") or .3, self.controls.get("turn_speed") or 1.
            x.update(left_y=vx / top, left_x=-vy / top, right_x=-turn / spin)
        self.seq += 1
        await socket.send(json.dumps(dict(type="input", seq=self.seq, buttons=[], active=True, mouth_held=False,
                                          **{k: max(-1., min(1., v)) for k, v in x.items()})))

    # ---- 상태 ----
    def can_move(self):
        s = self.status
        return bool(self.socket and s.get("motion_enabled") and s.get("motion_homed") and s.get("sitting") is False
                    and not s.get("fallen") and not s.get("limp") and not s.get("active_skill") and s.get("rest_phase") == "idle"
                    and time.monotonic() - self.status_at < 1)

    def busy(self):
        return bool(self.controls.get("human_busy")) and not self.controls.get("control_owned") and self.controls.get("human_owner") is not None

    def halt(self):
        """걷기와 진행 중인 동작을 이 프로그램 쪽에서 바로 취소."""
        self.want_until = 0; self.overlay = {}
        if self.job: self.job.cancel(); self.job = None

    def yaw(self):
        """IMU 자세에서 yaw(도, 왼쪽으로 돌면 커짐). 크게 기울었거나 값이 없으면 None."""
        q = self.status.get("imu_quat")
        if not q or len(q) != 4 or time.monotonic() - self.status_at > 1: return None
        w, x, y, z = q
        if 1 - 2 * (x * x + y * y) < math.cos(math.radians(45)): return None   # 누워 있으면 방향이 의미 없다
        return math.degrees(math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z)))

    def heading(self):
        """나침반 방향(도, 북 0, 동 90). 북쪽 기준을 맞추지 않았으면 None."""
        yaw = self.yaw()
        return None if yaw is None or self.north is None else round((self.north - yaw) % 360, 1)

    def public(self):
        s = self.status
        return dict(heading=self.heading(), tilted=self.socket is not None and bool(s.get("imu_quat")) and self.yaw() is None,
                    north_set=self.north is not None,number=self.number, name=self.name, host=self.host, connected=self.socket is not None, error=self.error,
                    message=self.message, busy=self.busy(), can_move=self.can_move(), working=self.job is not None,
                    owner=self.controls.get("human_owner"), latency=round(self.socket.latency * 1000) if self.socket else None,
                    **{k: s.get(k) for k in ("battery_volts", "battery_percent", "motor_temp_c", "motor_name", "sitting", "fallen",
                                             "active_skill", "motion_enabled", "rest_phase", "current_velocity")})

    # ---- 명령 ----
    async def act(self, name, timeout=5):
        if not self.socket: raise Refused("연결 안 됨")
        self.request += 1; i = self.request; f = self.replies[i] = asyncio.get_running_loop().create_future()
        try:
            await self.socket.send(json.dumps(dict(type="action", name=name, request_id=i)))
            m = await asyncio.wait_for(f, timeout)
        except asyncio.TimeoutError: raise Refused("응답 없음")
        except Refused: raise
        except asyncio.CancelledError: raise
        except Exception: raise Refused("연결 끊김")
        finally: self.replies.pop(i, None)
        if m["type"] == "error" or m.get("accepted") is False:
            why = m.get("reason") or m.get("message") or "거절"
            raise Refused(REASONS.get(why, why))
        return m

    async def stop(self):
        self.halt()
        if not self.socket: return False
        for _ in range(3):
            try: await self.act("stop", 1); self.message = "정지"; return True
            except Refused as e: self.message = "정지 확인 안 됨: " + str(e)
        return False

    def start(self, name, delay):
        if self.job: self.message = "앞 동작이 아직 안 끝남"; return
        self.want_until = 0; self.message = ""
        self.job = asyncio.create_task(self.perform(name, delay))

    async def perform(self, name, delay):
        me = asyncio.current_task()
        try:
            await asyncio.sleep(delay + .15)   # 걷던 중이면 중립 신호가 먼저 가도록 잠깐 둔다
            await getattr(self, "do_" + name)()
            self.message = "완료"
        except Refused as e: self.message = "안 됨: " + str(e)
        finally:
            if self.job is me: self.overlay = {}; self.job = None

    def need_standing(self):
        if not self.can_move(): raise Refused("서 있는 상태가 아님")

    async def mouth(self, times, seconds):
        began = time.monotonic()
        while (t := time.monotonic() - began) < seconds:
            self.overlay = dict(left_trigger=1. if any(q <= t < q + nod.BEAK for q in times) else 0.); await asyncio.sleep(.02)
        self.overlay = {}

    async def do_quack(self): await self.mouth((0,), .45)

    async def do_nod(self):
        self.need_standing(); await self.act("head_mode")
        try:
            began = time.monotonic()
            while (t := time.monotonic() - began) < nod.DOWN + nod.UP:
                neck, head, beak = nod.pose(t, 1)
                self.overlay = dict(right_y=neck / HEAD_SCALE, left_y=-head / HEAD_SCALE, left_trigger=beak); await asyncio.sleep(.02)
            self.overlay = {}; await asyncio.sleep(.1)
        finally:
            self.overlay = {}
            if self.socket: await asyncio.shield(self.act("drive_mode", 2))

    async def skill(self, name):
        self.need_standing(); await self.act(name)
    async def do_kick_left(self): await self.skill("kick_left")
    async def do_kick_right(self): await self.skill("kick_right")

    async def do_sit(self):
        # 로봇의 명령은 앉기/서기 "전환"이다. 상태를 확실히 알 때만 보낸다.
        if self.status.get("sitting"): return
        self.need_standing(); await self.act("sit_toggle")
    async def do_stand(self):
        s = self.status
        if self.can_move(): return
        if s.get("motion_enabled") and s.get("sitting") is True and s.get("rest_phase") == "idle": await self.act("sit_toggle")
        elif s.get("motion_enabled") is False or s.get("rest_phase") not in (None, "idle"): await self.act("manual_prepare_drive", 15)
        else: raise Refused("상태를 알 수 없음")
    async def do_rest(self):
        if self.status.get("motion_enabled") is False: return
        await self.act("rest")


COMMANDS = ("quack", "nod", "kick_left", "kick_right", "sit", "stand", "rest")


async def main():
    p = argparse.ArgumentParser(); p.add_argument("--robots", default=str(HERE / "robots.json")); p.add_argument("--port", type=int, default=8770)
    a = p.parse_args(); path = Path(a.robots)
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else [dict(name=f"{n}번", host="") for n in range(1, 8)]
    robots = {n: Robot(n, d["name"], d["host"]) for n, d in enumerate(data[:7], 1)}
    for r in robots.values(): r.task = asyncio.create_task(r.run())
    save = lambda: path.write_text(json.dumps([dict(name=r.name, host=r.host) for r in robots.values()], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def http(connection, request):
        # 다른 웹사이트가 몰래 로봇을 움직이지 못하게, 이 화면에서 온 연결만 받는다.
        origin, host = request.headers.get("Origin"), request.headers.get("Host")
        if host not in (f"localhost:{a.port}", f"127.0.0.1:{a.port}"): return connection.respond(HTTPStatus.FORBIDDEN, "forbidden\n")
        if request.path == "/ws":
            return None if origin and urlsplit(origin).netloc == host else connection.respond(HTTPStatus.FORBIDDEN, "forbidden\n")
        if request.path != "/": return connection.respond(HTTPStatus.NOT_FOUND, "not found\n")
        return Response(HTTPStatus.OK, "OK", Headers({"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"}), (HERE / "fleet.html").read_bytes())

    async def session(socket):
        holding = set()
        async def push():
            while True:
                await socket.send(json.dumps(dict(robots=[r.public() for r in robots.values()], max_speed=MAX_SPEED, max_turn=MAX_TURN))); await asyncio.sleep(.2)
        t = asyncio.create_task(push())
        try:
            async for text in socket:
                try:
                    m = json.loads(text); kind = m["t"]
                    chosen = [robots[i] for i in m.get("ids", []) if i in robots]
                    if kind == "stop":
                        await asyncio.gather(*(r.stop() for r in robots.values()))
                    elif kind == "move":
                        v = [max(-1., min(1., float(k))) for k in m["v"]]; scale = max(0., min(1., float(m["speed"])))
                        for r in chosen:
                            holding.add(r); r.want = (v[0] * MAX_SPEED * scale, v[1] * MAX_SPEED * scale, v[2] * MAX_TURN * max(scale, TURN_MIN_SCALE))
                            r.want_until = time.monotonic() + HOLD_TTL if any(v) else 0
                    elif kind == "north":
                        for r in chosen:
                            yaw = r.yaw()
                            if yaw is None: r.message = "방향을 읽을 수 없음 (연결이나 자세 확인)"
                            else: r.north, r.message = yaw, "지금 방향을 북쪽으로 맞춤"
                    elif kind == "do" and m["name"] in COMMANDS:
                        for n, r in enumerate(chosen): r.start(m["name"], WAVE * n if m.get("wave") else 0)
                    elif kind == "edit":
                        r = robots[m["id"]]; name, host = str(m["name"]).strip()[:20], str(m["host"]).strip()
                        if host and not ADDRESS.fullmatch(host): r.message = "주소 형식이 잘못됨"; continue
                        r.name = name or f"{r.number}번"
                        if host != r.host:
                            r.host = host; r.task.cancel(); await asyncio.gather(r.task, return_exceptions=True); r.task = asyncio.create_task(r.run())
                        save()
                except (KeyError, TypeError, ValueError) as e: print("잘못된 화면 명령:", repr(e), flush=True)
        except Exception: pass
        finally:
            t.cancel()
            for r in holding: r.want_until = 0
    async with serve(session, "127.0.0.1", a.port, process_request=http, ping_interval=2, ping_timeout=4):
        print(f"통합 조종 화면 http://localhost:{a.port}  로봇 {len(robots)}대", flush=True)
        await asyncio.Future()

if __name__ == "__main__": asyncio.run(main())
