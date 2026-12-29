"""여러 오리를 한 화면에서 조종하는 프로그램. 화면: http://localhost:8770

사용: python fleet.py [--robots robots.json]
로봇마다 조종 통로(ws://주소:8081/control)에 하나씩 연결하고 초당 25번 신호를 보낸다.
브라우저 신호가 0.3초 끊기면 이 프로그램이 멈추고, 이 프로그램이 끊기면 로봇이 0.15초 뒤 스스로 멈춘다.
"""
import argparse, asyncio, errno, functools, hashlib, json, logging, math, random, re, sys, time, urllib.error, urllib.request
from http import HTTPStatus
from pathlib import Path
from urllib.parse import urlsplit
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.datastructures import Headers
from websockets.http11 import Response

logging.getLogger("websockets").setLevel(logging.CRITICAL)  # 브라우저가 미리 열었다 닫는 연결은 오류가 아니다
HERE = Path(__file__).resolve().parent
# 윈도우 실행 파일(PyInstaller)로 묶였을 때: 화면과 소리는 묶음 안(RES), 로봇 주소 파일은 exe 옆(HOME)에 둔다.
FROZEN = getattr(sys, "frozen", False)
RES = Path(getattr(sys, "_MEIPASS", HERE)) if FROZEN else HERE
HOME = Path(sys.executable).resolve().parent if FROZEN else HERE
SOUNDS = RES / "sounds" if FROZEN else HERE.parent / "sounds"
sys.path[:0] = [str(HERE.parent / "robot"), str(HERE.parent)]  # nod_quack.py는 학습 PC와 깃허브에서 위치가 다르다
import nod_quack as nod

PERIOD, HOLD_TTL, HEAD_SCALE = .04, .3, 2.5
PORT_TRIES = 10   # 조종 화면 포트가 사용 중이면 다음 포트를 이만큼까지 시도
# 머리 내리기: 고개 모드의 목 스틱 값. 실제 로봇에서 +0.3은 고개를 들었다(2026-12-27). 작은 값(0.1)은 움직임이 보이지 않았다.
HEAD_DOWN = .3
# 대기의 고개 돌리기: 고개 모드의 오른쪽 스틱 가로축 값(+가 오른쪽이라고 가정, 실제 로봇 확인 전), 돌리는 시간, 바라보는 시간(초)
HEAD_YAW, LOOK_MOVE, LOOK_HOLD = .4, .5, 1.
MAX_SPEED, MAX_TURN = .20, 1.     # 이 화면에서 허용하는 최고 속도 (로봇 자체 한계는 0.3 m/s, 1.0 rad/s)
# 회전은 속도 막대를 낮춰도 이 비율 아래로 줄이지 않는다. 실제 로봇은 0.3 rad/s 이하의 제자리 돌기를 받아도
# 제자리걸음만 하고 몸이 돌지 않았다(2026-12-25). 순정 컨트롤러는 최대 1.0 rad/s로 돌린다.
TURN_MIN_SCALE = .6
WAVE = .35
# 산책 모드: 체크한 로봇은 화면에서 조종이 STROLL_IDLE초 없으면 아래 동작을 무작위로 하나씩 한다.
STROLL_IDLE, STROLL_GAP = 3., (1., 3.)       # 조종이 끊긴 뒤 기다리는 시간, 산책 동작 사이 쉬는 시간(초)
STROLL_SPEED, STROLL_TURN = .12, .8          # 산책 걸음 속도(m/s), 제자리 돌기 속도(rad/s)
STROLL_HOT = 90                              # 서보가 이 온도(°C) 이상이면 산책을 끈다 (90 미만에서만 산책)
STROLL = {"s_forward": "산책: 앞으로", "s_back": "산책: 뒤로", "s_turn": "산책: 제자리 돌기",
          "s_pick": "산책: 물건 집기", "s_head": "산책: 머리 내리기", "s_quack": "산책: 꽥꽥"}
# 대기 모드: 산책과 같은 규칙으로, 걷지 않고 제자리에서 아래 동작만 한다. 산책과 동시에 켤 수 없다.
WAIT = {"w_quack": "대기: 꽥꽥", "w_left": "대기: 왼쪽 보기", "w_right": "대기: 오른쪽 보기", "w_spin": "대기: 좌우로 돌기"}
# 기준 방향 맞추기: 제자리에서 돌다가 차이가 ALIGN_TOL도 안이면 멈추고, ALIGN_SETTLE초 뒤 다시 재서 확인한다.
# 0.6 rad/s 아래로는 실제 로봇이 돌지 않았으므로 느린 회전도 0.6으로 한다.
ALIGN_TOL, ALIGN_FAST, ALIGN_SLOW, ALIGN_SETTLE, ALIGN_TIME = 8., .8, .6, 1., 20.
# 인사: 소리 파일을 로봇 웹 조종 프로그램의 /voice-message로 보낸다. 로봇이 스피커 앰프를 켜고 틀어 준다.
# (SSH로 aplay를 직접 부르면 앰프가 꺼져 있어 소리가 안 났다, 2026-12-25)
HELLO = SOUNDS / "guide_voice.mp3"   # 사용자가 올린 녹음. 로봇이 ffmpeg로 풀어서 튼다
EXCUSE = SOUNDS / "rest_voice.mp3"   # 양해를 구하고 쉬겠다는 녹음
EXCUSE_TEXT = "잠시 쉬겠습니다. 양해 부탁드려요."      # 이 녹음을 틀 때 화면에 띄우는 글
# 커스텀 동작: Studio의 사용자 모델로 올린 .onnx를 실행한다. 로봇은 모델을 파일 이름으로 만든 번호(custom_...)로 구분한다.
CUSTOM = 5
NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))
ADDRESS = re.compile(r"[A-Za-z0-9.-]+(:\d{1,5})?")
REASONS = {"控制权已被其他设备占用": "게임패드나 Studio가 조종 중", "请等待连接并松开所有控制后重新操作": "로봇이 아직 준비 안 됨",
           "机器人正在执行动作或尚未准备好": "다른 동작 중이거나 준비 안 됨", "机器人正在休息，请等待休息完成": "쉬는 자세로 가는 중",
           "the policy is not driving": "힘이 풀린 상태", "stand up before starting this skill": "서 있는 상태가 아님", "自定义模型无效": "모델 번호가 잘못됨", "a skill is already running": "다른 동작 중"}


class Refused(Exception): pass


def custom_id(file):
    """Studio가 사용자 모델에 붙이는 번호와 같은 계산(wonderduck_studio의 model_management.py)."""
    return "custom_" + hashlib.sha256(file.encode("utf-8")).hexdigest()[:32]


def custom_slots(rows):
    """화면이나 robots.json에서 온 커스텀 동작 목록을 확인해 항상 CUSTOM칸으로 만든다. 잘못된 파일 이름은 ValueError."""
    slots = []
    for row in (list(rows or []) + [{}] * CUSTOM)[:CUSTOM]:
        name, file = str(row.get("name") or "").strip()[:20], str(row.get("file") or "").strip()
        if file and (not file.lower().endswith(".onnx") or re.search(r'[/\\\x00-\x1f]', file) or len(file.encode("utf-8")) > 255):
            raise ValueError(f"커스텀 동작의 파일 이름이 잘못됨: {file}")
        slots.append(dict(name=name, file=file))
    return slots


class Robot:
    def __init__(self, number, name, host):
        self.number, self.name, self.host = number, name, host
        self.socket, self.status, self.controls, self.status_at = None, {}, {}, 0
        self.want, self.want_until, self.job, self.message, self.error = (0, 0, 0), 0, None, "", ""
        self.overlay, self.seq, self.request, self.replies, self.task, self.mode_retry = {}, 0, 0, {}, None, 0
        # 0° 기준일 때의 yaw. 로봇에 지자기 센서가 없어 yaw의 0은 켤 때마다 임의로 정해진다.
        # 그래서 연결이 끊기면(로봇을 다시 켰을 수 있음) 기준을 지운다.
        self.north = None
        self.custom_request = None   # 답을 기다리는 커스텀 명령의 번호
        # 산책: stroll=체크 여부, strolling=지금 하는 산책 동작, pending=산책 동작 뒤에 할 화면 명령
        self.stroll, self.strolling, self.pending, self.alert = False, None, None, ""
        self.wait = False   # 대기: 산책과 둘 중 하나만 켜진다
        self.last_cmd, self.next_stroll, self.last_stroll = 0, 0, None
        self.banner, self.banner_until = "", 0   # 화면 위에 크게 띄울 글
        self.align_target = None   # 맞출 나침반 방향(도)

    custom = custom_slots([])   # 커스텀 단추 1~5의 이름과 모델 파일 이름. 모든 로봇이 같이 쓴다.
    viewers = 0   # 열려 있는 화면 수. 화면이 하나도 없으면 아무도 안 보고 있으니 산책하지 않는다.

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
        key = m.get("request_id")
        # 형식을 모르는 명령은 번호 없이 거절이 온다(커스텀 동작이 없는 옛 버전). 기다리던 커스텀 명령의 답으로 본다.
        if m["type"] == "error" and key is None and str(m.get("message", "")).startswith("invalid control message"): key = self.custom_request
        f = self.replies.pop(key, None)
        if f and not f.done(): f.set_result(m)

    async def pulse(self, socket):
        try:
            while True:
                began = time.monotonic(); await self.send_input(socket)
                await asyncio.sleep(max(.005, PERIOD - (time.monotonic() - began)))
        except asyncio.CancelledError: raise
        except Exception: await socket.close()

    async def send_input(self, socket):
        x = dict(left_x=0., left_y=0., right_x=0., right_y=0., left_trigger=0., right_trigger=0.); quiet = False
        if self.job: x.update(self.overlay); quiet = bool(x.pop("quiet", False))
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
                                          # mouth_cancel: 부리만 열고 꽥 소리는 내지 않는다(webpadd control.rs를 읽고 판단)
                                          **(dict(mouth_cancel=True) if quiet else {}),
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
        self.want_until = 0; self.overlay = {}; self.pending = self.strolling = None
        if self.job: self.job.cancel(); self.job = None

    def yaw(self):
        """IMU 자세에서 yaw(도, 왼쪽으로 돌면 커짐). 크게 기울었거나 값이 없으면 None."""
        q = self.status.get("imu_quat")
        if not q or len(q) != 4 or time.monotonic() - self.status_at > 1: return None
        w, x, y, z = q
        if 1 - 2 * (x * x + y * y) < math.cos(math.radians(45)): return None   # 누워 있으면 방향이 의미 없다
        return math.degrees(math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z)))

    def heading(self):
        """방향(도, 0~360, 오른쪽으로 돌면 커짐). 0° 기준을 맞추지 않았으면 None."""
        yaw = self.yaw()
        return None if yaw is None or self.north is None else round((self.north - yaw) % 360, 1)

    def public(self):
        s = self.status
        return dict(heading=self.heading(), tilted=self.socket is not None and bool(s.get("imu_quat")) and self.yaw() is None,
                    north_set=self.north is not None, banner=self.banner if time.monotonic() < self.banner_until else "", stroll=self.stroll, wait=self.wait, strolling=self.strolling is not None, alert=self.alert,
                    number=self.number, name=self.name, host=self.host, connected=self.socket is not None, error=self.error,
                    message=self.message, busy=self.busy(), can_move=self.can_move(), working=self.job is not None,
                    owner=self.controls.get("human_owner"), latency=round(self.socket.latency * 1000) if self.socket else None,
                    **{k: s.get(k) for k in ("battery_volts", "battery_percent", "motor_temp_c", "motor_name", "sitting", "fallen",
                                             "active_skill", "motion_enabled", "rest_phase", "current_velocity")})

    # ---- 명령 ----
    async def act(self, name, timeout=5, **extra):
        if not self.socket: raise Refused("연결 안 됨")
        self.request += 1; i = self.request; f = self.replies[i] = asyncio.get_running_loop().create_future()
        if name == "custom_model": self.custom_request = i
        try:
            await self.socket.send(json.dumps(dict(type="action", name=name, request_id=i, **extra)))
            m = await asyncio.wait_for(f, timeout)
        except asyncio.TimeoutError: raise Refused("응답 없음")
        except Refused: raise
        except asyncio.CancelledError: raise
        except Exception: raise Refused("연결 끊김")
        finally: self.replies.pop(i, None)
        if m["type"] == "error" or m.get("accepted") is False:
            why = m.get("reason") or m.get("message") or "거절"
            if why.startswith("no skill named"): why = "로봇에 이 모델이 없음 (Studio에서 올렸는지, 파일 이름이 같은지 확인)"
            elif name == "custom_model" and why.startswith("invalid control message"): why = "이 로봇 버전은 커스텀 동작을 지원하지 않음"
            raise Refused(REASONS.get(why, why))
        return m

    async def stop(self):
        self.halt()
        if not self.socket: return False
        for _ in range(3):
            try: await self.act("stop", 1); self.message = "정지"; return True
            except Refused as e: self.message = "정지 확인 안 됨: " + str(e)
        return False

    def start(self, name, delay, stroll=False):
        if self.job:
            # 산책 동작 중에 온 화면 명령은 버리지 않고, 그 동작이 끝난 뒤 실행한다.
            if self.strolling and not stroll: self.pending, self.message = (name, delay), ("대기" if self.wait else "산책") + " 동작이 끝나면 실행"
            else: self.message = "앞 동작이 아직 안 끝남"
            return
        self.want_until = 0; self.message = {**STROLL, **WAIT}[name] if stroll else ""; self.strolling = name if stroll else None
        self.job = asyncio.create_task(self.perform(name, delay))

    async def perform(self, name, delay):
        me = asyncio.current_task()
        try:
            await asyncio.sleep(delay + .15)   # 걷던 중이면 중립 신호가 먼저 가도록 잠깐 둔다
            note = await getattr(self, "do_" + name)()
            self.message = "" if self.strolling else note or "완료"
        except Refused as e: self.message = (("대기 " if self.strolling in WAIT else "산책 ") if self.strolling else "") + "안 됨: " + str(e)
        finally:
            if self.job is me:
                self.overlay = {}; self.job = self.strolling = None
                self.next_stroll = time.monotonic() + random.uniform(*STROLL_GAP)
                if self.pending: (n, d), self.pending = self.pending, None; self.start(n, d)

    async def wander(self):
        """산책 모드. 체크돼 있고, 서 있고, 화면 조종이 잠시 없을 때만 무작위 동작을 하나씩 시작한다."""
        while True:
            await asyncio.sleep(.2)
            if not (self.stroll or self.wait): continue
            t = self.status.get("motor_temp_c")
            if t is not None and t >= STROLL_HOT:
                # 산책만 끈다. 앉거나 힘을 풀지는 않는다(사용자 요청). 하던 산책 동작은 마친다.
                kind = "산책" if self.stroll else "대기"
                self.stroll = self.wait = False; self.alert = f"{round(t)}°C까지 올라 {kind}을 끔"
                continue
            now = time.monotonic()
            if (self.job or Robot.viewers == 0 or not self.can_move() or self.busy() or now - self.last_cmd < STROLL_IDLE
                    or now < self.next_stroll or self.controls.get("mode", "drive") != "drive"): continue
            self.last_stroll = random.choice([n for n in (STROLL if self.stroll else WAIT) if n != self.last_stroll])
            self.start(self.last_stroll, 0, stroll=True)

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

    async def do_custom(self, slot):
        entry = self.custom[slot]; name = entry["name"] or f"커스텀 {slot + 1}"
        if not entry["file"]: raise Refused(f"커스텀 {slot + 1}번이 비어 있음")
        self.need_standing(); self.message = f"{name} 실행 중"
        await self.act("custom_model", model_id=custom_id(entry["file"])); await self.wait_skill()
        return f"{name} 끝남"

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

    async def do_align(self):
        """제자리에서 돌아 align_target 방향을 본다. 나침반 방향은 오른쪽으로 돌면 커진다."""
        self.need_standing(); self.message = "방향 맞추는 중"
        if self.controls.get("mode", "drive") != "drive": await self.act("drive_mode")
        spin, end = self.controls.get("turn_speed") or 1., time.monotonic() + ALIGN_TIME
        error = lambda h: (self.align_target - h + 180) % 360 - 180
        try:
            while True:
                h = self.heading()
                if h is None: raise Refused("방향을 읽을 수 없음")
                e = error(h)
                if abs(e) <= ALIGN_TOL:
                    self.overlay = {}; await asyncio.sleep(ALIGN_SETTLE)   # 멈춘 뒤에도 조금 더 돌 수 있어 다시 잰다
                    h = self.heading()
                    if h is not None and abs(error(h)) <= ALIGN_TOL: return f"방향 맞춤 (차이 {abs(round(error(h)))}°)"
                    continue
                if time.monotonic() > end: raise Refused(f"시간 초과, 남은 차이 {abs(round(e))}°")
                if not self.can_move(): raise Refused("서 있는 상태가 아님")
                rate = ALIGN_FAST if abs(e) > 30 else ALIGN_SLOW
                self.overlay = dict(right_x=(rate if e > 0 else -rate) / spin); await asyncio.sleep(.04)
        finally: self.overlay = {}

    async def say(self, sound):
        """소리 파일을 로봇 스피커로 튼다(재생이 끝날 때 답이 온다). 실패하면 이유를 돌려준다."""
        host = self.host if ":" in self.host else self.host + ":8081"
        def post():
            q = urllib.request.Request(f"http://{host}/voice-message", data=sound.read_bytes(), method="POST",
                                       headers={"Content-Type": "audio/mpeg" if sound.suffix == ".mp3" else "audio/wav"})
            try:
                with NO_PROXY.open(q, timeout=20) as r: return None if r.status < 300 else f"응답 {r.status}"
            except urllib.error.HTTPError as e: return "스피커가 다른 소리 재생 중" if e.code == 409 else f"응답 {e.code}"
            except OSError: return "접속 안 됨"
        return await asyncio.to_thread(post)

    async def wait_skill(self, limit=15):
        """로봇은 동작 시작을 받아들이면 바로 답한다. 동작이 끝날 때까지(active_skill이 사라질 때까지) 기다린다."""
        began = time.monotonic()
        while time.monotonic() - began < limit:
            await asyncio.sleep(.1)
            if time.monotonic() - began > .8 and not self.status.get("active_skill"): return

    async def do_hello(self):
        """인사: 녹음(HELLO)을 틀면서 고개를 두 번 끄덕이고(부리는 소리 없이 뻐끔), 이어서 오른발 차기.
        소리는 보낸 뒤 1.5초쯤 지나 나오고 6초쯤 이어진다(실측: 보내고 끝날 때까지 7.5초). 소리가 안 나도 동작은 한다."""
        self.need_standing()
        voice = asyncio.create_task(self.say(HELLO))
        try:
            await self.act("head_mode")
            try:
                began, talk = time.monotonic(), 1.3
                while (t := time.monotonic() - began) < 2 * (nod.DOWN + nod.UP):
                    neck, head, _ = nod.pose(t, 2)
                    beak = .8 * abs(math.sin(math.pi * 3 * (t - talk))) if t >= talk else 0.
                    self.overlay = dict(right_y=neck / HEAD_SCALE, left_y=-head / HEAD_SCALE, left_trigger=beak, quiet=True)
                    await asyncio.sleep(.02)
                self.overlay = {}; await asyncio.sleep(.1)
            finally:
                self.overlay = {}
                if self.socket: await asyncio.shield(self.act("drive_mode", 2))
            await asyncio.sleep(.4)   # 고개 모드에서 걷기 모드로 돌아갈 시간
            self.need_standing(); await self.act("kick_right"); await self.wait_skill()
            why = await voice
        finally: voice.cancel()
        return "인사함" if why is None else f"인사함 (소리 안 됨: {why})"

    async def do_excuse(self):
        """양해: 녹음(EXCUSE)을 틀고 화면에 글을 띄운 채 부리를 소리 없이 뻐끔거린 뒤, 앉아서 마무리."""
        self.need_standing()
        self.banner, self.banner_until = EXCUSE_TEXT, time.monotonic() + 15
        voice = asyncio.create_task(self.say(EXCUSE))
        try:
            began, talk = time.monotonic(), 1.3   # 소리는 보낸 뒤 1.3초쯤 지나 나온다
            while not voice.done() and (t := time.monotonic() - began) < 15:
                self.overlay = dict(left_trigger=.8 * abs(math.sin(math.pi * 3 * (t - talk))) if t >= talk else 0., quiet=True)
                await asyncio.sleep(.02)
            self.overlay = {}; why = await voice
        finally: voice.cancel(); self.overlay = {}
        self.banner_until = time.monotonic() + 3   # 앉는 동안 조금 더 보여 준다
        await asyncio.sleep(.3); await self.do_sit(); await self.wait_skill()
        return "양해 구하고 앉음" if why is None else f"앉음 (소리 안 됨: {why})"

    # ---- 산책 동작 ----
    async def drive_for(self, vx, turn, seconds):
        self.need_standing()
        if self.controls.get("mode", "drive") != "drive": await self.act("drive_mode")
        top, spin = self.controls.get("linear_speed") or .3, self.controls.get("turn_speed") or 1.
        self.overlay = dict(left_y=vx / top, right_x=-turn / spin); end = time.monotonic() + seconds
        while time.monotonic() < end:
            if not self.can_move(): self.overlay = {}; raise Refused("서 있는 상태가 아님")
            await asyncio.sleep(.05)
        self.overlay = {}; await asyncio.sleep(.4)   # 완전히 멈춘 뒤 끝낸다
    async def do_s_forward(self): await self.drive_for(STROLL_SPEED, 0, 2.)
    async def do_s_back(self): await self.drive_for(-STROLL_SPEED, 0, 1.5)
    async def do_s_turn(self): await self.drive_for(0, random.choice((-1, 1)) * STROLL_TURN, 3.)
    async def do_s_quack(self): await self.mouth((0, .5), .9)
    async def do_w_quack(self): await self.mouth((0, .5), .9)

    async def look(self, side):
        """대기: 몸은 그대로 두고 고개만 돌려(side -1 왼쪽, +1 오른쪽) LOOK_HOLD초 본 뒤 정면으로."""
        self.need_standing(); await self.act("head_mode")
        try:
            began, total = time.monotonic(), 2 * LOOK_MOVE + LOOK_HOLD
            while (t := time.monotonic() - began) < total:
                bend = nod.smooth(t / LOOK_MOVE) if t < LOOK_MOVE + LOOK_HOLD else 1 - nod.smooth((t - LOOK_MOVE - LOOK_HOLD) / LOOK_MOVE)
                self.overlay = dict(right_x=side * HEAD_YAW * bend); await asyncio.sleep(.02)
            self.overlay = {}; await asyncio.sleep(.1)
        finally:
            self.overlay = {}
            if self.socket: await asyncio.shield(self.act("drive_mode", 2))
    async def do_w_left(self): await self.look(-1)
    async def do_w_right(self): await self.look(1)
    async def do_w_spin(self):   # 제자리에서 왼쪽으로 3초, 오른쪽으로 3초 (yaw는 왼쪽이 +)
        await self.drive_for(0, STROLL_TURN, 3.); await self.drive_for(0, -STROLL_TURN, 3.)

    async def do_s_pick(self):
        self.need_standing(); await self.act("ground_pick"); await self.wait_skill()

    async def do_s_head(self):
        self.need_standing(); await self.act("head_mode")
        try:
            began, down, hold, up = time.monotonic(), nod.DOWN, 1.5, nod.UP
            while (t := time.monotonic() - began) < down + hold + up:
                bend = nod.smooth(t / down) if t < down + hold else 1 - nod.smooth((t - down - hold) / up)
                self.overlay = dict(right_y=-HEAD_DOWN * bend); await asyncio.sleep(.02)
            self.overlay = {}; await asyncio.sleep(.1)
        finally:
            self.overlay = {}
            if self.socket: await asyncio.shield(self.act("drive_mode", 2))


for _k in range(CUSTOM): setattr(Robot, f"do_custom_{_k + 1}", functools.partialmethod(Robot.do_custom, _k))
COMMANDS = ("quack", "nod", "kick_left", "kick_right", "sit", "stand", "rest", *(f"custom_{k + 1}" for k in range(CUSTOM)))


async def main():
    p = argparse.ArgumentParser(); p.add_argument("--robots", default=str(HOME / "robots.json")); p.add_argument("--port", type=int, help="robots.json의 port보다 우선 (없으면 8770)"); p.add_argument("--no-browser", action="store_true")
    a = p.parse_args(); path = Path(a.robots)
    # exe 옆에 robots.json이 없으면 exe에 함께 묶은 robots.json으로 시작한다(바꾸면 exe 옆에 저장).
    start = path if path.exists() or not FROZEN else RES / "robots.json"
    # utf-8-sig: 메모장이 붙이는 BOM도 읽는다
    data = json.loads(start.read_text(encoding="utf-8-sig")) if start.exists() else [dict(name=f"{n}번", host="") for n in range(1, 8)]
    # robots.json: {"port": 조종 화면 포트, "robots": [...]}. 예전 형식(로봇 목록만)도 읽는다.
    if isinstance(data, dict): Robot.custom = custom_slots(data.get("custom"))
    if isinstance(data, dict): port, data = data.get("port", 8770), data.get("robots", [])
    else: port = 8770
    if a.port is None: a.port = int(port)
    robots = {n: Robot(n, d["name"], d["host"]) for n, d in enumerate(data[:7], 1)}
    for r in robots.values(): r.task = asyncio.create_task(r.run()); r.walker = asyncio.create_task(r.wander())
    leader = [None]   # 기준 오리 번호. 모든 화면이 같이 쓴다.
    def save():   # 포트는 json에 적힌 값(시작 포트)을 그대로 둔다. 사용 중이라 바꿔 켠 포트는 적지 않는다.
        rows = ",\n".join("    " + json.dumps(dict(name=r.name, host=r.host), ensure_ascii=False) for r in robots.values())
        custom = ",\n".join("    " + json.dumps(c, ensure_ascii=False) for c in Robot.custom)
        path.write_text(f'{{\n  "port": {port},\n  "robots": [\n{rows}\n  ],\n  "custom": [\n{custom}\n  ]\n}}\n', encoding="utf-8")

    def http(connection, request):
        # 다른 웹사이트가 몰래 로봇을 움직이지 못하게, 이 화면에서 온 연결만 받는다.
        origin, host = request.headers.get("Origin"), request.headers.get("Host")
        if host not in (f"localhost:{a.port}", f"127.0.0.1:{a.port}"): return connection.respond(HTTPStatus.FORBIDDEN, "forbidden\n")
        if request.path == "/ws":
            return None if origin and urlsplit(origin).netloc == host else connection.respond(HTTPStatus.FORBIDDEN, "forbidden\n")
        if request.path != "/": return connection.respond(HTTPStatus.NOT_FOUND, "not found\n")
        return Response(HTTPStatus.OK, "OK", Headers({"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"}), (RES / "fleet.html").read_bytes())

    async def session(socket):
        holding = set(); Robot.viewers += 1
        async def push():
            while True:
                await socket.send(json.dumps(dict(robots=[r.public() for r in robots.values()], max_speed=MAX_SPEED, max_turn=MAX_TURN, leader=leader[0], custom=Robot.custom))); await asyncio.sleep(.2)
        t = asyncio.create_task(push())
        try:
            async for text in socket:
                try:
                    m = json.loads(text); kind = m["t"]
                    chosen = [robots[i] for i in m.get("ids", []) if i in robots]
                    if kind == "stop":
                        for r in robots.values(): r.stroll = r.wait = False   # 전체 정지는 산책과 대기도 모두 끈다
                        await asyncio.gather(*(r.stop() for r in robots.values()))
                    elif kind == "move":
                        v = [max(-1., min(1., float(k))) for k in m["v"]]; scale = max(0., min(1., float(m["speed"])))
                        for r in chosen:
                            holding.add(r); r.want = (v[0] * MAX_SPEED * scale, v[1] * MAX_SPEED * scale, v[2] * MAX_TURN * max(scale, TURN_MIN_SCALE))
                            r.want_until = time.monotonic() + HOLD_TTL if any(v) else 0
                            if any(v): r.last_cmd = time.monotonic()
                    elif kind == "leader":
                        leader[0] = m["id"] if m["id"] in robots else None
                    elif kind == "align":
                        L = robots.get(leader[0]); target = L.heading() if L else None
                        if target is None:
                            if L: L.message = "기준 오리의 방향을 읽을 수 없음 (0° 기준 확인)"
                            continue
                        for r in robots.values():
                            if r is L or not r.socket: continue
                            if r.heading() is None: r.message = "0° 기준을 먼저 맞추세요"; continue
                            r.align_target, r.last_cmd = target, time.monotonic(); r.start("align", 0)
                        L.message = f"기준 방향 {round(target)}°"
                    elif kind in ("stroll", "wait"):   # 산책과 대기는 둘 중 하나만 켠다
                        r = robots[m["id"]]; on = bool(m["on"])
                        if kind == "stroll": r.stroll = on; r.wait = r.wait and not on
                        else: r.wait = on; r.stroll = r.stroll and not on
                        if on: r.alert = ""; r.next_stroll = time.monotonic() + 1; r.last_stroll = None
                    elif kind == "north":
                        for r in chosen:
                            yaw = r.yaw()
                            if yaw is None: r.message = "방향을 읽을 수 없음 (연결이나 자세 확인)"
                            else: r.north, r.message = yaw, "지금 방향을 0°로 맞춤"
                    elif kind in ("hello", "excuse"):   # 인사와 양해는 기준 오리 한 마리만 한다
                        L = robots.get(leader[0])
                        if L: L.last_cmd = time.monotonic(); L.start(kind, 0)
                    elif kind == "do" and (m["name"] in COMMANDS or m["name"] in STROLL):
                        for n, r in enumerate(chosen): r.last_cmd = time.monotonic(); r.start(m["name"], WAVE * n if m.get("wave") else 0)
                    elif kind == "custom":
                        Robot.custom = custom_slots(m["slots"]); save()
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
            t.cancel(); Robot.viewers -= 1
            for r in holding: r.want_until = 0
    # 포트가 이미 쓰이고 있으면 다음 포트로: --port부터 PORT_TRIES개(기본 8770~8779)를 차례로 시도한다.
    wanted = a.port
    for a.port in range(wanted, wanted + PORT_TRIES):
        try: server = await serve(session, "127.0.0.1", a.port, process_request=http, ping_interval=2, ping_timeout=4); break
        except OSError as e:
            if e.errno not in (errno.EADDRINUSE, 10048): raise
    else: raise OSError(f"{wanted}~{wanted + PORT_TRIES - 1}번 포트가 모두 사용 중")
    async with server:
        if a.port != wanted: print(f"{wanted}번 포트가 사용 중이라 {a.port}번으로 켰습니다. 다른 조종 프로그램이 이미 켜져 있다면 로봇 조종이 겹칠 수 있습니다.", flush=True)
        print(f"통합 조종 화면 http://localhost:{a.port}  로봇 {len(robots)}대", flush=True)
        if FROZEN: print("이 창을 닫거나 Ctrl+C를 누르면 꺼집니다. 로봇 주소는 화면의 \"설정\"에서 넣으세요.", flush=True)
        if FROZEN and not a.no_browser:   # exe로 켰으면 조종 화면을 바로 띄운다. 이 창을 닫으면 프로그램이 꺼진다.
            import webbrowser; webbrowser.open(f"http://localhost:{a.port}")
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
    except (OSError, ValueError) as e:   # 포트를 못 쓰거나 robots.json이 잘못됐을 때: 창이 바로 닫히지 않게 알려 준다
        print("시작하지 못함:", ("robots.json 형식이 잘못됨: " if isinstance(e, ValueError) else "") + str(e))
        if FROZEN:
            try: input("Enter를 누르면 닫힙니다.")
            except EOFError: pass
