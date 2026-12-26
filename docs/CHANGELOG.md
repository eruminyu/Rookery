# Changelog

모든 주목할 만한 변경 사항을 이 파일에서 관리합니다.
형식은 [Keep a Changelog](https://keepachangelog.com/ko/1.0.0/)를 따르며,
버전 관리는 [Semantic Versioning](https://semver.org/lang/ko/)을 준수합니다.

---

## [Unreleased]

### Added
- **Google Drive 자동 업로드** — 끝난 녹화와 VOD를 본인의 Google Drive에 하나씩 올리고 크기와
  MD5를 확인한다. 저장 폴더에 이미 있는 영상도 오래된 것부터 올린다. 하루 최대 용량과 속도를
  정할 수 있고, 진행 상황과 실패한 파일은 설정 → 업로드에서 본다. 기본은 꺼져 있으며 원본은
  지우지 않는다. [사용 방법](drive-upload-guide.md)
- **앱에서 Google로 로그인** — 설정 → 업로드에서 본인의 Google 계정을 연결한다. 화면이 없는
  서버도 휴대폰으로 로그인할 수 있다. 앱이 올린 파일만 볼 수 있는 권한을 쓰고, 전송에 필요한
  rclone은 앱이 내려받는다. rclone에 직접 등록한 Drive도 쓸 수 있다.
  [개인정보 처리방침](privacy.md)
- **업로드 알림** — 업로드가 멈추거나 실패했을 때와 하루 요약을 Discord로 보낸다. 알림 종류를
  직접 골라 쓰고 있었다면 새로 생긴 두 종류는 설정 → 알림에서 켜야 한다.
- **기록 삭제** — Chat Logs의 채팅 로그, System Logs의 지난 로그, Statistics의 녹화 이력을 골라
  지운다. 채널 하나의 기록을 한꺼번에 지울 수도 있다. 녹화 중인 방송의 채팅과 지금 쓰는 로그는
  지울 수 없고, 이력을 지워도 녹화 파일은 남는다.
- **최근 녹화 더 보기** — Statistics에서 10개까지만 보이던 녹화 이력을 이어서 볼 수 있다.

---

## [2.0.14] - 2026-12-26

### Added
- **스마트 앱 컨트롤이 켜진 윈도우 11용 zip** — 서명이 없는 exe는 스마트 앱 컨트롤이 차단할 수
  있다. 파이썬 재단이 서명한 파이썬으로 같은 앱을 실행하는 zip을 exe와 함께 배포한다. 설정과
  데이터의 위치와 기능은 exe와 같다.
- **영상과 음성이 따로 제공되는 YouTube 라이브 녹화** — 합본 포맷이 없는 라이브가 소리 없이
  저장되던 문제를 고쳤다. 두 스트림을 함께 받아 한 파일로 합친다. 라이브·영상 공유 주소를
  넣어도 채널을 찾아 등록하고, deno 없이 Node.js만 있어도 동작한다.
- **exe 옆 `yt-dlp.exe` 자동 갱신** — 앱이 내려받은 yt-dlp가 나온 지 30일이 지나면 최신
  버전으로 올린다. PATH에 직접 설치한 것은 건드리지 않는다.
- **취소한 VOD를 "취소됨"으로 표시** — 다시 받거나 목록에서 정리할 수 있다. 대기 중이거나
  재시도를 쉬는 작업도 바로 취소된다.
- **ID가 같은 채널 구분** — 통계에 플랫폼을 함께 표시하고, Discord `/start`와 `/stop`에
  `플랫폼:ID`를 넣어 채널을 지정할 수 있다.
- **`ALLOWED_ORIGINS` 설정** — 리버스 프록시처럼 다른 주소의 화면에서 앱을 조작해야 할 때
  허용할 주소를 적는다.
- **포함된 오픈소스 목록** — 배포본에 함께 들어 있는 오픈소스의 이름, 버전, 라이선스 전문을
  설정 → 정보에서 볼 수 있다.

### Changed
- **고른 녹화 형식으로 저장** — MKV나 MP4를 골라도 내용은 항상 MPEG-TS였고, 초기 설정
  마법사에서 고른 형식은 적용되지 않았다. 이제 실제로 그 형식으로 저장하며, MP4도 도중에
  끊긴 지점까지 재생된다.
- **재시작 없이 적용되는 설정** — 감시 주기, 녹화 재시도 횟수, VOD 동시 다운로드 수를
  저장하면 바로 적용된다.
- **exe 로그 위치** — `%TEMP%\logs`에 쌓이던 로그를 `Rookery.exe` 옆 `logs\`에 둔다.
- **exe에서 `mutagen` 제외** — GPL 라이선스라 함께 배포하면 exe 전체에 GPL이 적용된다. 앱이 쓰지
  않는 기능(음원 파일의 태그 기록)에만 필요해 동작은 달라지지 않는다.
- **치지직 쿠키 저장 규칙** — 한 칸만 채우면 나머지는 저장된 값을 유지하고, 두 칸을 모두
  비우면 확인한 뒤 삭제한다.
- **지원하는 Python 버전** — 3.11~3.13으로 고쳐 적었다. 3.10에는 필요한 패키지가 설치되지
  않는다. `manage.sh`와 `manage.bat`도 이 범위만 사용한다.
- **systemd 서비스의 종료 순서** — 서비스를 멈출 때 녹화 프로세스가 앱보다 먼저 끝나지
  않도록 `KillMode=mixed`를 사용한다. 이미 등록한 서비스에는 새 버전의 `rookery update`가
  적용하므로, 이 버전으로 올린 뒤 한 번 더 실행하면 된다.

### Fixed

녹화

- 녹화 중에 채널을 지우거나 시작을 준비하는 동안 중지·재시작하면 ffmpeg가 남아 계속
  녹화하던 문제.
- 상태 조회가 잠깐 실패하면 방송이 끝난 것으로 보고 TwitCasting·YouTube·X Spaces 녹화를
  끊었다가 다시 시작하던 문제. 만료된 키와 쿠키는 이유를 화면에 보여 준다.
- 한 방송에서 네 번째로 끊기면 알림 없이 녹화를 포기하던 문제. 60초 이상 정상 녹화되면
  재시도 횟수를 처음부터 센다.
- 시작할 때 저장 폴더를 쓸 수 없으면 그 방송이 끝날 때까지 다시 시도하지 않던 문제.
- 방송 서버가 응답을 멈추거나 ffmpeg가 오류를 많이 출력하면 녹화가 멈추고 중지도 되지
  않던 문제.
- 같은 분 안에 다시 녹화하면 앞 파일을 덮어쓰던 문제와, Linux에서 긴 한글·일본어 제목의
  파일을 만들지 못하던 문제.
- 방송이 정상적으로 끝나도 "녹화 완료" 알림이 오지 않고 이력이 빠지던 문제.
- YouTube 채널에서 수동 녹화를 시작하거나 태그를 붙이면 치지직 채널로 잘못 처리되어 실패하던 문제.
- X Spaces 녹화가 실패해도 녹화 중으로 표시되고, 중지해도 하위 프로세스가 남으며, 이력과
  알림이 없던 문제.

시작과 종료

- PowerShell 7 창에서 `Rookery.exe`를 켜면 FFmpeg 자동 설치가 실패하던 문제.
- 처음 켤 때 서버가 준비되기 전에 브라우저가 열려 "연결할 수 없음" 화면이 나오던 문제.
- 트레이에서 종료하면 ffmpeg가 남아 계속 녹화하고, 콘솔 창을 닫으면 녹화 이력이 남지 않던
  문제. 이제 녹화를 마무리하고 이력을 저장한 뒤 끝난다.
- 대시보드를 열어 둔 채 Ctrl+C를 누르면 앱이 끝나지 않던 문제.

VOD

- 일시정지했거나 ffmpeg가 도는 중에는 취소와 앱 종료가 되지 않던 문제. 종료로 멈춘 작업은
  목록에 남아 다시 받을 수 있다.
- 저장 폴더 경로가 길면 치지직 클립을 받지 못하던 문제와, 제목이 같은 클립끼리 덮어쓰던
  문제.
- "완료된 작업 정리"를 해도 재시작하면 목록이 되살아나던 문제.
- 재생목록이 붙은 YouTube 주소를 넣으면 재생목록 전체를 받던 문제.
- `x.com/i/spaces/...` 주소의 다운로드가 실패하던 문제.

설정과 데이터

- 저장 경로에 ` #`이나 따옴표가 있으면 재시작한 뒤 경로가 잘리던 문제와, 디스크가 가득 찬
  상태에서 저장하면 `.env`가 비워지던 문제. 저장하지 못하면 이유를 알린다.
- 치지직 쿠키를 하나만 넣어 저장하면 다른 쿠키가 지워지고, 쿠키 끝에 공백이 붙으면 치지직
  조회가 모두 실패하던 문제.
- 설정을 불러오지 못한 화면에서 저장하면 실제 설정이 기본값으로 덮어써지던 문제.
- 다운로드 탭에서 카드 하나를 저장하면 다른 카드에서 바꾸던 값이 되돌아가던 문제.
- `/<id>/videos`처럼 뒤에 경로가 더 붙은 주소를 넣으면 잘못된 ID로 등록되던 문제. 채널이
  아닌 주소는 등록하지 않고 알린다.
- VOD 이력 저장이나 구버전 JSON 이관이 도중에 실패하면 기존 데이터가 사라지던 문제.

화면

- 범위를 벗어난 숫자를 저장하면 앱 전체가 빈 화면이 되던 문제. 저장하기 전에 그 칸에서
  알리고, 화면 하나에 오류가 나도 다른 메뉴는 계속 쓸 수 있다.
- ffmpeg가 끝난 뒤에도 대시보드가 REC와 경과 시간을 계속 표시하던 문제.
- 수동 녹화나 VOD 버튼이 실패해도 성공으로 보이거나 아무 표시가 없던 문제.
- 통계에서 한 채널이 두 줄로 나뉘고 감지 횟수가 0으로 표시되던 문제.
- 로그 검색창에 `[`나 `(`를 입력하면 화면이 멈추던 문제.
- 채널을 목록 맨 끝으로 끌 수 없고, 목록 보기에서 태그 메뉴가 잘리던 문제.
- http로 접속한 다른 기기에서 복사 버튼이 동작하지 않던 문제.
- 업데이트를 확인하지 못했는데 "최신 버전"으로 표시되던 문제.
- YouTube 제목에 `&amp;`나 `\u0026`이 그대로 보이던 문제.

알림과 Discord

- 앱을 끝내거나 봇이 다시 연결되는 동안 알림이 사라지던 문제.
- 플랫폼이 다르고 ID가 같은 채널이 있으면 `/start`와 `/stop`이 엉뚱한 채널에 적용되던 문제.
- 알림 채널 ID를 지울 수 없던 문제.

스크립트

- `manage.sh`가 삭제된 Docker 구성을 안내하고, 실행 중인 서버를 찾지 못해 끄지 못하던 문제.
- `INSTALL_DIR`로 다른 경로에 설치하면 `rookery` 명령이 설치 위치를 찾지 못하던 문제.
- `rookery uninstall`이 녹화와 데이터가 있는 곳을 잘못 알려 주던 문제. 이제 실제 저장 폴더를
  보여 주고, 설치 폴더 안에 있으면 지우기 전에 옮기라고 알린다. 설치할 때 쓰지 않는 빈
  `recordings/`와 `data/`도 더는 만들지 않는다.
- `rookery update`를 실행할 때마다 `manage.sh`가 로컬 변경으로 잡혀 오류 문구와 stash가 남던
  문제.
- `rookery status --full`이 설정한 저장 경로가 아니라 앱이 있는 디스크의 여유 공간을 보여 주던
  문제.
- `manage.bat`이 `.env`의 `HOST`와 `PORT`를 무시하고, 빌드에 실패해도 완료로 표시하던 문제.

### Security
- **다른 웹사이트가 앱을 조작하지 못하게 차단** — 로그인이 없는데 모든 출처를 허용하고 있어,
  사용자가 연 아무 웹사이트나 설정을 바꾸고 로그와 설정을 읽어 갈 수 있었다. 앱 화면이 아닌
  곳에서 온 변경 요청은 403으로 거부하고, 다른 사이트에 응답을 열어 주던 설정을 없앴다.
- **`.env`에 다른 설정이 끼어들지 못하게 차단** — 설정값에 줄바꿈을 넣으면 `FFMPEG_PATH` 같은
  다른 항목까지 바꿀 수 있었다.
- **쿠키와 토큰 노출 방지** — 화면, 알림, 로그에 실리는 오류 문구에서 쿠키와 토큰을 가린다.
- **YouTube 주소 확인 강화** — 주소에 `youtube.com/`이 들어 있는지만 보던 것을 실제 호스트로
  판정해, 서버가 내부망 주소로 대신 요청하지 않게 했다.
- **프론트엔드 라이브러리 갱신** — axios, react-router-dom 등 알려진 취약점이 있던 라이브러리를
  고쳐진 버전으로 올렸다.

### 업데이트할 때
- Windows에서 `scripts\manage.bat update`로 올릴 때는 이번 한 번 "yt-dlp 설치 실패"가 표시되고
  멈출 수 있다. 실행 중이던 옛 스크립트가 도중에 새 파일로 바뀌기 때문이다.
  `scripts\manage.bat install`을 한 번 실행하면 된다.

---

## [2.0.13] - 2026-11-01

### Added
- **YouTube 연령 제한·멤버십 대응 인증 기능 (브라우저 자동 로그인 / cURL·쿠키 붙여넣기 / 파일 업로드)** — `[설정 → 인증 → YouTube]` 카드에서 세 가지 방식으로 유튜브 로그인 세션을 저장할 수 있다.
  1. **브라우저 로그인 창 열기 (Windows 로컬 실행)**: 버튼 클릭 시 로컬 Chrome/Edge/Brave를 전용 프로필로 띄워 구글 로그인을 완료하면 CDP(`Storage.getCookies`)로 `.youtube.com` 쿠키를 자동 추출해 로컬(`data/youtube_cookies.txt`)에 저장한다.
  2. **cURL / 쿠키 문자열 붙여넣기 (Windows·Linux 서버 공용)**: 별도 확장 프로그램 없이 개발자 도구(`F12 → Network`)의 `Copy as cURL (bash/cmd)`, `Cookie:` 헤더, 또는 Netscape 텍스트를 붙여넣으면 필수 세션 쿠키(`LOGIN_INFO`, `SAPISID`)를 검증하고 Netscape 포맷으로 자동 변환해 저장한다.
  3. **`cookies.txt` 파일 업로드**: 기존 Netscape 쿠키 파일 선택 업로드를 지원한다.
- **YouTube 쿠키 임시 사본 대여 및 연령 제한 즉시 판별** — VOD 다운로드·메타데이터 조회·라이브 녹화 시 원본 쿠키 파일이 덮어써지지 않도록 임시 사본(`borrow_cookie_file`)을 전달하며, 비로그인 연령 확인(`Sign in to confirm your age`) 및 멤버십 전용 오류 발생 시 불필요한 3회 재시도 없이 한국어 원인을 즉시 안내한다.

---

## [2.0.12] - 2026-11-01

### Fixed
- **유튜브 VOD 다운로드 `Requested format is not available` 포맷 누락 오류 수정** — `v2.0.11`에서 `tv_samsung`·`android_vr` 플레이어 클라이언트를 제외(`-tv_samsung`, `-android_vr`)하면서 `visionos` 단일 클라이언트에 의존하게 되어, 포맷 추출이 스토리보드(`sb0~sb3`)만 있는 `web`으로 폴백되거나 구버전 `yt-dlp` 환경에서 재생 가능한 포맷이 모두 사라지던 문제를 해결했다. 유튜브 `tv_samsung` 스트림의 초기 403 응답은 5초 스킵 가능 광고 타이머(`available_at`) 때문이며 실제 다운로드 시 `yt-dlp`가 5초 대기 후 정상 수신하므로 기본 플레이어 클라이언트 체인(`tv_samsung`, `visionos`, `web`)을 복원하고 `requirements.txt`의 `yt-dlp[default]>=2026.10.26` 최소 버전을 고정했다.

---

## [2.0.11] - 2026-11-01

### Fixed
- **유튜브 VOD 다운로드 `HTTP Error 403: Forbidden` 차단 및 비공개 오진 수정** — 유튜브 CDN(`googlevideo.com`)이 `tv_samsung`·`android_vr` 플레이어 클라이언트의 스트림 URL을 403으로 차단하면서 정상 동작하는 `visionos` 포맷까지 덮어쓰던 문제를 해결했다(`player_client: ["default", "-tv_samsung", "-android_vr"]` 및 `yt-dlp[default]`·JS 런타임 연동). 또한 `best` 화질 프리셋이 단일 파일(360p) 대신 최고 화질 비디오+오디오 병합(`bestvideo*+bestaudio/best`)을 선택하도록 고치고, 스트림 다운로드 단계의 403 오류를 삭제/비공개 영상으로 잘못 안내하지 않도록 오류 진단을 분리했다.

---

## [2.0.10] - 2026-10-26

### Added
- **VOD 다운로드 오류 원인 진단 팝업 및 실시간 알림** — 다운로드가 실패하면 서버 로그를 열지 않아도 화면에서 바로 원인을 확인할 수 있는 진단 팝업 모달(`VodErrorModal`)이 자동으로 열리고 토스트·알림 센터에 기록된다. 인증/권한 필요, 비공개/삭제, 스트림/포맷 오류, 네트워크 지연, FFmpeg/저장소 오류를 자동 분류해 해결 방법과 원본 오류 복사·즉시 재시도·인증 설정 이동 버튼을 제공한다.
- **VOD 다운로드 화면 화질 선택기** — URL 입력창 옆에서 화질(`best`, `1080p`, `720p`, `480p`)을 바로 고를 수 있고, 설정의 기본 화질(`vod_default_quality`)이 초기값으로 반영된다.

### Fixed
- **인코딩 전 치지직 VOD(`liveRewindPlaybackJson`) HLS 다운로드 실패 수정** — 첫 세그먼트 앞의 `#EXT-X-MAP` 뒤에 `#EXT-X-DISCONTINUITY`와 동일한 초기화 헤더를 가리키는 중복 `#EXT-X-MAP`이 다시 나올 때 `yt-dlp` 내장 HLS 다운로더가 `Initialization fragment found after media fragments, unable to download` 오류로 중단하던 문제를 수정했다.
- **치지직 VOD 쿠키 헤더 보안 경고(`Deprecated Feature`) 제거** — `http_headers["Cookie"]` 대신 재사용 가능한 Netscape 쿠키 스트림(`cookiefile`)으로 `.naver.com` 쿠키를 전달해 경고 로그가 `ERROR`로 찍히던 문제와 네온플레이어 도메인 쿠키 누락을 함께 해결했다.
- **치지직 성인 인증·삭제·비공개 영상의 헛된 재시도 방지 및 클립 재시도 URL 복원** — 성인 인증이나 권한이 필요한 치지직 VOD·클립은 3회 재시도 없이 한국어 사유를 바로 알리고, 클립 다운로드 실패 후 재시도할 때 만료된 임시 재생 URL 대신 원래 클립 주소로 다시 요청하도록 고쳤다.

---

## [2.0.9] - 2026-09-26

### Fixed
- **재시도하던 VOD 다운로드가 멈추는 문제** — 실패한 다운로드를 다시 시도할 때 쓰던
  동시 다운로드 슬롯을 놓지 않은 채 슬롯을 하나 더 잡으려 했다. 동시 다운로드 개수가 1이면
  첫 재시도에서 다운로드 중 상태로 영원히 멈췄고, 기본값 3에서도 여러 다운로드가 한꺼번에
  실패하면 서로의 슬롯을 기다리며 모두 멈출 수 있었다. 이제 슬롯을 반납한 뒤 재시도하고,
  재시도 전에 기다리는 동안에는 대기 중인 다른 다운로드가 그 슬롯을 쓴다.

---

## [2.0.8] - 2026-09-24

### Fixed
- **로그인 전용 TwitCasting 아카이브의 엉뚱한 오류와 헛된 재시도** — 로그인한 사용자만
  볼 수 있는 아카이브는 yt-dlp가 "m3u8 재생 목록을 가져오지 못했다, 버그를 제보하라"는
  오류로 끝나, 원인을 알 수 없는 채 세 번 재시도했다. 이제 영상 페이지의 안내 문구로
  원인을 확인해 "로그인한 사용자만 볼 수 있는 TwitCasting 영상이라 받을 수 없습니다"로
  알리고 바로 멈춘다. 비밀번호가 걸린 영상도 재시도 없이 알린다.
  네트워크 오류처럼 다시 시도하면 풀릴 수 있는 실패는 지금처럼 재시도한다.

---

## [2.0.7] - 2026-09-21

### Fixed
- **같은 제목의 VOD가 다운로드 없이 완료되는 문제** — 저장 파일명에 사이트 구분과
  영상 ID를 추가해 같은 채널·제목의 다른 영상도 별도 파일로 저장한다.
  기존 파일이 있어도 순차·동시 다운로드에서 각 영상의 내용이 저장되는지 검증했다.

---

## [2.0.6] - 2026-09-05

### Fixed
- **신규 채널 플랫폼 메뉴 잘림** — 대시보드 제목 카드가 펼침 메뉴까지 함께
  잘라 치지직 아래의 플랫폼을 선택할 수 없었다. 장식 배경만 카드 경계에서 자르고
  플랫폼 메뉴는 카드 밖으로 표시하도록 분리했다.
- **좁고 낮은 화면의 플랫폼 선택** — 모바일에서는 메뉴가 화면 왼쪽 밖으로 밀리지
  않도록 기준점을 맞췄다. 화면 높이가 부족하면 메뉴 안에서 세로로 스크롤할 수 있다.

---

## [2.0.5] - 2026-08-29

### Added
- **API 표면 고정 테스트** (`backend/tests/test_api_surface.py`) — 등록된 라우트 74개를
  목록으로 못박는다. 라우트는 데코레이터로 등록돼서 파일을 옮기다 빠뜨려도 파싱과
  import는 그대로 성공한다. 실제로 설정 라우터를 나누다 15개를 통째로 잃었고, 그때는
  손으로 대조해서야 알았다. 이제 그 사고는 테스트가 먼저 잡는다.

### Changed
- **비공식·비제휴 관계 고지** — README에 Rookery가 각 플랫폼 사업자의 공식 도구가
  아니며, 플랫폼 이름과 로고는 지원 대상을 가리키는 용도로만 사용한다는 점을 명시했다.
- **큰 모듈을 패키지로 나눴다.** 코드는 옮기기만 했고 동작은 그대로다. 각 패키지의
  `__init__.py`가 예전 이름을 그대로 내주므로 호출부는 한 줄도 바뀌지 않았다.
  - `engine/pipeline/` — `state`·`ffmpeg`·`ytdlp` (815줄 → 4파일)
  - `engine/x_spaces/` — `constants`·`cookies`·`api`·`engine` (763줄 → 5파일).
    호출이 엔진 → api → 쿠키 한 방향으로만 흐르는 것을 확인하고 그 층대로 갈랐다.
  - `services/discord_bot/` — 인가 판정을 봇 본체에서 분리 (819줄).
    여기가 뚫리면 봇을 초대한 서버의 아무나 남의 녹화를 제어할 수 있다.
  - `api/settings/` — `general`·`media`·`auth`·`notifications` (639줄 → 6파일).
    경로는 한 글자도 바뀌지 않았다.

### Fixed
- **릴리즈 메타데이터 불일치** — 백엔드는 `2.0.4`였지만 프런트 패키지와 lockfile은
  초기값 `0.1.0`에 머물러 있었다. 모두 `2.0.5`로 맞추고, 백엔드·npm·CHANGELOG·
  PyInstaller 버전 리소스가 같은 값을 가리키는지 검사하는 테스트를 추가했다.
- **최신 FastAPI CI 호환성** — FastAPI 0.137부터 포함된 라우터가 중첩 구조로
  보존되면서 `app.routes` 평면 순회를 사용하던 API 계약 테스트가 모든 경로를 누락으로
  오판했다. 공개 API는 OpenAPI, 후행 슬래시 별칭은 실제 요청, 문서·SPA 경로는 앱
  설정과 정적 빌드 유무로 각각 검사해 구버전과 최신 버전에서 같은 계약을 검증한다.

### 하지 않은 것
측정해 보고 접었다. 기록해 두지 않으면 다음에 같은 분석을 반복하게 된다.
- `vod.py` 분할 — 1070줄 중 966줄이 클래스 하나다. `self`를 안 쓰는 메서드는 6개
  77줄뿐이고 빼내려면 호출부 10군데를 고쳐야 한다.
- 파이프라인 공통 조상 — 메서드 이름은 15개 겹치지만 완전히 같은 코드는 4개 10줄이고,
  핵심인 `start_recording`은 유사도 30%다.
- 알림 설정 탭의 카드별 분리 — 카드마다 필요한 값이 9·12·11개인데 대부분 `x`/`setX`
  쌍이라, 나누면 필드 하나 바꿀 때 파일 두 개를 고쳐야 한다.

---

## [2.0.4] - 2026-08-28

### Added
- **저작자 표기** — 만든 사람이 파일 어디에도 남아 있지 않았다. 깃허브 밖으로 나간
  파일(포크된 LICENSE, 남의 디스크에 있는 exe)에는 프로필이 따라가지 않으므로,
  이름과 계정을 함께 박아 어디에 떨어져 있든 추적되게 했다.
  - `LICENSE`: 저작권자를 `Serian (github.com/eruminyu)`으로 명시
  - **exe 파일 속성**: 우클릭 → 속성 → 자세히에 제작자·저작권·제품명·버전이 나온다.
    지금까지는 비어 있었다. 버전은 `backend/app/version.py` 하나에서 읽으므로
    릴리즈할 때 두 곳을 고칠 일이 없다.
  - 설정 → 정보 탭에 「이 프로그램에 대하여」 카드 추가 (버전·제작자·저장소·라이선스)
  - `frontend/package.json`에 author·license·description·repository 추가
  - README 라이선스 절에 만든 사람 표기

---

## [2.0.3] - 2026-08-28

### Added
- **태그 삭제** — 태그를 만들 수만 있고 지울 수는 없었다. 백엔드에는 삭제 API가
  있었는데 화면에 버튼이 없었다.
  - 대시보드의 「Tag filter」 태그 목록에서 지운다. 채널 카드에는 일부러 넣지 않았다 —
    "이 채널에서 떼기"와 "전역에서 지우기"가 나란히 놓이면 잘못 누르기 쉽다.
  - 전역 삭제라 그 태그가 붙어 있던 채널에서도 함께 떨어진다. 확인 대화에서 몇 개
    채널이 영향받는지 먼저 알려준다.
  - 지운 태그가 필터에 걸려 있었다면 필터에서도 함께 푼다. 그러지 않으면 아무 채널도
    보이지 않는 상태가 된다.
  - 채널별로 태그를 붙이고 떼는 기존 동작은 그대로다.

### Changed
- **전수 리팩토링** — 기능 변경은 없다. 죽은 코드를 걷어내고, 두 벌이던 것을 합치고,
  한 덩어리이던 것을 나눴다.
  - Docker 지원을 걷어낸 뒤에도 남아 있던 참조를 11개 파일에서 제거했다.
    `/api/setup/status`의 `is_docker` 필드는 구버전 화면이 읽으므로 남긴다(항상 false).
    이 필드 하나 때문에 설정 화면이 매번 던지던 요청도 함께 사라졌다.
  - 죽은 심볼 제거: `XSpacesEngine.get_stream`(프로토콜 이름을 잘못 지어 아무것도
    구현하지 않았다), `_get_active_space_by_search`(참조하는 상수가 정의돼 있지 않아
    호출되면 NameError였다), `Database.execute_many`, `SegmentedControl`,
    미사용 api 클라이언트 6개.
  - `.env` 경로 탐색 규칙이 `config.py`와 `core/utils.py`에 두 벌 있던 것을
    `config.resolve_env_path` 하나로 모았다. 읽기와 쓰기가 같은 파일을 봐야 하는데
    한쪽만 고치면 조용히 어긋날 수 있는 구조였다.
  - `context/`와 `contexts/`로 나뉘어 있던 디렉터리를 합쳤다.
  - 설정 탭 다섯 곳이 똑같이 반복하던 저장 절차를 `useSettingsSave` 훅으로 모았다.
  - `PlatformEngine` 프로토콜을 테스트로 실제 검사한다. 지금까지는 어디서도
    참조되지 않아 엔진이 규약을 어겨도 드러날 곳이 없었다.
  - `Conductor._monitor_channel` 186줄을 이름 붙은 단계 일곱 개로 나눴다.
    if/elif 체인은 그대로 두고 본문만 옮겨, 녹화 여부를 가르는 판단은 건드리지 않았다.
  - 알림 설정 탭에서 진단 카드를 분리했다(579 → 451줄). 상태 조회와 주기 갱신까지
    그 카드가 소유한다.

---

## [2.0.2] - 2026-08-27

### Fixed
- **`rookery` 명령을 찾을 수 없던 문제**
  - 명령은 `manage.sh`의 심볼릭 링크이고 `link_self()`가 등록하는데, 지금까지
    `~/.local/bin`에만 걸었다. 이 경로는 **root의 기본 PATH에 없어서**, 설치를 마쳐도
    `rookery: command not found` 가 났다. `status` · `start` · `logs` 등 이미 구현된
    명령 전부가 링크 하나 때문에 닿지 않았다
  - 이제 `/usr/local/bin` 을 먼저 시도한다. root의 기본 PATH에 있고, ffmpeg도 같은 곳에
    설치하므로 규칙이 하나로 맞는다. 권한이 없으면 종전처럼 `~/.local/bin` 으로 내려가되
    PATH 추가 명령을 그대로 복사할 수 있게 안내한다
  - 이름이 바뀌기 전에 걸어둔 링크(`signal-recorder`, `chzzk-recorder-pro`)를 정리한다.
    systemd 유닛은 이미 정리하고 있었지만 명령 링크는 남아 있었다. 우리가 만든
    심볼릭 링크만 지우며, 같은 이름의 실제 파일은 건드리지 않는다
  - 제거(`uninstall`) 시에도 두 경로를 모두 정리한다
- **업데이트 안내 모달이 막다른 길이던 문제**
  - `rookery update` 만 복사 블록으로 보여주고, 정작 명령이 없을 때 필요한 설치
    원라이너는 "그대로 다시 실행하면 된다"고 말만 하고 보여주지 않았다. 막힌 사용자는
    README를 뒤져야 했다
  - 원라이너를 복사 가능한 두 번째 블록으로 추가했다. 복사 상태를 블록마다 분리해
    어느 것을 복사했는지 구분된다

### Changed
- `docs/linux-guide.md` 의 명령 등록 위치와 `command not found` 대처를 실제 동작에 맞췄다

---

## [2.0.1] - 2026-08-27

### Fixed
- **알림 팝오버가 대시보드 콘텐츠에 가려지던 문제**
  - 사이드바의 `backdrop-blur`가 스택 컨텍스트를 만들어, 헤더의 `z-50`이 바깥 본문과
    겨루지 못했다. 사이드바 자체를 본문 위 층(`z-30`)으로 올린다
  - 본문 래퍼 `.page-content`의 `z-10`을 제거했다. 이것이 본문을 스택 컨텍스트로 만들어
    설정 화면의 폴더 선택창과 업데이트 안내 모달까지 함께 가둬 두고 있었다
  - `UpdateModal`만 `z-50`이라 다른 모달(`z-9998`)과 층이 어긋나 있었다
  - 층 순서와 그 이유를 `index.css`에 주석으로 남겼다
- **토스트가 뜰 때마다 화면이 데이터를 다시 불러오던 문제**
  - `useToast()`가 매 렌더마다 새 객체를 반환해, 이 값을 의존성에 넣은 설정·채팅 로그
    화면이 토스트 하나마다 데이터를 통째로 다시 불렀다. 조회 실패로 error 토스트를 띄우면
    실패 → 토스트 → 재조회로 요청이 무한 반복됐다
  - 동작(`ToastActions`)과 내역(`ToastHistoryValue`)을 다른 컨텍스트로 분리했다.
    `useToast()`의 반환값은 이제 마운트 이후 바뀌지 않는다
- **uvicorn의 INFO 로그가 ERROR로 기록되던 문제**
  - stderr로 오는 줄을 전부 `logger.error()`로 찍고 있었다. uvicorn은 INFO를 stderr로
    내보내므로 "Application startup complete."까지 ERROR로 둔갑해, 로그가 온통 ERROR라
    진짜 에러를 골라낼 수 없었다
  - uvicorn 로그를 애플리케이션 핸들러로 직접 라우팅한다. 접근 로그는 프론트 폴링 때문에
    하루 수만 줄이 되므로 종전처럼 콘솔에만 남긴다
  - stderr 줄은 `WARNING:` 같은 접두어로 레벨을 판별한다 (yt-dlp가 이 형식을 쓴다)
- **커맨드 팔레트에 System Logs가 빠져 있던 문제**
  - 사이드바와 팔레트가 화면 목록을 각자 복사해 갖고 있어 어긋나 있었다. 이름과 아이콘도
    서로 달랐다. 목록을 한곳으로 합쳤다

### Changed
- **채팅 로그 조회 성능** — 파일마다 인덱스(메시지 수 + 1000개마다의 바이트 위치)를 DB에
  캐시해, 목록과 페이지 조회가 파일 전체를 다시 읽지 않는다. 104MB 아카이브 기준
  목록 재방문 251ms → 5ms, 페이지 조회 233ms → 0.5ms. 파일이 커지면 늘어난 부분만
  이어서 세므로 녹화 중에도 전체를 다시 읽지 않는다
- 채팅 로그 파일 I/O를 워커 스레드로 옮겼다. 조회하는 동안 SSE 상태 스트림과 다른 API가
  멈추지 않는다
- 네이티브 `alert()` 두 곳을 앱 토스트로 교체했다

### Added
- **DB 스키마 v2** — `chat_file_index` 테이블. 채팅 로그의 메시지 수와 바이트 오프셋을
  담는 파생 데이터이며, 지워져도 다음 조회에서 다시 만들어진다

---

## [2.0.0] - 2026-08-26

### Added
- **즉시 스캔 버튼**: Dashboard에 「즉시 스캔」 버튼 추가 (파란색, RefreshCw 아이콘)
  - `POST /api/platforms/scan-now` 신규 엔드포인트
  - 폴링 주기 무시하고 전체 또는 특정 채널 즉시 상태 확인
- **X Spaces master URL 파일 저장** (녹화 실패 대비 백업)
  - Space 감지 시 master URL을 `.txt` 파일로 저장 (`{download_dir}/x_spaces_urls/`)
  - 파일에 yt-dlp 다운로드 명령어 포함 — 자동 녹화 실패 시 수동 다운로드 가능
  - `ChannelTask.master_url_file` 필드 추가 (persistence 저장/복원 포함)
- **X Spaces Discord 알림 개선**
  - `auto_record=ON`: "🔴 자동 녹화 시작됨 (실시간 저장 중)"
  - `auto_record=OFF`: "⏸️ 자동 녹화 OFF — 아래 URL로 수동 다운로드 가능"
  - Discord `/download-space` 커맨드에 Space URL (`https://x.com/i/spaces/...`) 직접 입력 지원
  - `_get_spaces_embed()`: `master_url` 우선 표시 (없으면 dynamic m3u8 URL 폴백)
- **`download_space(space_url)` 서비스 메서드**: 채널 등록 없이 Space URL로 직접 다운로드
- **`auth.py` `get_streamlink_options()`**: Streamlink 쿠키 주입 헬퍼 메서드

### Changed
- **프로젝트명 변경: Signal-Recorder → Rookery**
  - `Signal`이 메신저 앱과 충돌해 검색에서 묻히고, `Recorder`가 기능의 일부만 설명했다.
    표기도 4종(`Signal-Recorder` / `signal-recorder` / `signal_recorder` / `Signal Recorder`)이 혼재했다
  - 코드 식별자(`channel`, `recording` 등 도메인 용어)와 저장 폴더 `recordings/` 는 그대로 둔다
  - **DB 파일 `signal_recorder.db` → `rookery.db`**: 기동 시 자동 이관한다.
    `-wal` / `-shm` 사이드카도 함께 옮기고, 이관에 실패하면 빈 DB를 만드는 대신
    기존 파일을 그대로 사용한다
  - **systemd 유닛 `signal-recorder` → `rookery`**: 등록 전에 구버전 유닛을 중지·제거한다.
    남아 있으면 같은 포트를 물고 있어 새 유닛이 뜨지 못한다
  - **설치 경로 `~/signal-recorder` → `~/rookery`**: 기존 설치가 있으면 그대로 이어받는다
  - **관리 명령 `signal-recorder` → `rookery`**
  - 브라우저에 저장된 페이지 타이틀이 옛 기본값과 정확히 일치하면 새 기본값으로 승격한다.
    사용자가 직접 지정한 값은 건드리지 않는다
  - **아직 남은 것**: GitHub 리포지토리 이름. 코드의 리포 슬러그는 실제 리포를 바꾸기 전까지
    그대로 둔다 — 먼저 바꾸면 업데이트 체커가 404를 받고 설치 원라이너가 죽는다
- **알림 설정 화면을 웹훅 우선으로 재배치**
  - Bot 카드가 먼저 오고 Webhook이 "폴백"으로 뒤에 있어, 알림만 필요한 사용자도
    개발자 포털에서 앱을 만들어야 하는 것처럼 보였다
  - Webhook을 기본 경로로 올리고, Bot은 접힌 고급 섹션으로 내렸다
    (이미 설정한 사용자에게는 펼친 채로 보여준다)
- **설치·실행·업데이트 스크립트를 하나로 통합** (`scripts/manage.sh`, `scripts/manage.bat`)
  - 제거: `install.sh`, `install-docker.sh`, `update-docker.sh`, `setup_service.sh`,
    `signal-recorder.service`, `install.bat`, `start.bat`, `start-dev.bat`
  - 색상 변수·출력 헬퍼·OS 감지·저장소 클론·완료 메시지가 스크립트마다 2~3벌씩
    중복되어 있었고, systemd 유닛이 일반 유닛과 템플릿 유닛 두 갈래로 갈라져 있었다
  - 원라이너 하나가 설치와 업데이트를 겸한다. 미설치면 설치, 설치되어 있으면 갱신 후 재시작
  - 설치 후 `signal-recorder` 명령이 등록되어 `status` / `update` / `start` / `stop` /
    `logs` / `service` / `uninstall` 을 한 단어로 실행한다
  - 네이티브 설치 전용이다. Docker는 `docker compose up --build -d` 를 직접 사용한다
  - **기존 사용자 영향**: 원라이너 URL이 `scripts/install.sh` → `scripts/manage.sh` 로 바뀌었다.
    네이티브 설치에는 그동안 업데이트 스크립트가 없었으나 이제 `signal-recorder update` 로 갱신한다.
- **`.gitattributes` 추가**: `*.sh` 는 LF, `*.bat` 은 CRLF로 고정.
  셸 스크립트가 CRLF로 체크아웃되면 셔뱅이 `bash` 로 읽혀 원라이너 설치가 실패한다.
- **Discord 봇 명령을 슬래시 커맨드 전용으로 전환** (기존 `!` 프리픽스 명령 제거)
  - 프리픽스와 슬래시로 중복 구현되어 있던 핸들러 10개 제거 — 공통 로직은 이미 헬퍼로 분리되어 있어 기능 손실 없음
  - `message_content` privileged intent 요구 제거 → Discord 개발자 포털에서 별도 활성화 불필요
  - 빌트인 `!help` 비활성화 (`help_command=None`)
  - **기존 사용자 영향**: `!status`, `!start` 등 프리픽스 명령이 더 이상 동작하지 않습니다. `/status`, `/start`를 사용하세요.


### Fixed
- **X Spaces 종료 감지 버그**: `AudioSpaceById` `state` 미검사로 종료된 Space가 `is_live=True` 유지되던 문제
  - UserTweets 타임라인에 종료 Space가 남아 있어 space_id가 계속 발견되던 근본 원인
  - `state != "Running"` 이면 즉시 `_offline_status()` 반환
  - `.part` 파일 잔류 문제 해결 (5분 이내 폴링에서 종료 감지 → yt-dlp 프로세스 종료)
- **X Spaces 다음 Space master URL 미캡처**: Space 종료 감지 시 `master_url` 등 X Spaces 전용 필드 전체 초기화
  - 미초기화로 인해 `if new_master and not task.master_url:` 조건이 항상 False
- **`toggle_auto_record()` async 누락**: Conductor → RecorderService → API 라우터 전 계층 `await` 누락 수정

### Security
- **Discord 봇 명령 권한 검사 추가**: 기존에는 호출자·채널 검증이 전혀 없어, 봇이 초대된 서버의 누구나 남의 녹화를 시작·중단할 수 있었음
  - `DISCORD_COMMAND_USER_IDS` / `DISCORD_COMMAND_CHANNEL_ID` 설정 추가 (설정 → 알림 탭에서도 변경 가능)
  - 판정은 `_is_authorized()` 단일 지점에서 수행하고, `CommandTree.interaction_check`로 모든 슬래시 커맨드에 일괄 적용
  - 미설정 시 `DISCORD_NOTIFICATION_CHANNEL_ID`를 채널 조건으로 사용하며, 그마저 없으면 모든 명령을 거부 (fail-closed)
  - **기존 사용자 영향**: 알림 채널 밖에서 명령을 사용하던 경우 거부됩니다.


---

## [1.1.0] - 2026-03-24

### Added
- **멀티 플랫폼 감시**: TwitCasting, Twitter Spaces 채널 자동 감시 및 녹화 지원
  - `Platform` 열거형 기반 플랫폼 추상화 (`base.py`)
  - `ChannelTask`에 `platform` 필드 추가, 복합 키(`platform:channel_id`) 방식으로 채널 관리
  - TwitCasting 엔진: TwitCasting API v2 + Streamlink 스트림 추출 (`twitcasting.py`)
  - Twitter Spaces 엔진: 비공식 GraphQL API + m3u8 URL 캡처 (`twitter_spaces.py`)
  - Dashboard에 플랫폼 드롭다운 및 플랫폼 배지(치지직/TwitCasting/Twitter Spaces) 표시
  - 인증 미설정 플랫폼 채널 추가 시 자물쇠 아이콘 + 잠금 처리

- **Twitter Spaces m3u8 캡처 및 수동 캡처 모드**
  - 비공식 GraphQL `UserByScreenName` → `UserTweets` 타임라인 폴링으로 Space 감지
  - Space 라이브 시 `dynamic_playlist.m3u8` URL 자동 추출 및 `channels.json` 영속 저장
  - 429 Rate Limit 대응: 자동 감시 루프 비활성화 → Discord `/capture-space` 수동 캡처 방식 전환
  - Discord 슬래시/프리픽스 커맨드: `/capture-space`, `!capture-space`

- **아카이브 다운로드 기능**
  - TwitCasting 채널 과거 방송 목록 조회 및 다운로드 (`GET /api/archive/twitcasting/{channel_id}`)
  - Twitter Spaces m3u8 URL 직접 입력 다운로드
  - 캡처된 m3u8 URL 목록 조회/다운로드/삭제 API (`/api/archive/spaces/*`)
  - Archive 페이지 신규 추가 (사이드바 메뉴 포함)

- **Twitter 쿠키 만료 감지 + Discord 알림**
  - `verify_cookie()`: `GET /1.1/account/verify_credentials.json` 호출로 쿠키 유효성 24시간 주기 검증
  - 만료 감지 시 Discord 알림 자동 발송 (중복 발송 방지)
  - Discord 커맨드: `/spaces`, `!spaces`, `/download-space`, `!download-space`
  - `GET /api/settings/cookie-status`, `POST /api/settings/cookie-status/check` API 추가

- **Settings 탭 구조 개편**
  - 「일반」「다운로드」「인증」「알림」「외관」「정보」6탭 구조로 전면 재편
  - 인증 탭: Chzzk / TwitCasting / Twitter Spaces 3개 섹션 통합 관리

### Fixed
- 원격 접속 시 API 호출 실패: `API_BASE_URL` 절대경로 → 상대경로(`/api`)로 변경
- Docker `appuser` uid 불일치로 `.env`/`recordings/` 쓰기 실패 → root 실행으로 전환
- Docker 초기 설정 시 컨테이너 내부 경로(`/app/recordings`) 기본값 안내 추가

---

## [1.0.0] - 2026-03-12

### Added
- **채널 모니터링**: 치지직 채널 자동 감시 및 방송 시작 시 녹화 자동 시작
- **라이브 녹화**: streamlink + FFmpeg Hybrid Pipe 엔진을 통한 고품질 녹화
  - 지원 포맷: `ts`, `mp4`, `mkv`
  - 지원 품질: `best`, `1080p`, `720p`, `480p`
- **VOD 다운로드**: 치지직 VOD 및 외부 URL(YouTube 등) 다운로드 지원
  - 동시 다운로드 최대 설정 가능
  - 다운로드 속도 제한 설정 가능
- **채팅 아카이빙**: 녹화 시 실시간 채팅 자동 저장
- **채널 영속성**: `channels.json`으로 채널 목록 자동 저장/복원
- **설정 UI**: Web 기반 설정 화면에서 모든 옵션 변경 가능
- **Discord 봇 연동**: 방송 시작/종료, 녹화 알림 Discord 채널 전송
- **통계 대시보드**: 녹화 현황 및 디스크 사용량 통계 제공

### 배포
- **Docker 지원**: Multi-stage 빌드 Docker 이미지 및 `docker-compose.yml` 제공
- **Windows 배포**: PyInstaller 기반 단독 실행 `.exe` (FFmpeg/streamlink 내장)
  - 시스템 트레이 아이콘 (종료, 브라우저 열기)
  - 서버 시작 시 기본 브라우저 자동 오픈
- **Linux Native 배포**: 설치 스크립트 및 systemd 서비스 템플릿 제공
- **통합 서버**: FastAPI가 React 빌드 파일을 직접 서빙 (포트 하나로 통합)

---

[Unreleased]: https://github.com/eruminyu/Rookery/compare/v2.0.14...HEAD
[2.0.14]: https://github.com/eruminyu/Rookery/compare/v2.0.13...v2.0.14
[2.0.13]: https://github.com/eruminyu/Rookery/compare/v2.0.12...v2.0.13
[2.0.12]: https://github.com/eruminyu/Rookery/compare/v2.0.11...v2.0.12
[2.0.11]: https://github.com/eruminyu/Rookery/compare/v2.0.10...v2.0.11
[2.0.10]: https://github.com/eruminyu/Rookery/compare/v2.0.9...v2.0.10
[2.0.9]: https://github.com/eruminyu/Rookery/compare/v2.0.8...v2.0.9
[2.0.8]: https://github.com/eruminyu/Rookery/compare/v2.0.7...v2.0.8
[2.0.7]: https://github.com/eruminyu/Rookery/compare/v2.0.6...v2.0.7
[2.0.6]: https://github.com/eruminyu/Rookery/compare/v2.0.5...v2.0.6
[2.0.5]: https://github.com/eruminyu/Rookery/compare/v2.0.4...v2.0.5
[2.0.4]: https://github.com/eruminyu/Rookery/compare/v2.0.3...v2.0.4
[2.0.3]: https://github.com/eruminyu/Rookery/compare/v2.0.2...v2.0.3
[2.0.2]: https://github.com/eruminyu/Rookery/compare/v2.0.1...v2.0.2
[2.0.1]: https://github.com/eruminyu/Rookery/compare/v2.0.0...v2.0.1
[2.0.0]: https://github.com/eruminyu/Rookery/compare/v1.1.7...v2.0.0
[1.1.0]: https://github.com/eruminyu/Rookery/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/eruminyu/Rookery/releases/tag/v1.0.0
