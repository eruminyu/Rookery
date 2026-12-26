# Google Drive 업로드 가이드

## 개요

끝난 녹화와 VOD를 본인의 Google Drive에 자동으로 올립니다. 기본은 꺼져 있습니다.

- `.ts`, `.mp4`, `.mkv` 파일을 한 번에 하나씩, 오래된 것부터 올립니다. 채팅 기록과 X Spaces 음성(`.m4a`)은 올리지 않습니다.
- 올린 뒤 크기와 MD5가 원본과 같은지 확인합니다. **원본은 지우지 않습니다.**
- 저장 폴더의 구조를 그대로 따릅니다. Drive에서 파일을 옮기거나 이름을 바꿔도 다시 올리지 않습니다.
- Drive의 같은 위치에 내용이 다른 파일이 있으면 덮어쓰지 않고 실패로 표시합니다.

---

## 켜는 방법

전송은 [rclone](https://rclone.org/)이라는 프로그램이 맡습니다. 처음 한 번만 본인의 Drive를 rclone에 등록하면 됩니다. 이미 등록해 둔 Drive가 있으면 2단계에서 그 이름을 적고 저장하면 끝입니다.

### 1단계: Google 클라이언트 ID 만들기 (권장)

rclone이 Drive에 접속할 때 쓰는 ID이고 무료입니다.

건너뛰고 2단계부터 하면 rclone 사용자가 함께 쓰는 공용 ID로 연결됩니다. 다만 Google이 [앱마다 새 사용자가 늘어나는 속도를 제한](https://support.google.com/cloud/answer/9028764)해서 공용 ID로는 로그인이 막힐 수 있고, [2027년 4월 1일부터는 속도도 크게 제한됩니다](https://forum.rclone.org/t/google-drive-and-google-photos-users-action-required/54005/28). 나중에 1단계를 하고 3단계의 명령을 다시 실행하면 본인 ID로 바뀌고, 이미 올린 파일은 다시 올리지 않습니다.

1. **Drive를 쓸 Google 계정으로** [개인용(Personal) 앱 만들기](https://console.cloud.google.com/auth/overview/personal)를 엽니다. 여기서 만든 ID로는 이 계정만 로그인할 수 있습니다.
2. 새 프로젝트를 만들고, 앱 유형은 **데스크톱 앱**(Desktop app)으로 고릅니다. 약관에 동의하고 계속합니다.
3. 나온 **클라이언트 ID**와 **클라이언트 비밀번호**(client secret)를 적어 둡니다. 비밀번호는 창을 닫으면 다시 볼 수 없습니다.
4. [Google Drive API 켜기](https://console.cloud.google.com/apis/enableflow;apiid=drive.googleapis.com)를 열어, 방금 만든 프로젝트(이름을 바꾸지 않았으면 `personal-mode-app`)를 고르고 켭니다.

### 2단계: 앱에서 켜기

1. **설정 → 업로드**에서 **자동 업로드**를 켭니다.
2. Drive 이름에 `gdrive:Rookery`를 적습니다. `gdrive`는 3단계에서 등록할 이름이고, `Rookery`는 올릴 폴더입니다. 폴더는 바꿔도 되고, 없으면 새로 만듭니다.
3. 저장합니다. 앱이 rclone(약 30MB)을 `bin` 폴더에 내려받은 뒤 "**rclone에 등록되지 않은 이름입니다**"라고 알려 줍니다. 아직 등록하지 않았으니 정상입니다.

### 3단계: 내 Drive 등록하기

아래 명령을 실행합니다. **1단계에서 ID를 만들었으면** 명령 끝에 한 칸 띄우고 `client_id=클라이언트ID client_secret=비밀번호`를 이어 적습니다. 두 값은 1단계에서 적어 둔 것으로 바꿉니다.

Windows는 `Rookery.exe`가 있는 폴더의 주소창에 `cmd`를 입력해서 연 창에서 실행합니다.

```bat
bin\rclone.exe config create gdrive drive scope=drive --no-output
```

Linux와 macOS는 설치 폴더에서 실행합니다. 서버라면 [아래 설명](#linux-서버에서-3단계를-할-때)을 먼저 보세요.

```bash
./bin/rclone config create gdrive drive scope=drive --no-output
```

브라우저가 열리면 Drive를 쓸 계정으로 로그인해 허용합니다. 1단계에서 ID를 만들었으면 그때와 같은 계정이어야 합니다. 명령을 실행한 창의 마지막 줄에 `Got code`가 나오면 등록된 것입니다. 앱으로 돌아가 **다시 저장**하면 Drive에 접속되는지 확인하고 올리기 시작합니다.

> 켜면 **저장 폴더에 이미 있는 영상도** 올리기 시작합니다. 올릴 폴더에 같은 파일이 있으면 다시 올리지 않습니다.

### Linux 서버에서 3단계를 할 때

로그인 정보는 명령을 실행한 계정에 저장되므로, **서비스를 실행하는 계정**으로 해야 합니다. `systemctl show -p User rookery`에 `User=root`가 나오면 `sudo -i`로 root가 된 뒤 설치 폴더로 가서 실행합니다.

서버에 화면이 없으면 PC에서 아래처럼 접속해 그 창에서 3단계의 명령을 실행합니다. 브라우저를 열 수 없다는 `ERROR`와 함께 `http://127.0.0.1:53682/auth?state=…` 주소가 나오면 정상입니다. 그 주소를 PC의 브라우저로 엽니다.

```bash
ssh -L 53682:localhost:53682 사용자@서버주소
```

### 알아 둘 점

| 항목 | 내용 |
|---|---|
| 로그인 정보 | rclone의 설정 파일에만 저장합니다. Windows는 `%APPDATA%\rclone\rclone.conf`, Linux와 macOS는 `~/.config/rclone/rclone.conf`입니다. 이 파일이 있으면 Drive 전체에 접근할 수 있으니 다른 사람에게 주지 마세요. |
| 권한 | 명령의 `scope=drive`는 Drive 전체를 보고 바꿀 수 있는 권한입니다. `scope=drive.file`로 바꾸면 rclone이 올린 파일만 볼 수 있습니다. 대신 Drive에 이미 있던 폴더와 영상은 보이지 않아, 같은 이름의 폴더가 하나 더 생기고 같은 영상도 다시 올립니다. |
| rclone | PATH에 1.76 이상이 설치되어 있으면 내려받지 않고 그것을 씁니다. 이때는 명령의 `bin\rclone.exe`나 `./bin/rclone` 대신 `rclone`을 적습니다. 다른 곳에 있는 rclone을 쓰려면 `.env`의 `RCLONE_PATH`에 경로를 적습니다. |
| 연결 끊기 | 자동 업로드를 끄고 `bin\rclone.exe config delete gdrive`(Linux, macOS는 `./bin/rclone …`)를 실행합니다. Google에 남은 권한은 Google 계정의 [연결된 앱](https://myaccount.google.com/linkedapps)에서 없앱니다. |

---

## 동작 방식

| 항목 | 내용 |
|---|---|
| 하루 최대 용량 | 최근 24시간에 보낸 양이 한도에 이르면 기다렸다가 이어서 올립니다. [Google의 한도](https://developers.google.com/workspace/drive/api/guides/limits)(하루 750GB)보다 작은 700GB가 기본입니다. |
| 최대 업로드 속도 | 기본은 무제한입니다. 녹화 중에 인터넷이 부족하면 낮춥니다. |
| 저장 폴더 확인 | 앱을 켤 때와 매일 오전 9시에 빠진 파일을 찾습니다. 바뀐 지 15분이 지난 파일만 대상입니다. |
| 연결이 끊겼을 때 | 1분, 5분, 30분, 30분 뒤에 다시 시도합니다. 그래도 안 되면 그 파일은 하루 뒤로 미룹니다. |
| 사람이 고쳐야 할 때 | Drive 용량 부족이나 로그인 만료처럼 기다려도 풀리지 않으면 업로드를 멈추고 알립니다. 해결한 뒤 **다시 시작**을 누릅니다. |
| 일시정지 | 다시 시작할 때까지 유지되며 앱을 다시 켜도 멈춰 있습니다. |
| Discord 알림 | 정지·실패했을 때와 하루 요약을 보냅니다. 알림 종류를 직접 골라 쓰고 있었다면 **설정 → 알림**에서 새 종류 두 개를 켜야 합니다. |

Linux에서 서비스를 root로 실행하면 rclone을 앱과 분리하고 메모리를 1GB까지만 쓰게 합니다. rclone이 메모리 부족으로 죽어도 녹화는 계속됩니다. root가 아니면 분리할 수 없어 메모리를 적게 쓰는 방식으로 올립니다.

## 문제 해결

| 보이는 말 | 할 일 |
|---|---|
| rclone에 등록되지 않은 이름입니다 | 3단계를 합니다. 이미 했다면 다른 계정으로 실행한 것입니다. 앱을 실행하는 계정으로 다시 합니다. |
| Google 로그인이 끝나지 않았습니다 | 3단계의 명령을 다시 실행합니다. 브라우저에 `Success!`가 나와도 창에 `invalid_client`가 보이면 클라이언트 ID나 비밀번호가 틀린 것입니다. 비밀번호를 적어 두지 않았으면 1단계부터 다시 합니다. |
| Google 로그인이 만료되었습니다 | 3단계와 같은 방법으로 `bin\rclone.exe config reconnect gdrive:`(Linux, macOS는 `./bin/rclone …`)를 실행하고, 질문에는 모두 Enter를 누릅니다. 다시 로그인한 뒤 앱에서 **다시 시작**을 누릅니다. |
| Google이 클라이언트 ID를 받지 않습니다 | ID나 비밀번호가 Google에서 지워진 것입니다. 6개월 동안 쓰지 않은 ID는 [Google이 지웁니다](https://support.google.com/cloud/answer/15549257). 1단계부터 다시 합니다. |
| `rateLimitExceeded`, `userRateLimitExceeded` | 잠시 뒤 저절로 다시 시도합니다. 1단계를 건너뛰었는데 자주 나오거나 업로드가 계속 느리면 공용 ID의 속도 제한일 수 있습니다. 1단계를 하고 3단계의 명령을 다시 실행합니다. |
| Google Drive API가 꺼져 있습니다 | 1단계의 4번에서 ID를 만든 프로젝트를 골라 켭니다. |
| `rate_limit_exceeded` (Google 페이지) | 공용 ID로 새로 로그인하는 사람이 한도를 넘은 것입니다. 1단계를 하고 3단계의 명령을 다시 실행합니다. |
| `client_user_mismatch` (Google 페이지) | 1단계에서 ID를 만든 계정으로 로그인합니다. |
| rclone을 내려받지 못했습니다 | 인터넷 연결을 확인합니다. `downloads.rclone.org`를 막는 곳이라면 [rclone](https://rclone.org/downloads/) 1.76 이상을 다른 곳에서 받아 압축을 풀고 실행 파일만 `bin` 폴더에 넣습니다. |
| rclone은 자동으로 받을 수 없습니다 | 위와 같은 방법으로 직접 넣습니다. |
| rclone이 오래되었습니다 | `RCLONE_PATH`에 적은 rclone이 1.76보다 낮습니다. 새 버전으로 바꾸거나 그 줄을 지웁니다. |
| 내용이 다른 파일이 있어 덮어쓰지 않았습니다 | Drive의 그 파일을 옮기거나 이름을 바꾼 뒤 **지금 다시 시도**를 누릅니다. |

개인용으로 ID를 만들 수 없는 계정이라면 [rclone 문서](https://rclone.org/drive/#making-your-own-client-id)의 순서대로 만듭니다. 마지막에 **앱 게시**(PUBLISH APP)까지 해야 합니다. 테스트 상태로 두면 로그인이 일주일 뒤 만료됩니다. 게시할 때 Google이 홈페이지와 개인정보 처리방침 주소를 요구할 수 있습니다.
