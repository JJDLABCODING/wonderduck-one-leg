# WonderDuck 한 발 서기 (one_leg)

왼발을 약 3cm 들고 오른발로 서는 동작입니다. 로봇의 기본 동작은 지우지 않고 **추가**합니다.
시뮬레이터에서만 시험했습니다. **실제 로봇에서는 아직 시험하지 않았습니다.**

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
