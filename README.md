# WonderDuck 한 발 서기 (one_leg)
> **지금 있는 `one_leg.onnx`는 실제 로봇에서 다시 실행하지 마세요.** 왼발을 들지 못했고, 끝난 뒤 자세가 이상했습니다. 고친 모델을 다시 학습하는 중입니다.
>
> 고개 끄덕 + 꽥꽥꽥 동작은 [NOD_QUACK.md](NOD_QUACK.md)를 보세요.
>
> **먼저 [RESULT.md](RESULT.md)를 읽으세요.** 2026-12-25 실제 로봇에서는 아래 1~5번의 `policy add`가 그대로는 동작하지 않았습니다.


왼발을 약 3cm 들고 오른발로 서는 동작입니다. 로봇의 기본 동작은 지우지 않고 **추가**합니다.
시뮬레이터에서만 시험했습니다. **실제 로봇에서는 아직 시험하지 않았습니다.**

> 아래 1~5번은 사용자가 직접 따라 하는 순서, 그 뒤의 "노트북 Claude에게"는 Claude에게 넘기는 상세 기록입니다.

## 1. 노트북에 파일 받기 (인터넷이 될 때)

이 페이지에서 **Code → Download ZIP** 을 누르고 압축을 풉니다. 로봇 와이파이에 접속하면 인터넷이 끊기므로 이 안내도 미리 열어 두거나 휴대폰으로 찍어 둡니다.

## 2. 로봇에 연결

로봇을 켜고 시작음이 나면 노트북에서 `WD-`로 시작하는 와이파이에 접속합니다. 기본 비밀번호는 `hiwonder` 입니다.

## 3. 파일 복사

압축을 푼 폴더(`one_leg.onnx`가 보이는 곳)의 빈 곳을 마우스 오른쪽 버튼으로 눌러 **터미널에서 열기**를 고르고 한 줄씩 실행합니다.
처음 접속할 때 물으면 `yes`, 비밀번호는 `hiwonder` 입니다(입력해도 화면에 안 보이는 것이 정상).

```
scp one_leg.onnx wonderduck@192.168.149.1:/home/wonderduck/
ssh wonderduck@192.168.149.1
```

## 4. 동작 추가 (로봇에 접속된 창에서)

```
sha256sum /home/wonderduck/one_leg.onnx
```

아래 값과 같아야 합니다. 다르면 파일을 다시 복사합니다.

```
fd7e5a426a12d453a62d639825c010a3524838a85e50bc7852d2100642a1a345
```

```
sudo /usr/local/bin/robotctl policy add one_leg /home/wonderduck/one_leg.onnx --hold 5 --unwind 3 --command 1,0,0 --unwind-command 0,0,0
/usr/local/bin/robotctl policy list
```

목록에 `one_leg`가 있어야 합니다. `the last policy change did not take` 라는 문구가 나오면 **실행하지 말고** 화면을 찍어 둡니다.

## 5. 처음 실행

1. 배터리 7.4V 이상, 푹신하고 평평한 바닥에서 합니다.
2. 브라우저로 http://192.168.149.1:8090 을 열어 정책을 켜고, 기본 서기가 잘 되는지 봅니다.
3. **몸통을 양손으로 가볍게 받친 채** 실행합니다. 동작 중에는 넘어짐 보호가 꺼지므로 손을 떼지 않습니다.

```
/usr/local/bin/robotctl robot do one_leg
```

5초 동안 발을 들고 3초 동안 내려옵니다. 몸을 42도쯤 기울이는 것이 정상입니다.

**이상할 때:** 로봇을 단단히 잡고 아래를 실행합니다. 관절 힘이 풀려 바로 주저앉습니다.

```
/usr/local/bin/robotctl robot relax --yes
```

## 동작 빼기

```
sudo /usr/local/bin/robotctl policy remove one_leg
```

## 하지 말 것

- Studio의 사용자 모델 올리기: 3초로 고정되고 발을 들라는 신호를 보내지 않습니다.
- 걷기(Walking) 칸에 넣기: 기본 걷기가 바뀝니다.

---

# 노트북 Claude에게 (인수인계)

작성: 2026-12-25, 학습 PC에서 작업한 Claude. 이 부분만 읽고 이어서 도울 수 있도록 썼습니다.

## 사용자와 일하는 방식

- 한국어로, 쉬운 말로 설명합니다. 전문 용어는 처음 나올 때 풀어 씁니다.
- 확인하지 못한 것은 "미확인"이라고 밝힙니다.
- 사용자가 원하는 것: 로봇의 **기본 동작을 지우지 않고** 한 발 서기를 **추가 동작**으로 넣기.

## 지금 상태

| 항목 | 상태 |
|---|---|
| 학습 (시뮬레이터) | 완료 |
| 모델 파일 `one_leg.onnx` | 완료, 이 저장소에 있음 |
| 로봇에 복사, `policy add` | **아직 안 함. 이번에 할 일** |
| 실제 로봇에서 실행 | **아직 한 번도 안 함** |

아래에서 "코드 확인"은 공개된 로봇 코드(Hiwonder/wonderduck, 커밋 `ef02deb`)를 읽은 것입니다. **실제 로봇에 깔린 버전이 다를 수 있으니** 명령이 안 맞으면 `robotctl policy add --help`부터 봅니다.

## 먼저 알아야 할 것: 인터넷

노트북이 로봇의 `WD-` 와이파이에 접속하면 인터넷이 끊겨 **Claude도 멈출 수 있습니다.** 하나를 고릅니다.

1. **WonderBot 앱에서 로봇을 집 와이파이에 연결(LAN 모드)**: 노트북도 같은 와이파이에 두면 인터넷을 쓰면서 작업할 수 있습니다. 가장 편합니다. 이 문서의 `192.168.149.1`을 앱의 로봇 카드에 나오는 주소로 바꿉니다.
2. 노트북에 랜선이나 휴대폰 USB 테더링을 함께 연결합니다.
3. 둘 다 안 되면 사용자가 위쪽 1~5번을 직접 하고, 인터넷이 돌아온 뒤 결과를 알려 줍니다.

## 접속 정보 (공식 문서)

- SSH: `wonderduck@192.168.149.1`, 포트 22, 기본 비밀번호 `hiwonder`
- 조종 화면(WonderDuck Studio): http://192.168.149.1:8090 (옆 메뉴 아래쪽에 English 버튼이 있음, 코드 확인)
- 공식 문서: https://wiki.hiwonder.com/projects/WonderDuck/en/latest/ (5장이 실제 로봇 배포)
- `ssh`와 `scp`는 비밀번호를 직접 입력해야 합니다. Claude가 입력할 수 없으면 사용자에게 터미널에서 실행해 달라고 합니다.

## 모델 정보

- 입력 `obs` [1, 61], 출력 `actions` [1, 14], opset 18, 초당 50번 실행
- 명령(twist) 세 숫자: `1,0,0` = 왼발 들기, `0,0,0` = 두 발 서기. 걷는 속도가 아닙니다.
- `action_scale` 1.0
- 기본 자세(`default_joint_pos`, rad):
  `-0.0107378652,-0.073631078,-0.386563152,0,0.386563152,0.411106855,0.349747628,0,0,0.0107378652,0.073631078,0.386563152,0,-0.386563152`
- 관절 순서: left_hip_yaw, left_hip_roll, left_hip_pitch, left_knee, left_ankle, neck_pitch, head_pitch, head_yaw, head_roll, right_hip_yaw, right_hip_roll, right_hip_pitch, right_knee, right_ankle
- 학습: MuJoCo Warp + mjlab + rsl_rl(PPO), 과제 `Mjlab-OneLeg-Flat-Wonderduck`, 2048대 × 2000회, 마지막(1999회) 모델

## 시뮬레이터 결과 (실제 로봇 결과가 아님)

- 왼발 약 3cm 들림. 신호를 준 뒤 약 1초에 발이 떨어짐
- `--hold 5 --unwind 3` 순서 그대로: 약 4초 동안 한 발로 선 뒤 두 발로 돌아와 멈춤
- 발 들기 신호를 60초 유지해도 넘어지지 않음, 위치는 약 8cm 밀림
- 0.1초 밀기: 3N까지 네 방향 모두 버팀, 4N은 앞과 오른쪽으로 밀 때 넘어짐
- 몸통 기울기 약 42도. 발목을 옆으로 꺾는 관절이 없어서 몸을 기울여 무게를 옮깁니다.
- 서는 동안 발 말고 바닥에 닿는 부품 없음

## `policy add`가 하는 일 (코드 확인)

- `/etc/robot/robotd.toml`에 동작을 적고 로봇 프로그램(`robotd`)에 다시 읽으라고 합니다. 그래서 `sudo`가 필요합니다.
- 파일을 옮기거나 복사하지 않고 **경로만 적습니다.** 로봇의 `/home/wonderduck/one_leg.onnx`를 지우거나 옮기면 안 됩니다.
- 기존 동작과 다른 이름이므로 기존 동작을 바꾸지 않습니다. 이름을 `kick_left`, `roulade`처럼 이미 있는 것으로 하면 덮어쓰니 주의합니다.
- 하기 전에 설정을 백업합니다: `sudo cp /etc/robot/robotd.toml /etc/robot/robotd.toml.before-one-leg`

## 거부될 수 있는 이유 (가장 큰 미확인 항목)

`robotd`는 불러온 **모든 모델의 `default_joint_pos`가 서로 같아야** 합니다(차이 0.000001 이하). 로봇에 깔린 모델의 값은 확인하지 못했습니다.

- 다르면 추가가 거부되고 로봇은 쓰던 모델을 계속 씁니다. `policy list`에 `the last policy change did not take: ... loaded networks use different HOME references` 같은 문구가 나옵니다.
- 이때 **`one_leg.onnx` 안의 숫자만 고쳐서 통과시키면 안 됩니다.** 모델은 이 자세를 기준으로 배웠기 때문에 실제 관절이 엉뚱한 각도로 갑니다.
- `sudo /usr/local/bin/robotctl policy remove one_leg`로 되돌리고, 문구 전체와 `policy list` 결과를 기록해 학습 PC로 넘깁니다.
- `policy add`가 성공했다고 나와도 `robotd`가 받아들였다는 뜻은 아닙니다. 꼭 `policy list`를 확인합니다.

## 안전 (꼭 지킬 것)

- **실행 명령은 사용자가 로봇을 양손으로 받치고 있다고 말한 뒤에만** 합니다. 추가와 실행을 한 번에 이어서 하지 않습니다.
- 추가 동작이 실행되는 동안에는 넘어질 때 힘을 빼는 보호 기능(`limp_fall`)이 작동하지 않습니다(코드 확인).
- 동작이 끝나면 보호 기능이 다시 켜집니다. 약 26도 넘게 기울어진 채 끝나면 넘어지는 것으로 판단해 힘을 뺄 수 있습니다. 그래서 **`--unwind 3`을 줄이거나 빼면 안 됩니다.**
- 시뮬레이터 화면은 발만 바닥에 부딪히는 설정이었습니다. 실제로는 넘어지면 머리와 몸통이 부딪히니 푹신한 바닥에서 합니다.
- 멈추기: `/usr/local/bin/robotctl robot relax --yes`. 관절 힘이 풀려 **바로 주저앉으므로** 로봇을 잡은 상태에서 씁니다.
- 처음에는 `--hold 5`로 시작합니다. 3번 이상 안정되면 8초로 늘립니다(시뮬레이터에서 15초까지 확인).

## 작업 순서

1. 연결 확인: `/usr/local/bin/robotctl health` (정상: 50Hz, 배터리 7.4V 이상)
2. `/usr/local/bin/robotctl policy list` 결과를 **추가하기 전에** 저장
3. 설정 백업 → 파일 복사 → `sha256sum` 비교 → `policy add` → `policy list` 확인 (위 3~4번)
4. 기본 서기가 정상인지 확인
5. 사용자가 양손으로 받친 뒤 `robot do one_leg` 실행
6. 안정되면 게임패드 단추에 넣기(선택):
   `/usr/local/bin/robotctl pad bindings`로 지금 설정을 보고, 사용자가 고른 단추에 `sudo /usr/local/bin/robotctl pad bind <단추> one_leg`.
   원래 있던 동작이 그 단추에서 빠지므로 꼭 물어봅니다. 되돌리기: `sudo /usr/local/bin/robotctl pad reset <단추>`

## 문제가 생기면

| 증상 | 할 일 |
|---|---|
| SSH가 안 됨 | 노트북이 로봇과 같은 와이파이인지, 주소가 맞는지 확인 |
| `cannot write /etc/robot/...` | `sudo`를 붙임 |
| API 버전이 다르다는 안내 | `/usr/local/bin/robotctl`을 직접 실행했는지 확인 |
| `robot do`가 거부됨 | 정책이 켜져 있고 서 있는 상태인지 확인 |
| 발을 못 들고 기울기만 함 | 넘어지지 않았으면 영상을 찍고 중단. 다시 학습할 때 쓸 정보 |
| 떨거나 넘어짐 | `robot relax --yes`, `policy remove one_leg`, 반복하지 않음 |

## 학습 PC로 넘겨줄 결과

이 저장소에 `RESULT.md`로 적어 주면 학습 PC에서 이어서 고칠 수 있습니다. 비밀번호나 와이파이 이름 같은 개인 정보는 적지 않습니다.

- 추가 전과 후의 `policy list` 결과, 오류 문구 전체
- `robotctl version`, `robotctl health` 결과
- 실행 횟수, 넘어진 횟수, 발이 떨어졌는지, 몇 초 버텼는지, 어느 쪽으로 넘어졌는지
- 바닥 종류, 배터리 전압, 가능하면 옆과 앞에서 찍은 영상

모델을 다시 학습하는 일은 노트북에서 하지 않습니다. 학습 코드와 환경은 학습 PC에 있습니다.
