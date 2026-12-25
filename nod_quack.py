#!/usr/bin/env python3
"""고개를 숙이면서 꽥꽥, 들면서 꽥. 로봇 위에서 실행한다 (파이썬 3.8, 추가 설치 없음).

먼저 로봇이 두 발로 가만히 서 있어야 한다. 게임패드나 Studio가 조종 중이면 거절된다.
  python3 nod_quack.py              고개 3번 끄덕 (한 번마다 꽥꽥-꽥)
  python3 nod_quack.py --nods 1     1번만
  python3 nod_quack.py --size 0.5   고개를 절반만 숙이기 (처음 시험할 때)
Ctrl+C를 누르면 고개를 원래대로 돌리고 끝난다.
"""
import argparse
import json
import math
import socket
import time

NECK, HEAD = 0.25, -0.40    # 숙이는 크기(라디안), 원래 자세 기준. 목은 +가 앞으로, 머리는 -가 부리 아래로
DOWN, UP = 1.0, 0.7         # 숙이는 시간, 드는 시간(초)
QUACKS = (0.05, 0.55, DOWN + 0.10)  # 숙이면서 2번, 들면서 1번
BEAK = 0.28                 # 한 번 꽥 할 때 부리를 벌리는 시간


def smooth(x):
    return 0.5 - 0.5 * math.cos(math.pi * min(max(x, 0.0), 1.0))


def pose(t, nods, size=1.0):
    """시간 t의 (목, 머리, 부리 0~1)."""
    period = DOWN + UP
    if t < 0 or t >= nods * period:
        return 0.0, 0.0, 0.0
    t %= period
    bend = size * (smooth(t / DOWN) if t < DOWN else 1.0 - smooth((t - DOWN) / UP))
    beak = 0.0
    for q in QUACKS:
        if q <= t < q + BEAK:
            beak = math.sin(math.pi * (t - q) / BEAK)
    return NECK * bend, HEAD * bend, beak


def quack_times(nods):
    return [n * (DOWN + UP) + q for n in range(nods) for q in QUACKS]


class Robot:
    def __init__(self, path):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(2)
        self.sock.connect(path)
        self.stream = self.sock.makefile("rwb")
        self.id = 0

    def call(self, method, **params):
        self.id += 1
        self.stream.write((json.dumps(dict(jsonrpc="2.0", id=self.id, method=method, params=params)) + "\n").encode())
        self.stream.flush()
        while True:
            line = self.stream.readline()
            if not line:
                raise SystemExit("로봇 프로그램과 연결이 끊겼습니다.")
            reply = json.loads(line)
            if reply.get("id") == self.id:
                break
        if reply.get("error"):
            raise SystemExit("로봇이 %s 명령을 거절: %s" % (method, reply["error"]))
        result = reply.get("result") or {}
        if result.get("accepted") is False:
            raise SystemExit("로봇이 %s 명령을 거절: %s" % (method, result.get("reason")))

    def head(self, neck, head):
        self.call("robot.head", neck_pitch=neck, head_pitch=head, head_yaw=0.0, head_roll=0.0)


def main():
    p = argparse.ArgumentParser(description="고개 끄덕 + 꽥꽥꽥")
    p.add_argument("--nods", type=int, default=3, choices=range(1, 11), metavar="1~10")
    p.add_argument("--size", type=float, default=1.0, help="0.1~1.0")
    p.add_argument("--socket", default="/run/robotd.sock")
    a = p.parse_args()
    if not 0.1 <= a.size <= 1.0:
        p.error("--size는 0.1~1.0")
    robot = Robot(a.socket)
    pending = quack_times(a.nods)
    neck = head = 0.0
    start = time.monotonic()
    try:
        while True:
            t = time.monotonic() - start
            if t >= a.nods * (DOWN + UP):
                break
            neck, head, beak = pose(t, a.nods, a.size)
            robot.head(neck, head)
            robot.call("robot.mouth", open=beak)
            if pending and t >= pending[0]:
                pending.pop(0)
                robot.call("robot.sound", tag="mouth")
            time.sleep(0.02)
    except KeyboardInterrupt:
        print("멈춤")
    finally:
        # 중간에 멈춰도 고개를 갑자기 놓지 않고 0.5초에 걸쳐 되돌린다.
        for i in range(25, -1, -1):
            robot.head(neck * smooth(i / 25), head * smooth(i / 25))
            if i == 25:
                robot.call("robot.mouth", open=0.0)
            time.sleep(0.02)
    print("끝")


if __name__ == "__main__":
    main()
