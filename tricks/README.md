# 내려받은 동작 6가지 넣기

로봇의 기본 동작은 지우지 않고 **추가**합니다. 한 번 넣으면 껐다 켜도 남도록 설정에 저장됩니다. 넣기만 하고 실행은 하지 않습니다.

**이 설치 프로그램은 로봇 설정의 사본과 시뮬레이터에서만 시험했습니다. 실제 로봇에서는 아직 실행하지 않았습니다.**

| 이름 | 동작 | 시간 | 실물 기록(만든 사람) | 준비 |
|---|---|---|---|---|
| `forward_roll` | 앞구르기 | 3초 | 푹신한 바닥에서 1번 성공 | 매트, 앞으로 0.5m |
| `moonwalk` | 문워크 | 5초 + 멈추기 1.5초 | 없음 | 매끈하고 단단한 바닥, 뒤로 1m |
| `run` | 달리기 | 2초 + 멈추기 1.5초 | 없음 | 앞으로 3m 이상. 모터가 빨리 뜨거워짐 |
| `cartwheel` | 옆돌기 | 1초 | 없음 | 두꺼운 매트, 오른쪽 1m. 머리 충격이 몸무게의 5~8배 |
| `breakdance` | 브레이크 댄스 | 3초 | 없음 | 두꺼운 매트, 사방 1m. 충격 8~13배, **고장 위험 큼** |
| `front_flip` | 공중제비 | 1초 | 없음 | 두꺼운 매트, 사방 0.5m. 머리 충격 10~15배, **고장 위험 가장 큼** |

## 0. 먼저 무릎 점검
이 로봇은 서 있기만 해도 무릎이 뜨거워졌습니다. 원인을 찾기 전에는 **어떤 동작도 실행하지 마세요.** 점검 방법은 [위 폴더의 README](../README.md) 0번.

## 1. 로봇에 복사 (노트북에서)
```
scp -r tricks wonderduck@<로봇 주소>:/home/wonderduck/
ssh wonderduck@<로봇 주소>
```

## 2. 한 발 서기 빼기 (들어 있을 때만)
로봇을 **앉힌 뒤**:
```
sudo python3 /home/wonderduck/one_leg_install.py remove
```

## 3. 확인하고 넣기
```
python3 /home/wonderduck/tricks/tricks_install.py check all
sudo python3 /home/wonderduck/tricks/tricks_install.py install all
```
- 로봇이 **앉아 있어야** 합니다. 중간에 `yes`를 입력합니다.
- 일부만 넣기: `install forward_roll moonwalk` (전에 넣은 목록을 대신함)
- 로봇 프로그램이 안 켜지면 자동으로 원래 설정으로 되돌립니다.
- 넣은 뒤 **기본 서기와 걷기가 전처럼 되는지** 먼저 봅니다.

## 4. 실행
푹신한 매트, 배터리 7.4V 이상, 무릎 40°C 이하, 두 발로 2초 이상 가만히 선 상태에서:
```
python3 /home/wonderduck/tricks/tricks_install.py list
```
`list`에 동작마다 실행 명령이 나옵니다(이름이 `custom_...` 번호로 등록됩니다). **1대용 조종 프로그램 `DuckControl`의 "추가한 동작" 드롭박스에서 골라 실행하는 것이 가장 쉽습니다.** 앞구르기, 브레이크 댄스, 문워크(3초)는 이 설치 없이 그 프로그램의 "모델 관리"에서 바로 넣을 수도 있습니다.

- 권장 순서: `forward_roll` 1번 → 앉혀서 식히고 상태 확인 → `moonwalk` → `run`. 나머지는 권하지 않습니다.
- 동작 중에는 **넘어짐 보호가 꺼집니다.** 구르고 도는 동작은 손으로 받치지 말고 떨어져 있으세요.
- 급할 때(힘이 풀려 주저앉음): `/home/wonderduck/wonderduck/bin/robotctl robot relax --yes`
- `no skill named ...`가 나오면 안 불러와진 것입니다. 목록에 보이는 것만으로는 알 수 없습니다.

## 5. 빼기 / 업데이트 뒤
```
sudo python3 /home/wonderduck/tricks/tricks_install.py remove
```
로봇 소프트웨어를 업데이트했으면 `remove` 뒤에 `install`을 다시 합니다. 로봇이 여러 대면 한 대씩 따로 넣습니다.

## 출처
- `forward_roll`: https://huggingface.co/vplanes/wonderduck-policies (Apache-2.0)
- 나머지: https://github.com/dabeet-sharma/WonderDuck-Playground (Apache-2.0)
