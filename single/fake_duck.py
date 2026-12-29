"""가짜 로봇 한 대: 조종(9101), Studio의 모델 관리(9190), 카메라 신호(9143)를 흉내 낸다. 화면 연습과 시험용.

사용: python fake_duck.py   다른 터미널에서 python duck.py --settings duck_fake.json
가짜 카메라 영상은 http://localhost:8772 를 브라우저 창에 열어 두면 나온다.
규칙은 공개 코드(wonderduck_studio의 server.py, model_management.py, webpadd/web/video.js)를 읽고 옮겼다.
"""
import argparse, asyncio, hashlib, json, sys, threading, time, urllib.parse, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from websockets.asyncio.server import serve
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "fleet"))
import fake_robots as fake

slot_of = lambda name: "custom_" + hashlib.sha256(name.encode()).hexdigest()[:32]


class OneRobot(fake.Robot):
    models = {}   # 번호 -> (파일 이름, sha256)
    # 실제 로봇(robotd 0.1.6)처럼 Studio로 넣은 모델은 조종 통로의 skills에 적지 않는다. 실행(custom_model)은 된다.


def studio(robot, port):
    token = uuid.uuid4().hex; pending = {}   # 번호 -> (파일 이름, sha256, 내용)
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def say(self, code, data):
            body = json.dumps(data).encode(); self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
        def allowed(self):
            ok = self.headers.get("X-Console-Token") == token and self.headers.get("X-Console-Client") and self.headers.get("X-Studio-Workspace") == "models"
            if not ok: self.say(403, dict(error="会话无效"))
            return ok
        def do_GET(self):
            if self.path == "/api/info": return self.say(200, dict(token=token, studio=True))
            if self.path == "/api/models" and self.allowed():
                self.say(200, dict(enabled=True, supports_custom_models=True, pending=[dict(id=k, name=n, sha256=d) for k, (n, d, _) in pending.items()], models=[dict(id="walk", name="walk", original_name="velocity.onnx", sha256="0" * 64, loaded=True)]
                    + [dict(id=k, name=n, original_name=n, sha256=d, loaded=True, deletable=True) for k, (n, d) in robot.models.items()]))
        def do_POST(self):
            data = self.rfile.read(int(self.headers["Content-Length"])); u = urllib.parse.urlsplit(self.path); q = dict(urllib.parse.parse_qsl(u.query))
            if not self.allowed(): return
            if robot.enabled: return self.say(400, dict(error="策略仍在运行或休息动作尚未结束"))
            # 2026-12 Studio: import는 없어지고(실제 로봇은 400 请求大小无效) stage -> apply-pending 두 단계가 되었다
            if u.path == "/api/models/import": return self.say(400, dict(error="请求大小无效"))
            if u.path == "/api/models/stage":
                if q.get("slot") != "custom" or not q.get("name") or self.headers["Content-Type"] != "application/octet-stream": return self.say(400, dict(error="模型选项无效"))
                k = slot_of(q["name"]); pending[k] = (q["name"], hashlib.sha256(data).hexdigest(), data)
                self.say(200, dict(status="staged", model=dict(id=k)))
            elif u.path == "/api/models/apply-pending":
                items = []
                for k, sha in json.loads(data)["pending"].items():
                    if k not in pending or pending[k][1] != sha: items.append(dict(id=k, status="failed", error="模型已变化")); continue
                    n, d, _ = pending.pop(k); time.sleep(.5); robot.models[k] = (n, d); fake.CUSTOM.add(k); items.append(dict(id=k, status="applied"))
                self.say(200, dict(items=items, policy_restarted=False))
            elif u.path == "/api/models/discard-pending":
                m = json.loads(data)
                if pending.get(m["slot"], ("", ""))[1] != m["sha256"]: return self.say(400, dict(error="模型已变化"))
                del pending[m["slot"]]; self.say(200, dict(status="discarded", id=m["slot"]))
            elif u.path == "/api/models/delete":
                m = json.loads(data)
                if robot.models.get(m["slot"], ("", ""))[1] != m["sha256"]: return self.say(400, dict(error="模型已变化，请刷新后重试"))
                del robot.models[m["slot"]]; fake.CUSTOM.discard(m["slot"]); self.say(200, dict(status="deleted"))
            else: self.say(404, dict(error="不存在的接口"))
    server = ThreadingHTTPServer(("127.0.0.1", port), H); server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()


class Signals:
    """gst webrtcsink의 신호 서버처럼 영상 보내는 쪽(producer)과 보는 쪽을 이어 준다."""
    def __init__(self): self.people, self.producer, self.sessions = {}, None, {}
    async def handle(self, s):
        me = uuid.uuid4().hex; self.people[me] = s; tell = lambda who, **m: self.people[who].send(json.dumps(m))
        try:
            await tell(me, type="welcome", peerId=me)
            async for text in s:
                m = json.loads(text); k = m["type"]
                if k == "setPeerStatus": self.producer = me
                elif k == "list": await tell(me, type="list", producers=[dict(id=self.producer, meta={})] if self.producer else [])
                elif k == "startSession":
                    i = uuid.uuid4().hex; self.sessions[i] = (me, self.producer)
                    await tell(me, type="sessionStarted", peerId=self.producer, sessionId=i); await tell(self.producer, type="startSession", peerId=me, sessionId=i)
                elif k in ("peer", "endSession") and m["sessionId"] in self.sessions:
                    a, b = self.sessions[m["sessionId"]]; await tell(b if me == a else a, **m)
                    if k == "endSession": del self.sessions[m["sessionId"]]
        except Exception: pass
        finally:
            del self.people[me]
            if self.producer == me: self.producer = None
            for i, pair in list(self.sessions.items()):
                if me in pair:
                    del self.sessions[i]; other = self.people.get(pair[0] if me == pair[1] else pair[1])
                    if other:
                        try: await other.send(json.dumps(dict(type="endSession", sessionId=i)))
                        except Exception: pass


SOURCE = """<!doctype html><meta charset=utf-8><title>가짜 카메라</title><body style="background:#222;color:#fff"><p>가짜 카메라 (이 창을 열어 두세요)</p><canvas id=c width=640 height=360></canvas><script>
const x=c.getContext('2d');let n=0;setInterval(()=>{n++;x.fillStyle='#356';x.fillRect(0,0,640,360);x.fillStyle='#463';x.fillRect(0,240,640,120);x.fillStyle='#f79a2a';x.beginPath();x.arc(320+200*Math.sin(n/30),230,40,0,7);x.fill();x.fillStyle='#fff';x.font='28px sans-serif';x.fillText('FAKE CAMERA '+n,20,40)},33);
const media=c.captureStream(30),ws=new WebSocket('ws://localhost:PORT/'),S={};ws.onmessage=async e=>{const m=JSON.parse(e.data);if(m.type==='welcome')ws.send(JSON.stringify({type:'setPeerStatus',roles:['producer']}));
if(m.type==='startSession'){const p=S[m.sessionId]=new RTCPeerConnection();media.getTracks().forEach(t=>p.addTrack(t,media));const d=p.createDataChannel('control');d.onmessage=()=>d.send(JSON.stringify({id:1,result:{width:640,height:360,rotate:0}}));
p.onicecandidate=e=>e.candidate&&ws.send(JSON.stringify({type:'peer',sessionId:m.sessionId,ice:{candidate:e.candidate.candidate,sdpMLineIndex:e.candidate.sdpMLineIndex}}));await p.setLocalDescription(await p.createOffer());ws.send(JSON.stringify({type:'peer',sessionId:m.sessionId,sdp:{type:'offer',sdp:p.localDescription.sdp}}))}
if(m.type==='peer'){const p=S[m.sessionId];if(m.sdp)await p.setRemoteDescription(m.sdp);else await p.addIceCandidate(m.ice)}if(m.type==='endSession'){S[m.sessionId]?.close();delete S[m.sessionId]}}</script>"""


async def main():
    p = argparse.ArgumentParser()
    for name, port in (("control", 9101), ("studio", 9190), ("camera", 9143), ("source", 8772)): p.add_argument("--" + name, type=int, default=port)
    p.add_argument("--no-studio", action="store_true"); a = p.parse_args()
    robot = OneRobot(1); signals = Signals()
    if not a.no_studio: studio(robot, a.studio)
    class Page(BaseHTTPRequestHandler):
        def log_message(self, *x): pass
        def do_GET(self):
            body = (json.dumps(robot.public()) if self.path == "/state" else SOURCE.replace("PORT", str(a.camera))).encode()
            self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
        def do_POST(self):   # 시험용: 온도 같은 값을 바꾼다
            for k, v in json.loads(self.rfile.read(int(self.headers["Content-Length"]))).items(): setattr(robot, k, v)
            self.send_response(204); self.end_headers()
    page = ThreadingHTTPServer(("127.0.0.1", a.source), Page); page.daemon_threads = True; threading.Thread(target=page.serve_forever, daemon=True).start()
    async with serve(robot.handle, "127.0.0.1", a.control, ping_interval=.5, ping_timeout=5), serve(signals.handle, "127.0.0.1", a.camera, max_size=2 ** 22):
        print(f"가짜 오리 켜짐. 카메라 영상 창: http://localhost:{a.source}", flush=True); last = time.monotonic()
        while True:
            await asyncio.sleep(.02); now = time.monotonic(); robot.tick(now - last); last = now

if __name__ == "__main__":
    try: asyncio.run(main())
    except KeyboardInterrupt: pass
