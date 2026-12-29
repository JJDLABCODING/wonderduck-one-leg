"""가짜 로봇 여러 대. 실제 로봇의 조종 통로(webpadd, ws://주소:8081/control)를 흉내 낸다.
규칙은 공개 코드 wonderduck_studio/webpadd(control.rs, browser_session.rs, commands.rs)를 읽고 옮겼다.
실제 로봇의 균형, 와이파이 품질, 소리는 흉내 내지 않는다.

사용: python fake_robots.py [--count 7]   로봇은 127.0.0.1:9101부터, 구경 화면은 http://localhost:8771
"""
import argparse, asyncio, hashlib, json, logging, math, random, time
from http import HTTPStatus
from pathlib import Path
from websockets.asyncio.server import serve
from websockets.datastructures import Headers
from websockets.http11 import Response

INPUT_TTL, IDLE_RELEASE = .150, .250
# 가짜 로봇은 소리 받기(POST /voice-message)를 흉내 내지 않는다. 그 요청을 거절할 때 나는 오류 출력을 숨긴다.
logging.getLogger("websockets").setLevel(logging.CRITICAL)
AXES = ("left_x", "left_y", "right_x", "right_y")
FIELDS = {"type", "seq", *AXES, "head_stick", "left_trigger", "right_trigger", "mouth_auto", "mouth_cancel",
          "mouth_held", "wing_flap", "wing_flap_duration_ms", "buttons", "active"}
MODES = {"drive_mode": "drive", "head_mode": "head", "head_drive_mode": "head_drive", "body_pose_mode": "body_pose"}
SKILLS = {"sit_toggle": 1.5, "kick_left": 1.8, "kick_right": 1.8, "ground_pick": 4.5}
# 이 이름으로 올린 사용자 모델만 있다고 본다. 번호 계산은 Studio와 같다. 실행 시간 3초는 로봇 코드(custom_skill)의 고정값.
CUSTOM = {"custom_" + hashlib.sha256(n.encode()).hexdigest()[:32] for n in ("bow.onnx", "춤.onnx")}
KNOWN = {*MODES, *SKILLS, "custom_model", "init", "prepare_drive", "manual_prepare_drive", "rest", "relax", "stop", "home",
         "enable_policy", "disable_policy", "center_head"}


class Peer:
    def __init__(self, socket):
        self.socket, self.input, self.at, self.neutral, self.mode, self.seq = socket, None, None, False, "drive", -1

    def fresh(self, now):
        return self.at is not None and now - self.at <= INPUT_TTL


def is_neutral(m):
    return not m["buttons"] and m["left_trigger"] < .05 and m["right_trigger"] < .05 and all(abs(m[a]) < .05 for a in AXES)


class Robot:
    def __init__(self, number):
        self.number, self.peers, self.owner, self.idle_since, self.gamepad = number, set(), None, None, False
        self.x, self.y, self.yaw = 0., (number - 1) * -.6, 0.
        self.v = [0., 0., 0.]; self.neck = self.head = self.mouth = 0.; self.pressed = False
        self.sitting, self.enabled, self.fallen, self.skill, self.skill_end, self.resting = False, True, False, None, 0, False
        self.battery, self.temp = 7.9 - .05 * number, 32. + number
        self.quacks, self.log, self.online, self.delay, self.t0 = [], [], True, .003 * number, time.monotonic()

    def note(self, what):
        self.log.append([round(time.monotonic(), 3), what]); del self.log[:-300]

    def release(self):
        self.owner = self.idle_since = None; self.v = [0., 0., 0.]; self.mouth = 0.

    def status(self):
        s = dict(robotd_connected=True, wing_flap_enabled=False, skills=list(SKILLS), sitting=self.sitting,
                 healthy=True, battery_volts=round(self.battery, 2), battery_percent=round((self.battery - 6.6) / 1.8 * 100),
                 motor_name="right_knee", motor_id=23, motor_temp_c=round(self.temp, 1), cpu_temp_c=47., robot_mode="walk",
                 policy="stand", rest_phase="resting" if self.resting else ("idle" if self.enabled else "rested"),
                 motion_enabled=self.enabled, motion_homed=self.enabled, power_status_sequence=0, fallen=self.fallen,
                 limp=False, current_velocity=self.v, loop_hz=50.,
                 # 실제 로봇처럼 켤 때 임의의 방향을 0으로 본다. 번호마다 다르게 둔다.
                 imu_quat=[math.cos((self.yaw + self.number) / 2), 0., 0., math.sin((self.yaw + self.number) / 2)])
        if self.skill: s["active_skill"] = self.skill
        return s

    def controls(self, peer):
        now = time.monotonic(); mine = self.owner is peer
        return dict(mode=peer.mode, linear_speed=.3, turn_speed=1., linear_speed_max=.3, turn_speed_max=1.,
                    armed=mine or (peer.neutral and peer.fresh(now)), human_connected=True, control_owned=mine,
                    human_owner="gamepad" if self.gamepad else ("web" if self.owner else None),
                    control_owner="gamepad" if self.gamepad else ("web" if self.owner else None),
                    human_busy=self.gamepad or (self.owner is not None and not mine))

    def claim(self, peer):
        now = time.monotonic()
        if self.gamepad or (self.owner and self.owner is not peer): return "控制权已被其他设备占用"
        if not (peer.neutral and peer.fresh(now)): return "请等待连接并松开所有控制后重新操作"
        if self.owner is None: self.owner, self.idle_since = peer, now
        return None

    async def action(self, peer, m):
        name = m["name"]; self.note(name)
        def answer(reason=None):
            return dict(type="action_result", name=name, accepted=reason is None, reason=reason, request_id=m.get("request_id"))
        if name == "stop":
            self.release(); self.neck = self.head = 0.
            for p in self.peers: p.neutral = False
            return answer()
        if reason := self.claim(peer): return answer(reason)
        if name in MODES:
            peer.mode = MODES[name]
            if name == "drive_mode": self.neck = self.head = 0.
            return dict(type="controls", controls=self.controls(peer), request_id=m.get("request_id"))
        if name in ("init", "prepare_drive", "manual_prepare_drive", "enable_policy"):
            if self.resting: return answer("机器人正在休息，请等待休息完成")
            self.enabled, self.sitting = True, False
        elif name == "rest":
            self.resting = True; self.skill, self.skill_end = None, time.monotonic() + 2
        elif name == "relax":
            self.enabled, self.sitting = False, True
        elif name == "custom_model":
            model = m.get("model_id")
            if model not in CUSTOM: return answer(f'no skill named "{model}"; this robot has kick_left')
            if not self.enabled or self.fallen or self.resting: return answer("the policy is not driving")
            if self.sitting: return answer("stand up before starting this skill")
            if self.skill: return answer("a skill is already running")
            self.note(model); self.skill, self.skill_end = model, time.monotonic() + 3.
        elif name in SKILLS:
            if not self.enabled or self.fallen or self.resting: return answer("the policy is not driving")
            if self.skill: return answer("a skill is already running")
            if self.sitting and name != "sit_toggle": return answer("sitting")
            self.skill, self.skill_end = name, time.monotonic() + SKILLS[name]
        return answer()

    def tick(self, dt):
        now = time.monotonic(); p = self.owner; i = p.input if p and p.fresh(now) else None
        if p and i is None: self.release()
        if p and i and is_neutral(i):
            self.idle_since = self.idle_since or now
            if now - self.idle_since >= IDLE_RELEASE and not self.skill: self.owner = self.idle_since = None
        elif p: self.idle_since = None
        if self.skill and now >= self.skill_end:
            if self.skill == "sit_toggle": self.sitting = not self.sitting
            self.skill = None
        if self.resting and now >= self.skill_end: self.resting, self.sitting, self.enabled = False, True, False
        ok = self.enabled and not self.sitting and not self.fallen and not self.skill and not self.resting
        self.v = [0., 0., 0.]
        if i:
            if p.mode == "drive" and ok: self.v = [.3 * i["left_y"], -.3 * i["left_x"], -i["right_x"]]
            if p.mode == "head" and ok: self.neck, self.head = 2.5 * i["right_y"], -2.5 * i["left_y"]
            self.mouth = max(i["left_trigger"], i["right_trigger"])
            if i.get("mouth_cancel"): self.pressed = self.mouth >= .03   # 실제처럼: 소리 없이 부리만
            elif self.mouth >= .05 and not self.pressed:
                self.pressed = True; self.quacks.append(round(now, 3)); del self.quacks[:-60]; self.note("quack")
            if self.mouth < .03: self.pressed = False
        c, s = math.cos(self.yaw), math.sin(self.yaw); vx, vy, w = self.v
        self.x += (vx * c - vy * s) * dt; self.y += (vx * s + vy * c) * dt; self.yaw += w * dt
        self.temp += dt * (.15 if ok else -.4 if not self.enabled else 0); self.temp = min(95., max(28., self.temp))

    async def handle(self, socket):
        if not self.online or not socket.request.path.startswith("/control"): await socket.close(); return
        peer = Peer(socket); self.peers.add(peer)
        async def push():
            last = None
            while True:
                await socket.send(json.dumps(dict(type="status", status=self.status())))
                c = self.controls(peer)
                if c != last: await socket.send(json.dumps(dict(type="controls", controls=c))); last = c
                await asyncio.sleep(.1)
        await socket.send(json.dumps(dict(type="lease", vision_token="x", controls=self.controls(peer))))
        pusher = asyncio.create_task(push())
        try:
            async for text in socket:
                await asyncio.sleep(self.delay * random.random()); m = json.loads(text); now = time.monotonic()
                if m.get("type") == "input":
                    if set(m) - FIELDS or not {"seq", *AXES, "left_trigger", "right_trigger", "buttons", "active"} <= set(m) \
                            or not all(-1 <= m[a] <= 1 for a in AXES) or not all(0 <= m[a] <= 1 for a in ("left_trigger", "right_trigger")):
                        self.note("BAD " + text[:200]); await socket.send(json.dumps(dict(type="error", message="invalid control message"))); continue
                    if m["seq"] <= peer.seq: continue
                    peer.seq = m["seq"]
                    if not m["active"] or not peer.fresh(now): peer.neutral = False
                    peer.at, peer.input = (now if m["active"] else None), m
                    if is_neutral(m): peer.neutral = m["active"]
                    elif peer.neutral and self.owner is None: self.claim(peer)
                elif m.get("type") == "action" and not set(m) - {"type", "name", "request_id", "model_id"} and m.get("name") in KNOWN:
                    await socket.send(json.dumps(await self.action(peer, m)))
                else:
                    self.note("BAD " + text[:200]); await socket.send(json.dumps(dict(type="error", message="invalid control message")))
        except Exception: pass
        finally:
            pusher.cancel(); self.peers.discard(peer)
            if self.owner is peer: self.release()

    def public(self):
        return {k: getattr(self, k) for k in ("number", "x", "y", "yaw", "v", "neck", "head", "mouth", "sitting", "enabled",
                "fallen", "skill", "temp", "battery", "quacks", "log", "online", "gamepad")}


async def main():
    p = argparse.ArgumentParser(); p.add_argument("--count", type=int, default=7); p.add_argument("--port", type=int, default=9101)
    p.add_argument("--view-port", type=int, default=8771); a = p.parse_args()
    robots = [Robot(n + 1) for n in range(a.count)]; page = Path(__file__).with_name("fake_view.html")
    def http(connection, request):
        if request.path != "/ws":
            return Response(HTTPStatus.OK, "OK", Headers({"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"}), page.read_bytes())
    async def view(socket):
        """구경 화면에 상태를 보내고, 시험용 고장(연결 끊김, 넘어짐, 과열, 게임패드 사용)을 받는다."""
        async def push():
            while True: await socket.send(json.dumps(dict(now=time.monotonic(), robots=[r.public() for r in robots]))); await asyncio.sleep(.05)
        t = asyncio.create_task(push())
        try:
            async for text in socket:
                m = json.loads(text); r = robots[m["number"] - 1]
                for k in ("online", "fallen", "temp", "battery", "gamepad", "delay"):
                    if k in m: setattr(r, k, m[k])
                if m.get("online") is False:
                    for q in list(r.peers): q.socket.transport.abort()
                if m.get("gamepad"): r.release()
        except Exception: pass
        finally: t.cancel()
    servers = [await serve(r.handle, "127.0.0.1", a.port + r.number - 1, ping_interval=.5, ping_timeout=5) for r in robots]
    servers.append(await serve(view, "127.0.0.1", a.view_port, process_request=http, origins=None))
    print(f"가짜 로봇 {a.count}대: 127.0.0.1:{a.port}~{a.port + a.count - 1}, 구경 화면 http://localhost:{a.view_port}", flush=True)
    last = time.monotonic()
    while True:
        await asyncio.sleep(.02); now = time.monotonic()
        for r in robots: r.tick(now - last)
        last = now

if __name__ == "__main__": asyncio.run(main())
