# 테스트 가이드

## 환경별 테스트 시나리오 개요

| 환경 | 목적 | 방법 |
|---|---|---|
| Windows (빌드 전) | 기능/API 최종 검증 | Python + Vite dev server |
| Windows (빌드 후) | 통합 서버 및 `.exe` 검증 | PyInstaller 빌드 후 실행 |
| Ubuntu VM (설치형) | Linux Native 배포 검증 | `manage.sh` + Native 실행 |

> [!NOTE]
> **빌드 후 테스트부터는 `.env`를 직접 편집하지 않아도 됩니다.**
> 서버 최초 실행 시 브라우저에 **초기 설정 마법사**가 자동으로 표시되어 저장 경로, 품질, 인증 쿠키를 UI에서 설정할 수 있습니다.
> 마법사를 다시 띄우고 싶으면 `.env` 파일을 다른 곳으로 옮기고 다시 시작하세요. 설정과 인증 정보가 들어 있으니 지우지 말고 보관하세요.

---

## 1. Windows — 빌드 전 기능 테스트

개발 환경 그대로 프론트엔드(Vite)와 백엔드(FastAPI)를 분리 실행한다.
이 환경에서는 개발 편의상 `.env`를 직접 편집해 사용한다.

### 사전 준비
```powershell
cd c:\Project\Rookery\backend
.venv\Scripts\pip install -r requirements.txt
```

### 실행

**터미널 1 — 백엔드**
```powershell
cd c:\Project\Rookery\backend
.venv\Scripts\python run.py
# 서버 시작 로그 확인: "Uvicorn running on http://0.0.0.0:8000"
```

**터미널 2 — 프론트엔드**
```powershell
cd c:\Project\Rookery\frontend
npm install
npm run dev
# 브라우저: http://localhost:3000
```

> [!TIP]
> `localhost:3000`의 `/api/*` 요청은 Vite Proxy를 통해 `:8000`으로 자동 포워딩된다.

### 체크리스트
- [ ] 채널 추가/삭제 동작
- [ ] 라이브 녹화 시작/중지
- [ ] VOD 다운로드
- [ ] 설정 저장 및 불러오기
- [ ] `http://localhost:8000/health` → JSON 응답 확인

---

## 2. Windows — 빌드 후 통합 서버 테스트

`npm run build` 후 FastAPI 단독으로 프론트엔드까지 서빙하는 구조를 검증한다.

### Step A: 프론트엔드 빌드
```powershell
cd c:\Project\Rookery\frontend
npm run build
# 완료 후 확인: backend\app\static\index.html 파일 존재 여부
```

### Step B: FastAPI 단독 실행 (Vite 없이)
```powershell
cd c:\Project\Rookery\backend
.venv\Scripts\python run.py
# 브라우저: http://localhost:8000
```

**초기 설정 마법사 확인:**
1. `http://localhost:8000` 접속 시 마법사 팝업 자동 표시
2. Step 1: 저장 경로 입력, 품질/포맷 선택
3. Step 2: 치지직 쿠키 입력 또는 건너뛰기
4. Step 3: 설정 요약 확인 후 "설정 완료" 클릭
5. `.env`에 `DOWNLOAD_DIR`이 저장됐는지 확인 → 이후 재접속 시 마법사 미표시

### 체크리스트
- [ ] 마법사 팝업 표시 확인 (최초 접속 시)
- [ ] 마법사 완료 후 `.env`에 `DOWNLOAD_DIR` 저장 확인
- [ ] 재접속 시 마법사 미표시 확인
- [ ] `http://localhost:8000/settings` → 새로고침 시에도 React 앱 유지 (SPA 라우팅)
- [ ] `http://localhost:8000/api/stream/channels` → JSON API 응답

### Step C: `.exe` 빌드 및 테스트

> [!IMPORTANT]
> `.exe` 빌드 전 반드시 **Step A**의 `npm run build`를 먼저 완료해야 한다.
> FFmpeg는 실행 파일에 포함되지 않는다. 실행할 PC의 PATH나 `Rookery.exe` 옆 `bin\ffmpeg.exe`에 있어야 하고, 없으면 첫 실행에서 설치를 안내한다.

```powershell
# PyInstaller와 트레이 아이콘용 라이브러리 설치 (최초 1회)
# pystray와 Pillow는 requirements.txt에 없다. 빠뜨려도 빌드는 되지만 exe에 트레이 아이콘이 나오지 않는다.
.venv\Scripts\pip install pyinstaller pystray Pillow

# 빌드 (프로젝트 루트에서 실행)
cd c:\Project\Rookery
backend\.venv\Scripts\pyinstaller rookery.spec --clean

# 빌드 결과물: dist\Rookery.exe
```

**클린 환경 테스트** (중요):
- `dist\Rookery.exe`만 `data\`와 `.env`가 없는 빈 폴더로 복사 (가능하면 Python/Node가 없는 PC)
- `Rookery.exe` 더블클릭 → 브라우저 자동 열림 + **마법사 팝업** 표시 확인
- 트레이 아이콘 우클릭 → 메뉴 동작 확인
- 녹화 중에 트레이 메뉴의 **종료**를 눌러도 녹화 파일이 재생되고 이력에 남는지 확인
- **설정 → 정보 → 포함된 오픈소스**가 열리는지 확인

### Step D: zip 빌드 및 테스트

스마트 앱 컨트롤이 켜진 PC를 위한 배포본이다. **Step A**의 `npm run build` 뒤에 만든다.

```powershell
backend\.venv\Scripts\python scripts\build_zip.py

# 빌드 결과물: dist\Rookery-v{버전}-windows-x64.zip
```

- 빈 폴더에 압축을 풀고 **Step C**의 클린 환경 테스트를 똑같이 확인
- 짧은 라이브 녹화와 VOD 다운로드 확인 (exe와 달리 `bin\yt-dlp`를 zip에 든 파이썬으로 실행한다)
- `app` 폴더를 지우고 zip을 다시 덮어써도 설정, 채널, 이력이 남는지 확인
- 파이썬이나 패키지 버전을 바꿨으면 스마트 앱 컨트롤을 켠 윈도우 11에서도 실행되는지 확인

---

## 3. Ubuntu VM — 설치형(Native) 테스트

### 사전 준비
```bash
sudo apt update && sudo apt install -y python3.12 python3.12-venv ffmpeg git

cd /path/to/Rookery
```

### 설치 스크립트 실행
```bash
bash scripts/manage.sh install
# .env는 첫 접속에서 마법사를 마치면 만들어진다
```

### 프론트엔드 빌드 (Node.js가 없는 서버)
> [!TIP]
> Windows에서 미리 `npm run build`를 실행한 뒤 `backend/app/static/` 폴더를 함께 복사하면 Ubuntu에서 별도 빌드가 필요 없다.

```bash
# Node.js가 있는 경우에만 서버에서 직접 빌드
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
sudo apt install -y nodejs
cd frontend && npm install && npm run build
```

### 서버 실행
```bash
cd /path/to/Rookery/backend
../.venv/bin/python run.py
# 브라우저: http://[VM_IP]:8000 → 마법사 팝업 확인
```

### systemd 서비스 등록 (선택사항)
```bash
rookery service install

sudo systemctl status rookery
sudo journalctl -u rookery -f
```

### 체크리스트
- [ ] `http://[VM_IP]:8000` → 마법사 팝업 표시
- [ ] 마법사 완료 후 API 정상 응답 확인
- [ ] systemd 등록 후 재부팅 시 자동 시작 확인

---

## 4. 멀티 플랫폼 기능 테스트

### TwitCasting 채널 감시 테스트

**사전 준비:**
- TwitCasting Developer 앱 등록 → `ClientID` / `ClientSecret` 획득
- 설정 페이지 → 인증 탭 → TwitCasting 섹션에 입력

**테스트 절차:**
1. Dashboard → 채널 추가 드롭다운에서 `TwitCasting` 선택
2. TwitCasting 사용자 ID(예: `someuser`) 입력 후 추가
3. 대상 채널이 라이브 중이면 자동 녹화 시작 확인
4. `GET /api/stream/channels` 응답에 `platform: "twitcasting"` 포함 확인

### TwitCasting 아카이브 다운로드 테스트

목록 조회는 화면이 없어 `http://localhost:8000/docs`에서 API로 확인한다.

1. `GET /api/archive/twitcasting/{channel_id}` → 과거 방송 목록 확인
2. 원하는 방송 주소를 VOD Downloader에 넣어 다운로드 시작 확인

### Twitter Spaces 수동 캡처 테스트

> [!NOTE]
> 등록한 X Spaces 채널은 비공식 GraphQL API의 Rate Limit 때문에 **5분마다** 확인한다.
> 기다리지 않고 바로 캡처하려면 Space가 라이브 중일 때 Discord 커맨드를 쓴다.

**사전 준비:**
- 트위터 계정 쿠키(`auth_token`, `ct0`) Netscape 포맷 파일 준비
- 설정 페이지 → 인증 탭 → X Spaces 섹션에 쿠키 파일 업로드
- Discord 봇 설정 완료

**테스트 절차:**

1. Dashboard → 채널 추가에서 `X Spaces` 선택, 대상 트위터 핸들(예: `KalserianT`) 입력
2. 대상 계정에서 Space가 라이브 중인 시점에 Discord에서 캡처 커맨드 실행:
   ```
   /capture-space username:KalserianT
   ```
3. Space 라이브 중이면 녹색 Embed + m3u8 URL 반환 확인
4. Space가 없으면 파란 Embed (오프라인 안내) 확인
5. 캡처 후 다운로드:
   ```
   /download-space url:<캡처된_m3u8_url>
   또는
   사이드바 → X Spaces 화면에 주소를 넣어 다운로드
   ```
6. `service.log`에서 429 오류 로그가 출력되지 않는지 확인

**체크리스트:**
- [ ] `/capture-space` 커맨드로 m3u8 URL 캡처 성공
- [ ] 캡처 결과 Discord Embed 색상 정상 (성공: 녹색, 오프라인: 파란색)
- [ ] `/download-space` 또는 X Spaces 화면에서 다운로드 시작 확인
- [ ] 쿠키 만료 시 Discord 알림 수신 확인 (`POST /api/settings/cookie-status/check`)

---

## 포트 접근 문제 해결

Ubuntu VM에서 외부(Windows 호스트)에서 접근이 안 될 경우:
```bash
sudo ufw allow 8000
ip addr show | grep 'inet '
```

