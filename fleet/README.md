# 오리 통합 조종 (최대 7대)

파이썬 3.10 이상과 `websockets`가 필요하다. 이 폴더(`fleet`)에서 실행한다.

```
python -m pip install "websockets>=15,<16"
```

| 할 일 | 명령 |
|---|---|
| 가짜 로봇 7대로 연습 | 터미널 두 개에서 `python fake_robots.py` 와 `python fleet.py --robots robots_fake.json` |
| 실제 로봇 | `python fleet.py` 실행 후 화면의 "설정"에 로봇 주소 입력 (`robots.json`에 저장. `"port"`는 조종 화면 포트, 사용 중이면 다음 9개 중 빈 포트) |
| 윈도우 exe 만들기 | `python -m pip install pyinstaller` 후 `python build_windows.py` → `release/DuckFleet_windows.zip` |
| 자동 시험 (약 45초) | `python test_fleet.py` (다른 포트를 써서 켜 둔 화면에 영향 없음) |

윈도우 exe(`release/DuckFleet_windows.zip`)는 파이썬 없이 켜진다. exe에는 화면, 인사/양해 소리, 만들 때의 `robots.json`이 들어 있고, 켜면 브라우저가 자동으로 열린다. 화면에서 주소를 바꾸면 exe 옆에 `robots.json`이 생기고 그 뒤로는 그것을 쓴다. 쓰는 법은 `사용법.txt`.

끌 때는 터미널에서 Ctrl+C. 학습 PC에서는 `python` 대신 `../../wonderduck_rl/.venv/bin/python`을 쓴다.

- 조종 화면 http://localhost:8770, 가짜 로봇 구경 http://localhost:8771
- 로봇마다 `ws://주소:8081/control`에 연결한다(로봇의 webpadd). 규칙은 공개 코드 wonderduck_studio에서 읽었다. **실제 로봇과는 아직 연결해 보지 않음.**
- 최고 속도는 `fleet.py`의 `MAX_SPEED`(0.20 m/s), `MAX_TURN`(0.6 rad/s).
- 프로그램을 켠 컴퓨터에서만 열린다. 로봇과 같은 와이파이에 있어야 한다. 로봇의 조종 통로에는 비밀번호 확인이 없는 것으로 보이니 전용 와이파이를 쓴다.
- 전체 정지는 걷기와 동작만 멈춘다. 관절 힘을 풀려면 "쉬기".

## 실제 로봇 첫 연결 순서

1. 로봇 1대만, 오른쪽 무릎 점검을 통과한 뒤. 넓은 바닥, 로봇 옆에 사람.
2. 주소를 넣고 연결, 배터리, 온도가 보이는지 확인. 아무것도 누르지 않는다.
3. 꽥 → 끄덕 꽥꽥꽥 → 앉기 → 일어서기 → 쉬기.
4. 가장 느린 속도로 한 걸음, 손 떼기, 전체 정지.
5. 걷는 중에 PC의 와이파이를 꺼서 로봇이 스스로 멈추는지 확인.
6. 통과하면 2대, 그다음 전체.

## 노트북 Claude에게

- 실제 로봇을 움직이는 단추는 사용자가 로봇 옆에 있다고 말한 뒤에만 누르게 한다. 여러 대는 위 순서를 통과한 뒤에.
- 연결이 안 되면 로봇에서 `systemctl status webpadd`와 포트 8081을 본다. 로봇 버전(`4405068`)이 읽은 코드와 달라 명령 형식이 안 맞을 수 있다. 화면에 나온 거절 문구를 그대로 기록한다.
- 결과(연결 여부, 지연, 정지까지 걸린 느낌, 거절 문구)는 저장소의 `RESULT.md`에 적는다. 로봇 주소와 와이파이 이름은 적지 않는다.
