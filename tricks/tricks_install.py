#!/usr/bin/env python3
"""내려받은 동작 6가지를 로봇에 넣거나 뺀다. 로봇 위에서 실행한다 (파이썬 3.8, 추가 설치 없음).

  python3 tricks_install.py list                      동작 이름과 주의점 보기
  python3 tricks_install.py check   all               바꾸지 않고 바뀔 내용만 보기
  sudo python3 tricks_install.py install all          6가지 모두 넣기
  sudo python3 tricks_install.py install forward_roll moonwalk   고른 것만 넣기(전에 넣은 목록을 대신함)
  sudo python3 tricks_install.py remove               모두 빼기

넣기만 하고 동작을 실행하지는 않는다. install과 remove는 robotd를 다시 시작한다.
one_leg_install.py와 같은 방법(2026-12-25에 로봇에서 성공)을 쓴다.
"""
import argparse
import difflib
import hashlib
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
# 이름: (초, 명령, 멈추는 초, sha256, 주의점). 멈추는 동안은 명령 0을 준다.
TRICKS = {
    "forward_roll": (3.0, (0.0, 0.0, 0.0), 0.0, "eeceec49d820ca23dcd104ba356146d5f297f71eb21840c5ccb8326797fc8dcf",
                     "앞구르기. 만든 사람이 실물에서 1번 성공. 푹신한 매트, 앞으로 0.5m"),
    "moonwalk": (5.0, (-0.13, 0.0, 0.0), 1.5, "c080a7494380262ae2cf63be665dffadf680791714325097028fb56b98ca9b47",
                 "문워크 5초. 실물 기록 없음. 매끈하고 단단한 바닥, 뒤로 1m"),
    "run": (2.0, (1.0, 0.0, 0.0), 1.5, "fe0c8c99c4e66525c72adf5b1d9fb12d26d4c2b76f7b4620afea08728b2d2b38",
            "달리기 2초. 실물 기록 없음. 앞으로 3m 이상, 모터가 빨리 뜨거워짐"),
    "cartwheel": (1.0, (0.0, 0.0, 0.0), 0.0, "0ef6d91b9981672b1e5937ffa3f83c3e686a27c549c8b7be5b20dc81abe53872",
                  "옆돌기. 실물 기록 없음. 머리 충격 큼, 두꺼운 매트"),
    "breakdance": (3.0, (0.0, 0.0, 0.0), 0.0, "c6a388016e6a7b7ae876292c1fb5623e39f7e5f9fe79de6101b9b827cfafc658",
                   "브레이크 댄스. 실물 기록 없음. 고장 위험 큼"),
    "front_flip": (1.0, (0.0, 0.0, 0.0), 0.0, "cc5628124815bd24ac47dfbd890cd2f96cea62459e03b5c32c2d6f1a7fe31035",
                   "공중제비. 실물 기록 없음. 머리 충격이 몸무게의 10~15배, 고장 위험 가장 큼"),
}
STORE = "/home/wonderduck/tricks_models"
VELOCITY = "/home/wonderduck/wonderduck/policies/velocity.onnx"
ROBOTCTL = "/home/wonderduck/wonderduck/bin/robotctl"
CONFIG = "/etc/robot/robotd.toml"
UNIT = "/etc/systemd/system/robotd.service.d"
DROPIN = UNIT + "/zz-tricks.conf"
BEGIN, END, OLD_WALK = "# tricks begin", "# tricks end", "# tricks old walk: "


def number(name):
    """로봇에 등록할 이름. 조종 화면(8081 통로)은 custom_...만 실행하므로 Studio와 같은 계산으로 만든다."""
    return "custom_" + hashlib.sha256((name + ".onnx").encode("utf-8")).hexdigest()[:32]


def stop(text):
    sys.exit("중단: " + text + "\n아무것도 바꾸지 않았습니다.")


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError as error:
        stop(str(error))


def write(path, text):
    """임시 파일에 다 쓴 뒤 바꿔치기해서, 도중에 끊겨도 반쪽 파일이 남지 않게 한다."""
    temporary = path + ".tricks-tmp"
    with open(temporary, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    if os.path.exists(path):
        shutil.copystat(path, temporary)
        info = os.stat(path)
        if os.geteuid() == 0:
            os.chown(temporary, info.st_uid, info.st_gid)
    os.replace(temporary, path)


def digest(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def block(names):
    parts = [BEGIN]
    for name in names:
        seconds, command, unwind_s, _, _ = TRICKS[name]
        parts.append(f'[[policy.skill]]\nname = "{number(name)}"\npath = "{STORE}/{name}.onnx"\nduration = {seconds}\n'
                     f"command = [{', '.join(map(str, command))}]\nunwind = [0.0, 0.0, 0.0]\nunwind_s = {unwind_s}\n")
    return "\n".join(parts) + END + "\n\n"


def config_without(text):
    text = re.sub("^" + re.escape(BEGIN) + r"\n.*?^" + re.escape(END) + r"\n\n?", "", text, flags=re.S | re.M)
    return re.sub("^" + re.escape(OLD_WALK) + r"(.*)\n.*\n", r"\1\n", text, flags=re.M)


def config_with(text, names):
    text = config_without(text)
    for name in names:
        if re.search(r'^\s*name\s*=\s*"%s"' % number(name), text, re.M):
            stop("설정에 이미 다른 %s 동작이 있습니다. 먼저 그것을 빼세요." % name)
    walks = re.findall(r"^walk\s*=.*$", text, re.M)
    if len(walks) != 1:
        stop("설정에서 walk 줄을 하나만 찾아야 하는데 %d개입니다." % len(walks))
    if len(re.findall(r"^\[safety\]", text, re.M)) != 1:
        stop("설정에서 [safety]를 찾지 못했습니다.")
    text = text.replace(walks[0], f'{OLD_WALK}{walks[0]}\nwalk = "{VELOCITY}"', 1)
    return re.sub(r"^\[safety\]", lambda m: block(names) + "[safety]", text, count=1, flags=re.M)


def dropin(source):
    """source.conf의 실행 줄에서 --enable-policies만 뺀다. 그 옵션이 있으면 추가 동작이 버려진다."""
    lines = source.splitlines()
    starts = [i for i, line in enumerate(lines) if re.match(r"ExecStart=\S", line)]
    if len(starts) != 1:
        stop("source.conf에서 실행 줄을 하나만 찾아야 하는데 %d개입니다." % len(starts))
    command = [lines[starts[0]]]
    while command[-1].endswith("\\"):
        if starts[0] + len(command) >= len(lines):
            stop("source.conf의 실행 줄이 중간에 끊겨 있습니다.")
        command.append(lines[starts[0] + len(command)])
    kept = [line for line in command if not re.match(r"\s*--enable-policies\s+\S+\s*\\?$", line)]
    if len(kept) != len(command) - 1 or any("--enable-policies" in line for line in kept):
        stop("source.conf의 --enable-policies 줄이 예상과 다릅니다.")
    kept[-1] = kept[-1].rstrip("\\").rstrip()
    return "[Service]\nExecStart=\n" + "\n".join(kept) + "\n"


def show(path, old, new):
    print("".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), path, path + " (바뀐 뒤)")))


def put(path, text):
    """text가 None이면 파일을 없앤다."""
    if text is not None:
        write(path, text)
    elif os.path.exists(path):
        os.remove(path)


def restart():
    """robotd를 다시 시작하고 10초 동안 살아 있는지 본다."""
    subprocess.run(["systemctl", "daemon-reload"], check=False)
    if subprocess.run(["systemctl", "restart", "robotd"], check=False).returncode:
        return False
    count = lambda: subprocess.run(["systemctl", "show", "robotd", "-p", "NRestarts", "--value"],
                                   stdout=subprocess.PIPE, universal_newlines=True, check=False).stdout.strip()
    before = count()
    for _ in range(10):
        time.sleep(1)
        if subprocess.run(["systemctl", "is-active", "--quiet", "robotd"], check=False).returncode:
            return False
    return count() == before


def main():
    p = argparse.ArgumentParser(description="동작 6가지 넣기/빼기")
    p.add_argument("action", choices=("list", "check", "install", "remove"))
    p.add_argument("names", nargs="*", help="동작 이름들 또는 all")
    p.add_argument("--root", default="", help="시험용: 이 폴더를 /로 보고 robotd는 건드리지 않음")
    a = p.parse_args()
    if a.action == "list":
        for name, item in TRICKS.items():
            print("%-13s %s\n              %s robot do %s" % (name, item[4], ROBOTCTL, number(name)))
        return
    names = [n for n in TRICKS if n in a.names or a.names == ["all"]]
    if a.action != "remove" and (not names or (a.names != ["all"] and set(a.names) - set(TRICKS))):
        stop("동작 이름을 적으세요: all 또는 " + ", ".join(TRICKS))
    if a.action == "remove" and a.names:
        stop("remove는 모두 뺍니다. 일부만 남기려면 install 뒤에 남길 이름을 적으세요.")
    at = lambda path: a.root + path
    config, extra, store = at(CONFIG), at(DROPIN), at(STORE)
    old = read(config)
    old_unit = read(extra) if os.path.exists(extra) else None
    if a.action == "remove":
        new, unit = config_without(old), None
        if new == old and old_unit is None:
            stop("넣어 둔 동작이 없습니다.")
    else:
        if "# one_leg begin" in old or re.search(r'^\s*name\s*=\s*"one_leg"', old, re.M) or os.path.exists(at(UNIT + "/zz-one-leg.conf")):
            stop("한 발 서기(one_leg)가 들어 있습니다. 로봇을 앉히고 먼저 빼세요:\n  sudo python3 /home/wonderduck/one_leg_install.py remove")
        if not os.path.isfile(at(VELOCITY)):
            stop(VELOCITY + " 파일이 없습니다.")
        for name in names:
            path = os.path.join(HERE, "models", name + ".onnx")
            if not os.path.isfile(path):
                stop(path + " 파일이 없습니다. tricks 폴더를 통째로 복사하세요.")
            if digest(path) != TRICKS[name][3]:
                stop(path + " 파일이 원본과 다릅니다. 다시 복사하세요.")
        new, unit = config_with(old, names), dropin(read(at(UNIT + "/source.conf")))
    show(CONFIG, old, new)
    print(DROPIN + ("\n" + unit if unit else " 삭제"))
    if a.action == "check":
        print("확인만 했습니다. 아무것도 바꾸지 않았습니다.")
        return
    if not a.root:
        if os.geteuid() != 0:
            stop("sudo로 실행하세요.")
        print("robotd를 다시 시작하면 관절 힘이 풀릴 수 있습니다. 로봇이 앉아 있어야 합니다.")
        if input("로봇이 앉아 있으면 yes 입력: ").strip() != "yes":
            stop("취소했습니다.")
    if a.action == "install":
        if BEGIN not in old:
            shutil.copy2(config, config + ".before-tricks")
        os.makedirs(store, exist_ok=True)
        for name in names:
            target = os.path.join(store, name + ".onnx")
            shutil.copyfile(os.path.join(HERE, "models", name + ".onnx"), target + ".tmp")
            os.chmod(target + ".tmp", 0o644)
            os.replace(target + ".tmp", target)
    put(extra, unit)
    write(config, new)
    if not a.root and not restart():
        print("로봇 프로그램이 제대로 켜지지 않아 바꾸기 전으로 되돌립니다.")
        put(extra, old_unit)
        write(config, old)
        again = restart()
        sys.exit("되돌렸습니다. 로봇 프로그램: " + ("정상" if again else "여전히 안 켜짐") +
                 "\n원인 보기: journalctl -u robotd -n 50 --no-pager")
    if a.action == "remove":
        for name in TRICKS:
            path = os.path.join(store, name + ".onnx")
            if os.path.exists(path):
                os.remove(path)
        if os.path.isdir(store) and not os.listdir(store):
            os.rmdir(store)
        print("모두 뺐습니다.")
        return
    print("넣은 동작: " + ", ".join(names) + "\n설정 백업: " + CONFIG + ".before-tricks")
    print("먼저 기본 서기와 걷기가 전처럼 되는지 보세요.\n실행: 1대용 조종 프로그램(DuckControl)의 드롭박스, 또는 list에 나오는 명령")


if __name__ == "__main__":
    main()
