# Rookery

![Version](https://img.shields.io/badge/version-2.1.0-13d9a3)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.109+-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=111827)
![License](https://img.shields.io/badge/license-MIT-64748B)

치지직, TwitCasting, X Spaces, YouTube 라이브를 한 화면에서 감시하고 자동 녹화하는 개인용 미디어 아카이빙 워크스페이스입니다. VOD 다운로드, 채팅 보관, 통계, 시스템 로그, Discord 알림과 Google Drive 업로드까지 하나의 웹 UI에서 관리합니다.

> 이 프로젝트는 개인 소장 용도로 제작되었습니다. 사용자는 각 플랫폼의 약관과 저작권법을 확인하고 준수해야 합니다.

## 바로가기

| 하려는 일 | 읽을 곳 |
|---|---|
| **설치** | [Windows](#windows) · [윈도우가 실행을 막을 때](#윈도우가-실행을-막을-때) · [Linux / macOS](#linux--macos) · [소스에서 실행](#소스에서-실행) |
| **업데이트** | [업데이트 방법](#업데이트) · [변경 이력](docs/CHANGELOG.md) |
| **플랫폼 연결** | [치지직](#치지직) · [TwitCasting](#twitcasting) · [X Spaces](#x-spaces) · [YouTube](#youtube) |
| **Google Drive 업로드** | [내 계정으로 연결하기](#google-drive) · [자세한 가이드](docs/drive-upload-guide.md) |
| **Discord** | [알림 설정](#discord) · [명령 목록](#discord-알림) |
| **문제가 생겼을 때** | [문제 해결](#문제-해결) · [설정과 데이터 위치](#설정과-데이터) |

## 최신 UI

아래 이미지는 v2.0.0을 실제로 운영 중인 화면입니다. 채널명 일부는 가려두었습니다.

### Live Dashboard

여러 채널의 라이브 상태와 녹화 여부를 한 화면에서 확인하고 제어합니다.

![Rookery Live Dashboard](assets/screenshots/dashboard-latest.jpg)

### 알림 설정 — Webhook 우선

Discord 채널 설정에서 URL 하나만 복사하면 모든 알림이 동작합니다.
Bot은 원격 제어가 필요할 때만 펼치는 선택 항목입니다.

![Rookery 알림 설정](assets/screenshots/notifications-latest.jpg)

### VOD Downloader

치지직 VOD·클립과 yt-dlp가 지원하는 외부 영상을 대기열로 관리합니다.

![Rookery VOD Downloader](assets/screenshots/vod-downloader-latest.jpg)

## v2.0.0에서 달라진 것

- **이름이 `Signal-Recorder`에서 `Rookery`로 바뀌었습니다.** 저장소 주소도 함께 바뀌었으며,
  DB 파일·systemd 유닛·설치 경로는 업데이트 시 자동으로 이전됩니다
- **설치·실행·업데이트가 한 줄로 통합되었습니다.** 흩어져 있던 스크립트 8개를 `scripts/manage.sh`
  하나로 합쳤고, 설치 후에는 `rookery` 명령으로 관리합니다
- **알림 설정이 Webhook 우선으로 바뀌었습니다.** 봇을 만들지 않아도 URL 하나면 모든 알림이 동작합니다
- **Discord 봇 명령에 권한 검사가 추가되었습니다.** 이전에는 봇이 초대된 서버의 누구나 녹화를
  제어할 수 있었습니다. 이제 허용 사용자·채널을 지정합니다
- **Discord 명령이 슬래시 커맨드 전용이 되었습니다.** `!` 프리픽스 명령이 사라진 대신
  Message Content Intent를 켤 필요가 없습니다

자세한 내용은 [변경 이력](docs/CHANGELOG.md)과 [릴리즈 페이지](https://github.com/eruminyu/Rookery/releases)를 참고하세요.

## 화면과 사용성

- 방송 제어 화면에 맞춘 다크 컨트롤룸 디자인과 반응형 사이드바
- 공통 페이지 헤더, 상태 배지, 지표 카드, 빈 상태 및 확인 모달로 일관된 화면 구성
- `Ctrl + K` 명령 팔레트, 앱 알림 센터, 진행 중 다운로드 요약
- 대시보드의 카드/리스트 보기, 상태·태그 필터, 전체 즉시 스캔과 전체 중지
- 채널 카드의 그립 핸들을 잡아 원하는 위치로 이동하는 사용자 지정 정렬
- 마우스·터치 드래그뿐 아니라 핸들 포커스 후 방향키로도 채널 순서 변경
- 설정을 일반, 다운로드, 업로드, 인증, 알림, 외관, 시스템, 정보의 8개 탭으로 분리
- 페이지 타이틀, 파비콘, 포인트 컬러를 브라우저별로 사용자 지정

> 채널 순서는 현재 브라우저의 로컬 저장소에 보관되므로 새로고침 후에도 유지됩니다. 다른 브라우저나 기기와 자동 동기화되지는 않습니다.

## 핵심 기능

### 멀티 플랫폼 라이브 녹화

| 플랫폼 | 라이브 감시·녹화 | 부가 기능 | 준비 사항 |
|---|:---:|---|---|
| 치지직 | ✅ | 채팅 JSONL, VOD·클립 다운로드 | 일반 방송은 바로 사용, 연령 제한·고화질은 네이버 쿠키 권장 |
| TwitCasting | ✅ | 과거 방송 조회·다운로드 | Client ID / Client Secret |
| X Spaces | ✅ | master URL 자동 백업, 수동 캡처·M4A 다운로드 | Netscape 형식 X 쿠키 파일 |
| YouTube | ✅ | 라이브 감시, yt-dlp 기반 외부 영상 다운로드 | 기본 기능은 별도 인증 없음, 연령 제한·멤버십 영상은 로그인 쿠키 |

- 등록 채널의 방송 시작을 감지해 자동 녹화
- 채널별 자동 녹화 전환과 수동 시작·중지
- 연결이 끊기면 설정한 횟수만큼 자동 재시도
- 최고 화질, 1080p, 720p, 480p 선택
- 라이브는 TS 권장, MKV 및 MP4 선택 가능
- 녹화·치지직 VOD·외부 URL의 저장 경로를 각각 분리 가능

라이브 녹화는 어느 포맷을 고르든 도중에 끊겨도 그때까지 받은 구간을 재생할 수 있게 저장합니다. 기본값은 TS입니다.

### VOD 다운로드 큐

- 치지직 VOD·클립과 yt-dlp가 지원하는 외부 영상 URL 추가
- 여러 작업의 동시 다운로드 수, 기본 화질, 포맷, 속도 제한 설정
- 드래그 앤 드롭으로 대기열 우선순위 변경
- 일시정지, 재개, 취소, 실패 작업 재시도
- 완료 파일 위치 열기 및 완료·오류 작업 일괄 정리
- 중단된 `.part` 파일 보관 여부 선택

### X Spaces와 아카이브

- X Space URL 또는 캡처된 `master_playlist.m3u8` URL로 오디오 저장
- 감지한 master URL을 `{다운로드 경로}/x_spaces_urls/`에 텍스트 파일로 백업
- TwitCasting 채널의 과거 방송 목록 조회 및 다운로드
- Discord 명령을 이용한 Space 수동 캡처와 다운로드

### 채팅, 통계, 로그

- 녹화 중 치지직 채팅을 JSONL 파일로 자동 보관
- 채널·날짜별 파일 탐색, 메시지 검색, 닉네임 필터, 페이지 이동과 원본 다운로드
- 총 녹화 시간·용량, VOD 완료 수, 채널별 통계와 최근 세션 표시
- 실시간 `service.log`와 일자별 로그 파일 조회
- 로그 검색, 100/500/1000줄 또는 전체 조회, 5초 자동 갱신과 자동 스크롤
- 채팅 로그, 지난 시스템 로그, 녹화 이력을 골라서 삭제 (녹화 파일은 유지)

### Google Drive 업로드

- 끝난 녹화와 VOD를 본인의 Google Drive에 하나씩 자동 업로드하고 크기와 MD5 확인
- 저장 폴더에 이미 있는 영상도 오래된 것부터 업로드
- 하루 최대 용량과 속도 제한, 일시정지, 실패한 파일 재시도
- 원본은 지우지 않으며, Drive에서 파일을 옮기거나 이름을 바꿔도 다시 올리지 않음

기본은 꺼져 있습니다. 쓰려면 처음 한 번 본인의 Google 계정으로 로그인해 Drive를 연결합니다. 방법은 [Google Drive 연결](#google-drive)에 있습니다.

### Discord 알림

- 녹화 시작·완료·실패, 다운로드 완료 등 이벤트별 수신 설정
- Discord Bot 또는 Webhook 단독 사용
- Bot 장애 시 Webhook 폴백
- 알림별 멘션 대상과 유효 시간(TTL) 설정
- 전송 대기·성공·폐기·만료 상태 확인 및 테스트 발송

지원하는 주요 Bot 명령은 다음과 같습니다.

| 명령 | 설명 |
|---|---|
| `/status` | 현재 녹화 상태 |
| `/list` | 등록 채널 목록 |
| `/start <채널ID>` | 녹화 시작 및 자동 녹화 활성화. ID가 같은 채널이 있으면 `플랫폼:ID`로 지정 |
| `/stop <채널ID>` | 녹화 중지 및 자동 녹화 비활성화. ID가 같은 채널이 있으면 `플랫폼:ID`로 지정 |
| `/rescan` | 모든 채널 즉시 스캔 |
| `/spaces` | 캡처된 Space 목록 |
| `/capture-space <핸들>` | Space URL 즉시 캡처 |
| `/download-space <URL>` | Space 또는 master URL 다운로드 |
| `/diag` | 알림 큐와 전송 채널 상태 진단 |
| `/notify-test` | 알림 채널로 테스트 알림 발송 |

명령을 실행할 수 있는 사용자와 채널은 설정 → 알림 탭에서 제한할 수 있습니다.
아무것도 지정하지 않으면 알림 채널에서만 동작하며, 알림 채널조차 없으면 모든 명령이 거부됩니다.

## 화면 구성

| 화면 | 용도 |
|---|---|
| Live Dashboard | 채널 추가, 상태 확인, 필터, 순서 변경, 녹화 제어 |
| VOD Downloader | 다운로드 작업 추가와 큐 관리 |
| X Spaces | Space URL 또는 master URL 오디오 다운로드 |
| Chat Logs | 저장된 채팅 탐색, 검색, 삭제 |
| Statistics | 녹화·저장 공간·채널별 통계와 이력 관리 |
| System Logs | 서비스 로그 검색과 실시간 추적, 지난 로그 삭제 |
| Settings | 저장 경로, 포맷, 업로드, 인증, 알림, 외관, 업데이트 관리 |

## 설치

### Windows

Python을 별도로 설치하지 않고 사용할 수 있는 방법입니다. [Releases](https://github.com/eruminyu/Rookery/releases)에서 최신 버전의 둘 중 하나를 받습니다. 기능은 같습니다.

| 받을 파일 | 고르는 기준 |
|---|---|
| `Rookery-v{버전}-windows-x64.exe` | 보통은 이것을 받으세요. 파일 하나로 실행됩니다. |
| `Rookery-v{버전}-windows-x64.zip` | 윈도우 11의 **스마트 앱 컨트롤**이 exe를 차단하면 받으세요. 압축을 푼 폴더 안의 `Rookery.exe`를 실행합니다. |

1. 받은 exe나 압축을 푼 폴더의 `Rookery.exe`를 열고 의존성 안내를 따릅니다.
2. 자동으로 열리는 브라우저 또는 `http://localhost:8000`에 접속합니다.

앱이 `Rookery.exe` 옆 `bin/`에 둔 yt-dlp는 나온 지 30일이 지나면 자동으로 최신 버전으로 바뀝니다. 직접 설치해 PATH에 둔 yt-dlp는 건드리지 않습니다.

#### 윈도우가 실행을 막을 때

exe는 서명되지 않은 파일이라 처음 열 때 윈도우가 막을 수 있습니다.

- **"Windows의 PC 보호" 창이 나오면** 소스를 확인한 뒤 신뢰할 수 있을 때만 **추가 정보 → 실행**을 선택하세요.
- **"스마트 앱 컨트롤이 안전하지 않을 수 있는 앱을 차단했습니다" 창이 나오면** zip을 받으세요. 스마트 앱 컨트롤에는 앱 하나만 허용하는 방법이 없지만, zip은 파이썬 재단이 서명한 파이썬으로 앱을 실행하므로 끄지 않아도 됩니다. 그래서 zip의 `Rookery.exe`는 아이콘이 파이썬 모양이고 방화벽 창에도 Python으로 나옵니다.

### Linux / macOS

```bash
curl -fsSL https://raw.githubusercontent.com/eruminyu/Rookery/main/scripts/manage.sh | bash
```

이 한 줄이 설치와 업데이트를 모두 처리합니다. 설치되어 있지 않으면 설치하고, 이미 설치되어 있으면 최신 버전으로 갱신한 뒤 재시작합니다. 의존성 확인, 프론트엔드 빌드, 가상환경 구성, systemd 등록까지 이어집니다.

설치가 끝나면 어디서나 한 단어로 관리합니다.

```bash
rookery status     # 상태 확인
rookery update     # 최신 버전으로 갱신
rookery start      # 시작
rookery stop       # 중지
rookery logs       # 로그 실시간 보기
rookery --help     # 전체 명령
```

설치 경로는 기본이 `~/rookery`이며 `INSTALL_DIR`로 바꿀 수 있습니다.

```bash
curl -fsSL https://raw.githubusercontent.com/eruminyu/Rookery/main/scripts/manage.sh | INSTALL_DIR=/opt/rookery bash
```

자세한 내용은 [Linux 설치 가이드](docs/linux-guide.md)를 참고하세요.

### 업데이트

새 버전이 나왔는지는 **설정 → 시스템**의 **업데이트 확인**에서 볼 수 있습니다. 업데이트해도 설정과 데이터는 그대로 남습니다.

| 설치한 방법 | 업데이트하는 방법 |
|---|---|
| Windows exe | 앱을 종료하고 새 exe를 기존 exe와 같은 폴더에 둔 뒤 실행합니다. |
| Windows zip | 앱을 종료하고 기존 폴더에서 `app` 폴더만 지운 뒤 새 zip의 내용을 덮어씁니다. |
| Linux / macOS | `rookery update`를 실행합니다. |
| 소스 (Windows) | `scripts\manage.bat update`를 실행합니다. |

## 소스에서 실행

### 요구 사항

| 항목 | 요구 버전·설명 |
|---|---|
| Python | 3.11~3.13, 3.12 권장 (`backend/.python-version`) |
| Node.js | 20 이상 (22 또는 24 LTS 권장) |
| FFmpeg | 6 이상 |
| yt-dlp | Python 요구 패키지에 포함되며 실행 파일을 PATH 또는 `bin/`에서 탐색 |
| 메모리 | 2GB 이상, 여러 동시 작업은 4GB 이상 권장 |

### 설치와 프로덕션 빌드

```bash
git clone https://github.com/eruminyu/Rookery.git
cd Rookery

python -m venv backend/.venv
```

Windows PowerShell:

```powershell
backend\.venv\Scripts\python -m pip install -r backend\requirements.txt
cd frontend
npm ci
npm run build
cd ..
backend\.venv\Scripts\python backend\run.py
```

Windows에서는 `scripts\manage.bat install`이 가상환경 생성부터 빌드까지 한 번에 처리합니다. 이후 `scripts\manage.bat start`로 실행하고 `scripts\manage.bat update`로 갱신합니다.

Linux / macOS:

```bash
backend/.venv/bin/python -m pip install -r backend/requirements.txt
cd frontend
npm ci
npm run build
cd ..
backend/.venv/bin/python backend/run.py
```

`npm run build`의 결과는 `backend/app/static/`에 생성되며 FastAPI가 같은 포트에서 UI와 API를 함께 제공합니다.

> Rookery에는 로그인이 없고, `run.py`는 기본으로 같은 네트워크의 다른 기기에서도 접속을 받습니다. 이 PC에서만 쓰려면 `.env`에 `HOST=127.0.0.1`을 적으세요. `scripts\manage.bat start`는 `HOST`를 따로 정하지 않으면 이 PC에서만 접속할 수 있게 실행합니다.

### 개발 모드

터미널 두 개에서 각각 실행합니다.

```powershell
# terminal 1
backend\.venv\Scripts\python -m uvicorn app.main:app --reload --app-dir backend --timeout-graceful-shutdown 5

# terminal 2
cd frontend
npm run dev
```

- 프론트엔드: `http://localhost:3000`
- 백엔드와 API 문서: `http://localhost:8000`, `http://localhost:8000/docs`
- Windows에서는 `scripts\manage.bat dev`로 백엔드와 프론트엔드 창을 함께 열 수 있습니다.

## 첫 실행 설정

첫 실행 시 3단계 설정 마법사가 열립니다.

1. 녹화 저장 경로, 화질, 라이브 포맷 선택
2. 치지직 인증 쿠키 입력 또는 건너뛰기
3. 설정 검토 후 저장

추가 인증은 **Settings → 인증**에서 구성합니다.

### 치지직

네이버 로그인 후 브라우저 개발자 도구의 `naver.com` 쿠키에서 `NID_AUT`, `NID_SES`를 확인해 입력합니다. 쿠키는 연령 제한 방송과 로그인 기반 화질 접근에 필요할 수 있습니다.

### TwitCasting

[TwitCasting Developer](https://twitcasting.tv/developer.php)에서 앱을 등록하고 Client ID와 Client Secret을 입력합니다.

### X Spaces

`x.com`에 로그인한 브라우저의 쿠키를 Netscape 형식 `.txt` 파일로 내보내 업로드합니다. 쿠키는 만료될 수 있으므로 캡처가 실패하면 다시 발급하세요. 자세한 내용은 [X Spaces 설정 가이드](docs/x-spaces-guide.md)를 참고하세요.

### YouTube

연령 제한이나 멤버십 전용 영상을 받을 때만 필요합니다. 브라우저 로그인 창(Windows), cURL·쿠키 붙여넣기, `cookies.txt` 업로드 중 하나로 로그인 정보를 저장합니다.

### Discord

Bot 토큰과 알림 채널 ID 또는 Webhook URL 중 하나를 입력합니다. 명령은 슬래시 커맨드 전용이므로 Message Content Intent를 켤 필요가 없습니다. 알림만 필요하다면 Bot 없이 Webhook URL만 설정해도 됩니다.

### Google Drive

끝난 녹화와 VOD를 Google Drive에 자동으로 올릴 때만 필요합니다. **사용자마다 자기 Google 계정으로 로그인해 자기 Drive에 연결합니다.** 로그인 정보는 Rookery를 실행하는 컴퓨터에만 저장됩니다. 아래 순서는 처음 한 번만 하면 됩니다.

1. **Google 클라이언트 ID 만들기(권장).** 전송을 맡는 프로그램 [rclone](https://rclone.org/)이 Drive에 접속할 때 쓰는 ID이고 무료입니다. 건너뛰면 rclone 사용자가 함께 쓰는 공용 ID로 연결되지만, 로그인할 때 `rate_limit_exceeded` 오류로 막힐 수 있고 [2027년 4월 1일부터는 속도도 크게 제한됩니다](https://forum.rclone.org/t/google-drive-and-google-photos-users-action-required/54005/28). 그때는 이 단계를 하고 3번의 명령을 다시 실행하면 본인 ID로 바뀝니다.
   - Drive를 쓸 계정으로 [개인용(Personal) 앱 만들기](https://console.cloud.google.com/auth/overview/personal)를 열어 새 프로젝트를 만들고, 앱 유형은 **데스크톱 앱**(Desktop app)으로 고릅니다.
   - 나온 **클라이언트 ID**와 **클라이언트 비밀번호**(client secret)를 적어 둡니다. 비밀번호는 창을 닫으면 다시 볼 수 없습니다.
   - [Google Drive API 켜기](https://console.cloud.google.com/apis/enableflow;apiid=drive.googleapis.com)를 열어 방금 만든 프로젝트를 고르고 켭니다.
2. **앱에서 켜기.** **설정 → 업로드**에서 **자동 업로드**를 켜고, Drive 이름에 `gdrive:Rookery`를 적어 저장합니다. `Rookery`는 올릴 폴더이고 바꿔도 됩니다. 앱이 rclone(약 30MB)을 내려받은 뒤 "**rclone에 등록되지 않은 이름입니다**"라고 나오면 정상입니다.
3. **내 계정으로 로그인하기.** 아래 명령을 실행합니다. **1번에서 ID를 만들었으면** 명령 끝에 한 칸 띄우고 `client_id=클라이언트ID client_secret=비밀번호`를 이어 적습니다. 두 값은 1번에서 적어 둔 것으로 바꿉니다. 브라우저가 열리면 Drive를 쓸 계정으로 로그인해 허용합니다.

   Windows는 `Rookery.exe`가 있는 폴더의 주소창에 `cmd`를 입력해서 연 창에서 실행합니다.

   ```bat
   bin\rclone.exe config create gdrive drive scope=drive --no-output
   ```

   Linux와 macOS는 설치 폴더에서 실행합니다. 서버라면 [Linux 서버에서 로그인하는 방법](docs/drive-upload-guide.md#linux-서버에서-3단계를-할-때)을 먼저 보세요.

   ```bash
   ./bin/rclone config create gdrive drive scope=drive --no-output
   ```
4. **다시 저장하기.** 명령을 실행한 창의 마지막 줄에 `Got code`가 나오면 앱으로 돌아가 한 번 더 저장합니다. Drive에 접속되는지 확인하고 올리기 시작합니다.

켜면 저장 폴더에 이미 있는 영상도 올리고, 원본은 지우지 않습니다. 이미 rclone에 등록해 둔 Drive가 있으면 2번에서 그 이름을 적고 저장하면 끝입니다.

위 명령은 rclone에 Drive 전체를 보고 바꿀 수 있는 권한을 줍니다. 권한을 줄이는 방법, 하루 한도, 연결 끊기, 문제 해결은 [Google Drive 업로드 가이드](docs/drive-upload-guide.md)에 있습니다.

## 설정과 데이터

서버 설정은 프로젝트 루트의 `.env`를 사용합니다. Windows exe와 zip은 `Rookery.exe` 옆 `.env`를 사용합니다. 대부분의 항목은 웹 설정 화면에서 저장할 수 있습니다.

자주 사용하는 환경 변수:

```dotenv
HOST=0.0.0.0
PORT=8000
FFMPEG_PATH=ffmpeg
DOWNLOAD_DIR=./recordings
LIVE_FORMAT=ts
RECORDING_QUALITY=best
MONITOR_INTERVAL=30
```

- `HOST`: 접속을 받을 주소. `127.0.0.1`이면 이 PC에서만 접속할 수 있습니다.
- `ALLOWED_ORIGINS`: 다른 웹사이트가 앱의 설정이나 채널을 바꾸려는 요청은 403으로 거부합니다. 리버스 프록시로 접속했는데 저장이나 녹화 버튼이 403으로 거부되면, 프록시가 `Host`나 `X-Forwarded-Host` 헤더로 원래 주소를 넘기게 하거나 `ALLOWED_ORIGINS=https://rookery.example.com`처럼 접속 주소를 적고 다시 시작하세요. 여러 개는 쉼표로 구분합니다.

기본 데이터 위치:

| 경로 | 내용 |
|---|---|
| `backend/data/rookery.db` | 채널, 녹화·VOD 이력, 태그, 알림 큐, 업로드 대기열 |
| `recordings/` | 기본 녹화·다운로드 파일. 앱을 시작한 폴더 아래에 생기므로 `rookery` 명령으로 실행하면 `backend/recordings/` |
| `logs/` | 서비스 로그 (프로젝트 루트 기준) |
| `{DOWNLOAD_DIR}/x_spaces_urls/` | 캡처된 X Spaces master URL 백업 |

Windows exe와 zip은 `data/`와 `logs/`를 `Rookery.exe` 옆에 만듭니다. 2.0.13까지는 로그가 `%TEMP%\logs`에 쌓였습니다.

저장 구조와 마이그레이션은 [스토리지 문서](docs/storage.md)를 참고하세요.

## 테스트와 검증

```bash
python -m pip install -r backend/requirements-dev.txt
python -m pytest -c backend/pytest.ini backend/tests

cd frontend
npm run build
```

멀티 플랫폼 점검 절차는 [테스트 가이드](docs/test-guide.md)를 참고하세요.

코드를 고칠 때 지켜야 할 규칙은 [기여 가이드](CONTRIBUTING.md)에 정리해 두었습니다.

## 프로젝트 구조

```text
Rookery/
├── backend/
│   ├── app/
│   │   ├── api/          # FastAPI 라우터
│   │   ├── core/         # 설정, 로깅, HTTP 공통 코드
│   │   ├── engine/       # 플랫폼 감시, 녹화, VOD 파이프라인
│   │   ├── services/     # 녹화·Discord·알림·업로드 서비스
│   │   └── store/        # SQLite 저장소와 마이그레이션
│   └── tests/
├── frontend/
│   └── src/
│       ├── components/   # 대시보드, 설정, 레이아웃, 공통 UI
│       ├── contexts/     # 다운로드 상태
│       ├── hooks/        # 실시간 채널 스트림
│       └── pages/        # 7개 주요 화면
├── assets/screenshots/   # README 실행 화면
├── docs/                 # 설치·운영 가이드
└── scripts/              # 설치·실행·업데이트 통합 스크립트, 운영 점검, 배포용 zip 빌드
```

## 문제 해결

<details>
<summary>FFmpeg 또는 yt-dlp를 찾지 못합니다.</summary>

FFmpeg 6 이상과 yt-dlp를 시스템 PATH에 추가하거나 프로젝트 또는 실행 파일 옆 `bin/` 폴더에 배치하세요. FFmpeg를 별도 위치에 두었다면 `.env`의 `FFMPEG_PATH`에 실행 파일 경로를 지정할 수 있습니다.

</details>

<details>
<summary>포트 8000이 이미 사용 중입니다.</summary>

`.env`에서 `PORT=8001`처럼 변경합니다.

</details>

<details>
<summary>채널 카드 순서가 다른 기기에서 보이지 않습니다.</summary>

대시보드 정렬은 계정이나 서버가 아니라 현재 브라우저에 저장됩니다. 같은 브라우저에서는 새로고침 후 유지되지만 다른 기기·브라우저에는 별도로 정렬해야 합니다.

</details>

<details>
<summary>연령 제한 치지직 방송을 녹화할 수 없습니다.</summary>

Settings → 인증에서 `NID_AUT`, `NID_SES`를 새 값으로 저장한 뒤 검증하세요. 네이버 로그인 쿠키는 주기적으로 만료됩니다.

</details>

<details>
<summary>Google Drive 업로드가 시작되지 않거나 멈췄습니다.</summary>

설정 → 업로드에 나온 문구를 [가이드의 문제 해결 표](docs/drive-upload-guide.md#문제-해결)에서 찾아 그대로 하세요. 처음 켜는 중이었으면 다시 저장하고, 올리다가 멈췄으면 **다시 시작**을 누릅니다.

</details>

<details>
<summary>X Spaces 다운로드 결과가 비어 있습니다.</summary>

쿠키 만료 여부를 먼저 확인하고 `{DOWNLOAD_DIR}/x_spaces_urls/`에 저장된 master URL 백업으로 다시 시도하세요. 종료 후 오래되었거나 비공개인 Space는 원본 CDN에서 더 이상 제공되지 않을 수 있습니다.

</details>

## 라이선스와 고지

만든 사람: **Serian** ([@eruminyu](https://github.com/eruminyu))

[MIT License](LICENSE)로 배포됩니다. Copyright (c) 2026 Serian (github.com/eruminyu).

### 제휴 관계 없음

Rookery는 **개인이 만든 비공식 도구**입니다. 네이버·치지직, Google·YouTube,
Moi Labs·TwitCasting, X Corp를 비롯한 어떤 플랫폼 사업자와도
**제휴·후원·승인·공식 연계 관계가 없습니다.**

각 플랫폼의 이름과 로고는 해당 소유자의 상표이며, 이 문서에서는 지원 대상을
가리키기 위한 지시적 용도로만 사용합니다.

### 그 밖의 고지

Rookery는 FFmpeg를 직접 번들하지 않습니다. FFmpeg에는 빌드 구성에 따라 LGPL 또는 GPL이 적용될 수 있으므로 [FFmpeg License](https://ffmpeg.org/legal.html)를 확인하세요.

Windows 배포본에는 Python과 여러 오픈소스 패키지가 함께 들어 있습니다. 목록과 라이선스 전문은 앱의 **설정 → 정보 → 포함된 오픈소스**에서 볼 수 있습니다. 트레이 아이콘에 쓰는 [pystray](https://github.com/moses-palmer/pystray)는 LGPL 3.0으로 배포됩니다.

- 다운로드한 콘텐츠를 무단 재배포하거나 상업적으로 이용하지 마세요.
- 플랫폼 인증 정보와 계정 보안은 사용자가 직접 관리해야 합니다.
- 비공개 API와 플랫폼 구조는 예고 없이 바뀔 수 있습니다.
- 개발자는 도구의 오용이나 서비스 약관 위반에 대한 책임을 지지 않습니다.
