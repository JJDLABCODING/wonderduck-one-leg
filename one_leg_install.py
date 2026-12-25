#!/usr/bin/env python3
"""one_leg 동작을 로봇에 넣거나 뺀다. 로봇 위에서 sudo로 실행한다 (파이썬 3.8, 추가 설치 없음).

  python3 one_leg_install.py check          바꾸지 않고 바뀔 내용만 보여 주기
  sudo python3 one_leg_install.py install   넣기 (robotd를 다시 시작함)
  sudo python3 one_leg_install.py remove    빼기 (robotd를 다시 시작함)

2026-12-25에 이 로봇에서 손으로 해서 성공한 순서와 같다(RESULT.md):
설정에 동작 추가, walk를 velocity.onnx로 변경, --enable-policies를 뺀 드롭인 추가.
"""
import argparse
import difflib
import hashlib
import os
import re
import shutil
import subprocess
import sys

SHA256 = "a2fcf7e52ca00b244320631856ddfbfb2ac61e26a91c4127cf6da3b041ce3004"
MODEL = "/home/wonderduck/one_leg_v3.onnx"
VELOCITY = "/home/wonderduck/wonderduck/policies/velocity.onnx"
CONFIG = "/etc/robot/robotd.toml"
UNIT = "/etc/systemd/system/robotd.service.d"
BEGIN, END, OLD_WALK = "# one_leg begin", "# one_leg end", "# one_leg old walk: "
BLOCK = f"""{BEGIN}
[[policy.skill]]
name = "one_leg"
path = "{MODEL}"
duration = 5.0
command = [1.0, 0.0, 0.0]
unwind = [0.0, 0.0, 0.0]
unwind_s = 3.0
{END}

"""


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
    temporary = path + ".one-leg-tmp"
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


def config_with(text):
    if BEGIN in text:
        stop("이미 들어 있습니다. 다시 넣으려면 먼저 remove 하세요.")
    if re.search(r'^\s*name\s*=\s*"one_leg"', text, re.M):
        stop("설정에 손으로 넣은 one_leg가 있습니다. 먼저 그것을 빼세요.")
    walks = re.findall(r"^walk\s*=.*$", text, re.M)
    if len(walks) != 1:
        stop("설정에서 walk 줄을 하나만 찾아야 하는데 %d개입니다." % len(walks))
    if len(re.findall(r"^\[safety\]", text, re.M)) != 1:
        stop("설정에서 [safety]를 찾지 못했습니다.")
    text = text.replace(walks[0], f'{OLD_WALK}{walks[0]}\nwalk = "{VELOCITY}"', 1)
    return re.sub(r"^\[safety\]", lambda m: BLOCK + "[safety]", text, count=1, flags=re.M)


def config_without(text):
    text = re.sub(re.escape(BEGIN) + r".*?" + re.escape(END) + r"\n\n?", "", text, flags=re.S)
    return re.sub("^" + re.escape(OLD_WALK) + r"(.*)\n.*\n", r"\1\n", text, flags=re.M)


def dropin(source):
    lines = source.splitlines()
    starts = [i for i, line in enumerate(lines) if re.match(r"ExecStart=\S", line)]
    if len(starts) != 1:
        stop("source.conf에서 실행 줄을 하나만 찾아야 하는데 %d개입니다." % len(starts))
    command = [lines[starts[0]]]
    while command[-1].endswith("\\"):
        command.append(lines[starts[0] + len(command)])
    kept = [line for line in command if not re.match(r"\s*--enable-policies\s+\S+\s*\\?$", line)]
    if len(kept) != len(command) - 1 or any("--enable-policies" in line for line in kept):
        stop("source.conf의 --enable-policies 줄이 예상과 다릅니다.")
    kept[-1] = kept[-1].rstrip("\\").rstrip()
    return "[Service]\nExecStart=\n" + "\n".join(kept) + "\n"


def show(path, old, new):
    print("".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), path, path + " (바뀐 뒤)")))


def main():
    p = argparse.ArgumentParser(description="one_leg 넣기/빼기")
    p.add_argument("action", choices=("check", "install", "remove"))
    p.add_argument("--root", default="", help="시험용: 이 폴더를 /로 보고 robotd는 건드리지 않음")
    a = p.parse_args()
    at = lambda path: a.root + path
    config, extra = at(CONFIG), at(UNIT + "/zz-one-leg.conf")
    old = read(config)
    if a.action == "remove":
        new, unit = config_without(old), None
        if new == old and not os.path.exists(extra):
            stop("one_leg가 들어 있지 않습니다.")
    else:
        for path in (MODEL, VELOCITY):
            if not os.path.isfile(at(path)):
                stop(path + " 파일이 없습니다.")
        with open(at(MODEL), "rb") as f:
            if hashlib.sha256(f.read()).hexdigest() != SHA256:
                stop("모델 파일이 원본과 다릅니다. 다시 복사하세요.")
        new, unit = config_with(old), dropin(read(at(UNIT + "/source.conf")))
    show(CONFIG, old, new)
    if unit:
        print(UNIT + "/zz-one-leg.conf\n" + unit)
    if a.action == "check":
        print("확인만 했습니다. 아무것도 바꾸지 않았습니다.")
        return
    if not a.root:
        if os.geteuid() != 0:
            stop("sudo로 실행하세요.")
        print("robotd를 다시 시작하면 관절 힘이 풀릴 수 있습니다. 로봇이 앉아 있어야 합니다.")
        if input("로봇이 앉아 있으면 yes 입력: ").strip() != "yes":
            stop("취소했습니다.")
    if a.action == "install" and not os.path.exists(config + ".before-one-leg"):
        shutil.copy2(config, config + ".before-one-leg")
    if unit:
        write(extra, unit)
    elif os.path.exists(extra):
        os.remove(extra)
    write(config, new)
    if not a.root:
        subprocess.run(["systemctl", "daemon-reload"], check=True)
        subprocess.run(["systemctl", "restart", "robotd"], check=True)
    print("끝. 설정 백업: " + CONFIG + ".before-one-leg")


if __name__ == "__main__":
    main()
