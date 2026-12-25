# one_leg 실제 로봇 결과 (2026-12-25, 노트북 Claude)

원본 출력: [robot/robot_info.txt](robot/robot_info.txt) (버전, 상태, 동작 목록, 모델 해시와 메타데이터, 로그, 설정)

## 요약

- `one_leg`를 불러와 **1번 실행**했습니다(로봇 프로그램이 받아들이고 로그에 `skill started skill=one_leg`).
- **실제 몸 동작은 미확인**입니다. 발이 떨어졌는지, 넘어지려 했는지, 몇 초 버텼는지 기록하지 못했습니다. 영상 없음.
- README의 설치 방법은 이 로봇에서 **그대로는 안 됩니다** (아래 "안 맞았던 것").
- 실행 몇 분 뒤 **오른쪽 무릎 서보가 87°C**까지 올랐습니다. 다음 시험 전에 꼭 확인하세요.

## 버전

| 항목 | 값 |
|---|---|
| 로봇 OS | WonderDuck (Ubuntu 20.04.6 기반) |
| 로봇 코드 | `/home/wonderduck/wonderduck`, 커밋 `4405068` (2026-12-05). README가 본 코드는 `ef02deb` |
| `robotd` (로봇 본체) | 0.1.6, rev 4405068, 빌드 2026-12-05, API v63 |
| `robotctl` (명령 프로그램) | 0.1.5, rev unknown, 빌드 2026-11-24, API v62 |
| WonderDuck Studio | v0.2.0 |
| `updaterd`, `configd` | 실행되지 않음 (소켓 없음) |

## 안 맞았던 것

| # | README의 가정 | 이 로봇의 실제 | 대응 |
|---|---|---|---|
| 1 | `/usr/local/bin/robotctl` | 없음. `/home/wonderduck/wonderduck/bin/robotctl` | 경로 변경 |
| 2 | `robotctl`과 `robotd` 버전이 같음 | v62 대 v63 (경고 후 계속 동작) | 3번 참고 |
| 3 | `policy add`가 설정을 씀 | 실패: 옛 `robotctl`이 `[media] quality = "960p30"`을 모름 | 설정 복사본(720p30)에 `robotctl policy --file <복사본> add ...` 실행 후 생긴 `[[policy.skill]]` 블록만 실제 설정에 넣음 |
| 4 | `policy add`하면 동작이 불러와짐 | `robotd`가 `--enable-policies`로 시작해 정해진 이름(`kick_left` 등, 예외 `headstand`)이 아닌 동작을 **버림** (`robotd/src/main.rs`의 `PolicyOverrides::apply`) | 옵션을 빼는 드롭인 추가 |
| 5 | `policy list`에 있으면 성공 | 목록은 **설정 파일** 기준이라 버려진 동작도 보임. `robot do`는 `no skill named "one_leg"` | 실행해 봐야 확인됨 |
| 6 | 설정의 모델 경로가 그대로 쓰임 | 옵션의 `velocity`가 걷기 모델을 `walking.onnx`에서 `velocity.onnx`로 바꿔 씀 | 옵션을 뺄 때 설정의 `walk`도 `velocity.onnx`로 변경 |

`robot do`는 `--pad-config` 없이 동작했습니다. 3번 문제는 설정을 **쓰는** 명령에서 확인했습니다.

## 모델 호환성 (문제 없음)

- `default_joint_pos`: `one_leg`와 로봇 모델들이 **같음**. README가 걱정한 거부는 없었습니다.
- 관절 순서, 관측 이름, `command_names`(`twist,head_pose,body_pose`), `action_scale` 1.0: 확인한 `standing`, `velocity`, `walking`과 같음.
- `one_leg.onnx` sha256이 README와 일치.

## 다시 설치하는 순서 (이 로봇에서 성공한 방법)

1. 로봇을 **앉혀서 힘이 풀린 상태**로 만듭니다(로그의 `rest: movement complete, releasing all servos`).
2. `/etc/robot/robotd.toml` 백업 후 `one_leg.onnx`를 `/home/wonderduck/`에 복사.
3. 설정의 `[safety]` 앞에 추가:
   ```toml
   [[policy.skill]]
   name = "one_leg"
   path = "/home/wonderduck/one_leg.onnx"
   duration = 5.0
   command = [1.0, 0.0, 0.0]
   unwind = [0.0, 0.0, 0.0]
   unwind_s = 3.0
   ```
4. 설정의 `walk`를 `/home/wonderduck/wonderduck/policies/velocity.onnx`로 변경.
5. `/etc/systemd/system/robotd.service.d/zz-one-leg.conf`를 만듭니다. 내용은 `[Service]`, 빈 `ExecStart=`, 그리고 `source.conf`의 `ExecStart` 전체에서 `--enable-policies` 줄만 뺀 것.
6. `sudo systemctl daemon-reload && sudo systemctl restart robotd`
7. 되돌리기: 드롭인 삭제, 설정 백업 복원, 6번 다시 실행.

적용 후 `policy list`의 모델 경로는 전과 같았고 `health`는 healthy였습니다. 소프트웨어를 업데이트하면 `source.conf`가 바뀔 수 있으니 5번을 다시 확인하세요.

## 실행 기록

| 항목 | 값 |
|---|---|
| 실행 횟수 | 1 (`--hold 5 --unwind 3`) |
| 시각 (로봇 시계) | 11:12:28 |
| 배터리 | 실행 전 7.66V (66%), 직후 7.56V |
| 오른쪽 무릎 온도 | 앉기 전 73°C(재시작 직후, 11:09) → 실행 전 63°C → 직후 67°C → 11:14 무렵 85°C → 이후 87°C |
| 바닥 종류, 넘어짐, 발 들림 | 미확인 |

- 실행 중 `joint targets clamped to the joint travel` 경고가 약 1초 간격으로 계속 나왔습니다. 정책을 켤 때에도 나온 경고라 `one_leg`만의 문제인지는 미확인입니다.
- `max:..V, min:6.9V[id34]` 전압 경고는 `one_leg`와 상관없는 시간에도 반복됐습니다. 원인 미확인.
- 무릎 온도는 실행 뒤 계속 서 있고 발차기를 하는 동안 올랐습니다. 원인 미확인.

## 학습 PC에서 볼 것

- 관절 목표값이 잘리는지: 학습 때 관절 가동 범위가 실제 로봇과 같은지 확인.
- 오른쪽 무릎 부담(토크, 자세)을 줄일 수 있는지 확인.

## 이후 조치와 현재 상태

- 로봇이 계속 서 있는 동안 오른쪽 무릎이 **90°C**까지 올랐습니다. Studio의 停止(정지)는 걷기만 멈추고 관절 힘은 유지해 온도가 내려가지 않았습니다.
- `robotctl robot relax --yes`로 힘을 풀자 90°C → 85°C → 70°C로 내려갔습니다(11:27 무렵).
- **로봇은 원래 상태로 복구했습니다** (11:27). 설정 파일 원본 복원, `zz-one-leg.conf` 삭제, `--enable-policies` 옵션 원복, 로봇의 `one_leg.onnx`와 설정 백업 파일 삭제. 지금 로봇에는 `one_leg`가 **없습니다.**
- 다시 시험하기 전에 오른쪽 무릎 서보에 이상이 없는지 확인하세요(손상 여부 미확인). 실행 직후 바로 앉히거나 힘을 푸는 것을 권합니다.

## nod_quack.py 실제 로봇 결과 (2026-12-25)

### 결과

- `python3 nod_quack.py`를 `/home/wonderduck/`에 복사해 실행했습니다. `sudo`는 필요 없었고, 로봇이 명령을 거절한 적은 없었습니다. 설정과 기본 동작은 바꾸지 않았습니다.
- 실행 순서: 작게 1번(`--nods 1 --size 0.5`) → 전체(기본값) → 소리 수정 후 전체.
- 사용자 확인: 고개를 끄덕였고, 마지막 실행에서 **소리가 잘 났습니다.**
- 소리 횟수, 부리 방향, 몸 흔들림은 따로 확인받지 못했습니다(미확인).
- 입 소리 설정은 `dinosaur1`(`/etc/robot/robotd.mouth-sound.json`)이라 "꽥"이 아니라 공룡 소리입니다.
- 스크립트는 로봇의 `/home/wonderduck/nod_quack.py`에 남아 있습니다.

### 처음에 소리가 안 난 이유

- 증상: 고개만 움직이고 무음. 로그에 `aplay: audio open error: Device or resource busy`, `mouth audio (plughw:aic3104): aplay exited with exit status: 1`.
- SSH로 접속하면 그 사용자의 PulseAudio가 시작되면서 몇 초 동안 스피커 장치를 잡습니다. 접속 직후(1~2초 뒤)에 실행해서 실패했습니다.
- 해결: 접속 후 10초 기다려 실행. 이후 busy 오류 0건.
  ```
  sleep 10; python3 /home/wonderduck/nod_quack.py
  ```
- 스크립트는 소리 실패를 알 수 없습니다(`robot.sound`는 받아들여짐). 학습 PC에서 고친다면 첫 동작 전 대기 시간을 넣는 것을 고려하세요.

### 오른쪽 무릎 발열 (one_leg 없이도 발생)

- `one_leg`가 로봇에 없는 상태에서, 작은 끄덕임 전 28°C → 전체 끄덕임 직후 52°C → 이후 전체 실행 전 67°C → 직후 68°C.
- 끄덕임은 무릎을 쓰지 않으므로 **서 있는 것만으로** 오른쪽 무릎이 뜨거워지는 것으로 보입니다(추정, 원인 미확인). 서보, 조립, 영점(캘리브레이션) 점검이 필요합니다.
- 중간에 로봇을 앉혔는지, 다시 켰는지에 따라 온도 변화가 달라질 수 있어 시간당 상승률은 재지 않았습니다.

## v3 실제 로봇 결과 (2026-12-25 오후, 노트북 Claude)

### 요약

- **왼발이 바닥에서 떨어졌습니다** (사용자 확인). v1은 발을 들지 못했습니다.
- **혼자서는 버티지 못하고 넘어집니다** (사용자 확인: "떨어졌는데 자빠진다"). 사용자가 몸통을 받쳐서 실제로 넘어지지는 않았습니다.
- 넘어지는 방향, 몇 초 버텼는지, 끝난 뒤 자세는 확인받지 못했습니다(미확인). 영상 없음.
- README 0번(무릎 점검)은 **불합격**이었는데, 사용자가 위험을 알고 실행을 결정했습니다.

### 설치

- `one_leg_install.py install`이 이 로봇에서 **그대로 성공**했습니다. `check` 결과는 README 설명과 같았습니다.
- 설치 후 `policy list`에 `one_leg` 5초(`/home/wonderduck/one_leg_v3.onnx`), 기존 모델 경로 그대로, `health` healthy.
- 지금 로봇에 **v3가 설치된 상태**입니다. 빼려면 앉힌 뒤 `sudo python3 /home/wonderduck/one_leg_install.py remove`.

### 실행 기록 (로봇 시계)

| 시각 | 내용 |
|---|---|
| 16:47:43 | 정책 켜짐, 두 발 서기 |
| 16:47:53 | `skill started skill=one_leg` |
| 16:47:55.85 | `fall state changed fallen=true gravity_z=-0.31` (시작 약 2.8초 뒤) |
| 16:48:01.17 | `fallen=false gravity_z=-0.55` (동작 5초 + 돌아오기 3초가 끝난 무렵) |

- 서 있을 때 `gravity_z`는 약 -0.55~-0.57이었습니다.
- `joint targets clamped to the joint travel`: 16:47:40~16:48:10 사이 34번.
- 실행 전 오른쪽 무릎 46°C, 직후 49°C. 배터리 7.85V → 7.77V. 바닥 종류 미확인.

### README 0번 무릎 점검 결과 (불합격)

관절별 값은 `robot.subscribe`의 `servo_status`(온도, 부하), `joints`, `targets`로 읽었습니다.

**식힌 뒤 서기만 했을 때, 45초 동안** (서기 직전 양쪽 무릎 35°C)

| | 왼쪽 무릎 | 오른쪽 무릎 |
|---|---|---|
| 온도 | 54 → 62°C | 53 → 63°C |
| 명령 각도 | -18° | +23° |
| 실제 각도 | -3° | +7° |
| 차이 | 15° | 16° |
| 부하 | +14% | -15% |

- 다른 다리 관절은 명령과 실제 차이가 2~6° 정도였습니다(골반 앞뒤 -22 대 -21, 23 대 21, 발목 19 대 23, -15 대 -18).
- **양쪽 무릎이 똑같이 명령보다 덜 굽습니다.** 그 각도를 유지하느라 계속 힘을 써서 뜨거워지는 것으로 보입니다(추정). 무릎 영점, 조립 방향, 기구적인 걸림 중 무엇인지는 미확인입니다.
- 앞선 오전 기록의 "오른쪽 무릎만 뜨거움"과 달리, 이번에는 양쪽이 같이 뜨거워졌습니다. 오후 첫 측정(켠 지 1~3분)에서는 왼쪽 무릎 51°C, 오른쪽 30°C였습니다.
- 앉기(`sit_toggle`) 후 평소처럼 힘이 풀리지 않고 `policy=rest`로 무릎이 계속 버틴 적이 한 번 있었습니다(왼쪽 71°C, 오른쪽 75°C). `robot relax --yes`로 풀었습니다.
- 사용자 손 점검 결과(뻑뻑함, 걸림)는 기록하지 못했습니다(미확인).

### 학습 PC에서 볼 것

- 무릎이 명령보다 약 15° 덜 굽는 것이 실제 로봇의 상태라면, 시뮬레이터의 무릎 영점이나 무릎 쪽 위치 제어 성능(게인, 최대 힘)을 실제에 맞춰 학습하는 방법을 생각해 볼 수 있습니다. 로봇 쪽 영점 문제일 수도 있어 먼저 하드웨어 확인이 필요합니다.
- 발은 들었으므로, 넘어지는 원인은 무게 옮기기나 균형 쪽일 가능성이 있습니다(추정).

## fleet 통합 조종: 실제 로봇 2대 (2026-12-25 저녁, 노트북 Claude)

### 결과

- 실제 로봇 **2대**(두 대 모두 로봇 코드 `4405068`, `robotd` 0.1.6)를 `fleet.py`로 동시에 **연결했습니다.** 지연은 0~15ms.
- 가짜 로봇 자동 시험(`test_fleet.py`)은 노트북(Windows, Python 3.12, websockets 15.0.1)에서 전체 통과.
- 사용자 확인: 걷기, 전진하며 돌기 정상. **제자리 돌기는 고친 뒤 "아주 잘 됨".**
- 조종 중 거절 문구는 나오지 않았습니다.

### 제자리 돌기 문제와 수정 (커밋 16d83ff)

- 증상: 돌기 버튼만 누르면 로봇이 움직이지 않음. 전진과 같이 누르면 돎. 순정 컨트롤러로는 제자리 돌기가 잘 됨.
- 확인: `robot.subscribe`의 `move`를 보며 25%(0.15 rad/s)로 제자리 돌기를 보냈더니, 명령은 로봇에 도착해 `policy=walk`, `applied` yaw -0.15로 적용됐습니다. **전달 문제가 아니라 회전이 너무 느린 것**이었습니다. 기본 50%에서는 0.3 rad/s였습니다.
- 순정 컨트롤러(webpadd)는 `turn_speed` 1.0(`/etc/robot/robotd.controls.json`)까지 보냅니다.
- 수정: `MAX_TURN` 0.6 → 1.0, 회전은 속도 막대와 상관없이 최소 0.6배(`TURN_MIN_SCALE`). 걷기 속도는 그대로입니다.
- 학습 쪽 참고: 걷기 모델(`velocity.onnx`)은 0.3 rad/s 이하의 제자리 회전에서 몸을 거의 돌리지 못하는 것으로 보입니다(사용자 관찰, 회전 각도는 재지 않음).

### 알아 둘 것

- `fleet.py`가 연결되어 있으면 조종권을 잡고 있어서, 로봇에서 `robotctl robot relax`가 `another control source owns the robot`로 거절됩니다. 같은 일이 Studio 웹 화면(8081)이 열려 있을 때도 있었습니다. 비상시 힘 풀기는 화면의 "쉬기"나 전원 끄기.
- 방향: 로봇에 지자기 센서가 없습니다(`duck-ipc-proto`의 `OdomState` 설명). `robot.state`의 `odom.yaw`(= IMU yaw)는 켤 때 임의로 정해진 기준에서의 상대 방향이라 동서남북은 알 수 없습니다.
- 서 있기만 해도 무릎이 빨리 뜨거워지는 문제는 2대째에도 해당될 수 있습니다. 1번은 이날 저녁에도 오른쪽 무릎 72°C까지 올랐습니다. 2번은 처음 시험 때 34°C였고 따로 점검하지 않았습니다.
