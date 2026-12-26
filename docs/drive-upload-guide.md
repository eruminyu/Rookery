# Google Drive 업로드 가이드

## 개요

끝난 녹화와 VOD를 본인의 Google Drive에 자동으로 올립니다. 기본은 꺼져 있습니다.

- `.ts`, `.mp4`, `.mkv` 파일을 한 번에 하나씩, 오래된 것부터 올립니다. 채팅 기록과 X Spaces 음성(`.m4a`)은 올리지 않습니다.
- 올린 뒤 크기와 MD5가 원본과 같은지 확인합니다. **원본은 지우지 않습니다.**
- 저장 폴더의 구조를 그대로 따릅니다. Drive에서 파일을 옮기거나 이름을 바꿔도 다시 올리지 않습니다.
- Drive의 같은 위치에 내용이 다른 파일이 있으면 덮어쓰지 않고 실패로 표시합니다.

---

## 1단계: rclone 넣기

전송은 [rclone](https://rclone.org/downloads/)이 맡습니다. **1.76 이상**을 내려받아 압축을 풀고 실행 파일 하나만 넣습니다.

| 실행 방식 | 넣을 위치 |
|---|---|
| Windows exe, zip | `Rookery.exe` 옆 `bin\rclone.exe` |
| Linux, macOS, 소스 실행 | 설치 폴더의 `bin/rclone` |

PATH에 설치한 rclone도 찾지만 `bin/`을 먼저 봅니다. 다른 곳에 두었다면 `.env`의 `RCLONE_PATH`에 경로를 적습니다.

## 2단계: Google 클라이언트 ID 만들기

rclone 사용자가 함께 쓰던 공용 ID는 2026년 중에 중단된다고 공지되어, 본인의 ID가 필요합니다. 자세한 순서는 [rclone 문서](https://rclone.org/drive/#making-your-own-client-id)에 있습니다.

1. [Google Cloud Console](https://console.cloud.google.com/)에서 프로젝트를 만들고 **Google Drive API**를 켭니다.
2. OAuth 동의 화면을 **외부(External)** 로 만들고, Data Access에서 `https://www.googleapis.com/auth/drive` 범위를 추가합니다.
3. **데스크톱 앱** 유형의 OAuth 클라이언트를 만들고 클라이언트 ID와 비밀번호(client secret)를 적어 둡니다.
4. Audience에서 **앱 게시(PUBLISH APP)** 를 누릅니다. "테스트" 상태로 두면 로그인이 일주일 뒤 만료됩니다.

## 3단계: 로그인

**앱을 실행하는 계정으로** rclone을 실행합니다. 로그인 정보는 그 계정의 rclone 설정 파일에만 저장됩니다.

```bash
# Windows (Rookery.exe가 있는 폴더에서)
bin\rclone.exe config

# Linux (설치 폴더에서. 서비스가 root로 실행 중이면 앞에 sudo를 붙입니다)
./bin/rclone config
```

> 서비스를 실행하는 계정은 `systemctl show -p User rookery`로 확인합니다.

질문에는 이렇게 답합니다.

| 질문 | 답 |
|---|---|
| `n/s/q>` | `n` |
| `name>` | `gdrive` |
| `Storage>` | `drive` |
| `client_id>`, `client_secret>` | 2단계에서 적어 둔 값 |
| `scope>` | `1` |
| `Use web browser to automatically authenticate…` | 이 PC에 브라우저가 있으면 `y`, 화면이 없는 서버면 `n` |
| 나머지 | Enter |

`n`을 고르면 `rclone authorize …` 명령이 나옵니다. 브라우저가 있는 다른 PC에서 그 명령을 실행하고, 나온 결과를 서버에 붙여 넣습니다.

마지막으로 `rclone about gdrive:`를 같은 방법으로 실행해 남은 용량이 나오는지 확인합니다.

## 4단계: 켜기

1. **설정 → 업로드**에서 Drive 이름에 `gdrive:`를 적습니다. 특정 폴더 안에 올리려면 `gdrive:녹화`처럼 폴더를 붙입니다.
2. **자동 업로드**를 켜고 저장합니다. 저장할 때 로그인되는지 확인하고, 안 되면 이유를 보여 주고 아무것도 바꾸지 않습니다.

> 켜면 **저장 폴더에 이미 있는 영상도** 올리기 시작합니다. Drive에 같은 파일이 있으면 다시 올리지 않습니다.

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

| 화면의 안내 | 할 일 |
|---|---|
| rclone을 찾을 수 없습니다 | 1단계의 위치에 실행 파일이 있는지 확인합니다. |
| rclone이 오래되었습니다 | 1.76 이상을 `bin/`에 넣습니다. PATH의 rclone은 바꾸지 않아도 됩니다. |
| 저장소가 없습니다 | 다른 계정으로 로그인했을 수 있습니다. 앱을 실행하는 계정으로 3단계를 다시 합니다. |
| Google 로그인이 만료되었습니다 | `rclone config reconnect gdrive:`를 실행한 뒤 **다시 시작**을 누릅니다. 일주일마다 반복되면 2단계의 앱 게시를 확인합니다. |
| 클라이언트 ID나 비밀번호가 맞지 않습니다 | `rclone config`에서 `e`(수정)로 값을 고칩니다. |
| 내용이 다른 파일이 있어 덮어쓰지 않았습니다 | Drive의 그 파일을 옮기거나 이름을 바꾼 뒤 **지금 다시 시도**를 누릅니다. |
