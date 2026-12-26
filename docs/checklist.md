# 작업 체크리스트

## v2.1.0 Google Drive 자동 업로드·기록 삭제 추가 및 릴리즈 준비 (2026-12-27)

- [x] 끝난 녹화와 VOD를 사용자의 Google Drive에 올리는 기능 추가 (`backend/app/services/uploads.py`, `backend/app/core/rclone.py`, 설정 → 업로드). 기본은 꺼져 있고 원본은 지우지 않음
- [x] 각자의 Google 계정으로 연결하는 순서를 README와 `docs/drive-upload-guide.md`에 정리하고, Windows와 Ubuntu 24.04에서 적힌 그대로 따라 해 확인
- [x] 채팅 로그·지난 시스템 로그·녹화 이력 삭제, 최근 녹화 더 보기 추가
- [x] 릴리즈 시험에서 찾은 문제 수정: Python 3.11에서 저장 폴더를 확인하지 못함, Windows에서 전각 콜론이 든 녹화 파일을 올리지 못함
- [x] 백엔드 전체 테스트 통과 (`1036 passed, 2 skipped`, Windows의 Python 3.11·3.12·3.13과 Ubuntu 24.04) 및 프런트엔드 TypeScript 검사·프로덕션 빌드 통과
- [x] 백엔드·npm 패키지·lockfile·CHANGELOG·README 버전을 `2.1.0`으로 통일, GitHub의 자동 테스트를 Python 3.11~3.13으로 확대
- [x] exe와 zip 빌드 통과. 빈 폴더 신규 설치, FFmpeg 자동 설치, 치지직·YouTube 라이브 녹화, VOD 다운로드, 녹화 파일 업로드, v2.0.14 데이터 이어 쓰기와 되돌리기, `rookery update`(Ubuntu 서비스) 확인
- [ ] 실제 Google 계정으로 업로드 확인 (미검증. 위의 업로드 확인은 실제 rclone 1.76.1을 시험용 Google 서버에 연결해 진행)

빌드 산출물

| 파일 | 크기 | SHA-256 |
|---|---|---|
| `dist/Rookery-v2.1.0-windows-x64.exe` | 35,782,438 bytes | `4CA3ADD2AE578B600EA89EE00A16A58461C93B7E1E14986C1C6AE3C134E65BC8` |
| `dist/Rookery-v2.1.0-windows-x64.zip` | 35,227,847 bytes | `99AD257EAD8147ECEB06C60BE26E21151EBBEA7910A6058722B64C7A12B09C3C` |

## v2.0.14 스마트 앱 컨트롤용 zip 추가·전체 점검 수정 및 릴리즈 준비 (2026-12-26)

- [x] 파이썬 재단이 서명한 파이썬으로 같은 앱을 실행하는 zip 추가 (`scripts/build_zip.py`, `backend/app/core/runtime.py`, 이슈 #1)
- [x] 스마트 앱 컨트롤을 켠 윈도우 11(25H2) 가상 머신 두 대에서 zip 실행 확인. v2.0.13 exe는 한 대에서는 신고된 것과 같은 창으로 차단됐고, 다른 한 대에서는 실행됨
- [x] 배포본에 든 오픈소스의 라이선스 목록 생성(`scripts/third_party_licenses.py`)과 GPL인 `mutagen` 제외
- [x] 전체 점검에서 찾은 문제 수정 (내용은 `docs/CHANGELOG.md`의 2.0.14)
- [x] 백엔드 전체 테스트 통과 (`882 passed, 2 skipped`, Windows와 Ubuntu 24.04) 및 프런트엔드 TypeScript 검사·프로덕션 빌드 통과
- [x] 백엔드·npm 패키지·lockfile·CHANGELOG·README 버전을 `2.0.14`로 통일, 테스트 기준선을 `882 passed`로 갱신
- [x] exe와 zip 빌드 통과. 빈 폴더 신규 설치, FFmpeg 자동 설치, 치지직·YouTube 라이브 녹화, VOD 다운로드, v2.0.13 데이터 이어 쓰기(Windows exe, Ubuntu 서비스) 확인

빌드 산출물

| 파일 | 크기 | SHA-256 |
|---|---|---|
| `dist/Rookery-v2.0.14-windows-x64.exe` | 35,710,092 bytes | `78D9FDEE4A9AB3267E000A5F3AEC7F92A2A5EC7B1BC754E0A04B793016C68A76` |
| `dist/Rookery-v2.0.14-windows-x64.zip` | 35,187,171 bytes | `BA6619F41D5DECAF331D3F82D47E15CF5A185247C4354B58746E0E68B33FEC59` |

## v2.0.13 유튜브 연령 제한·멤버십 대응 인증(브라우저 로그인·cURL/쿠키 붙여넣기·파일 업로드) 추가 및 릴리즈 준비 (2026-11-01)

- [x] TDD 테스트(`backend/tests/test_youtube_cookies.py`) 먼저 작성 (cURL bash/cmd 변환, Cookie 헤더 변환, Netscape 통과, 필수 세션 쿠키 검증, 임시 사본 대여, 엔드포인트 테스트)
- [x] `backend/app/engine/youtube_cookies.py` 구현: 로컬 Chrome/Edge/Brave 로그인 창 실행 후 CDP(`Storage.getCookies`)로 자동 추출·저장(`login_youtube_via_browser`), `Copy as cURL`·`Cookie:` 헤더·Netscape 변환(`convert_to_netscape_cookies`), 연령 제한·멤버십 전용 즉시 판별(`explain_youtube_unplayable`)
- [x] `borrow_cookie_file`(`twitcasting.py`) 및 `VodEngine`(`vod.py`)에 유튜브 쿠키 임시 사본 대여 및 연령 제한/멤버십 전용 헛된 재시도 방지 연동
- [x] `/api/platforms/youtube/browser-login`, `/api/platforms/youtube/cookie-text`, `/api/platforms/youtube/cookie`, `DELETE /api/platforms/youtube/cookie` API 및 프런트엔드 `[설정 → 인증 → YouTube]` UI(`AuthTab.tsx`) 구현
- [x] 백엔드 전체 테스트 통과 (`292 passed, 29 skipped`, 신규 테스트 10개) 및 프런트엔드 TypeScript 검사·프로덕션 빌드 통과
- [x] 백엔드·npm 패키지·lockfile·CHANGELOG·README 버전을 `2.0.13`으로 통일, 테스트 기준선을 `292 passed`로 갱신
- [x] PyInstaller Windows one-file 실행 파일 빌드 통과 (`FileVersion`·`ProductVersion` `2.0.13`)

빌드 산출물: `dist/Rookery.exe` (40,033,810 bytes)

SHA-256: `7BEBA6F98A98A306E2DF1E79C9B7148DAABA30554DE5F6C92F75A9323631E139`

## v2.0.12 유튜브 VOD 다운로드 Requested format is not available 오류 수정 및 릴리즈 준비 (2026-11-01)

- [x] 유튜브 `tv_samsung` 스트림의 초기 403 응답 원인이 5초 스킵 가능 광고 타이머(`available_at`)이며, `-tv_samsung`·`-android_vr` 제외 시 `visionos` 단일 클라이언트 실패 및 구버전 `yt-dlp` 환경에서 `Requested format is not available` 오류가 발생하는 근본 원인 규명
- [x] `VodEngine._build_ytdlp_options` 및 `get_video_info`에서 `extractor_args` 플레이어 클라이언트 강제 제외(`-tv_samsung`, `-android_vr`) 제거, 기본 클라이언트 체인(`tv_samsung`, `visionos`, `web`) 복원
- [x] `backend/requirements.txt`에 `yt-dlp[default]>=2026.10.26` 최소 버전 고정
- [x] 백엔드 전체 테스트 통과 (`282 passed, 29 skipped`) 및 프런트엔드 TypeScript 검사·프로덕션 빌드 통과
- [x] 백엔드·npm 패키지·lockfile·CHANGELOG·README 버전을 `2.0.12`로 통일
- [x] PyInstaller Windows one-file 실행 파일 빌드 통과 (`FileVersion`·`ProductVersion` `2.0.12`)

빌드 산출물: `dist/Rookery.exe` (40,019,771 bytes)

SHA-256: `BC780CE37149B4E2D0D448B562D75F40EAD2454FB4FCA20AC3EE7CB23C8A3734`

## v2.0.11 유튜브 VOD 다운로드 403 Forbidden 오류 수정 및 릴리즈 준비 (2026-11-01)

- [x] 유튜브 CDN(`googlevideo.com`)이 `tv_samsung`·`android_vr` 클라이언트의 스트림 URL을 403 Forbidden으로 차단하며 `visionos` 포맷을 덮어쓰는 원인 확인
- [x] `VodEngine._build_ytdlp_options` 및 `get_video_info`에 `extractor_args: {"youtube": {"player_client": ["default", "-tv_samsung", "-android_vr"]}}` 및 `js_runtimes: {"deno": {}, "node": {}}` 적용
- [x] `VodEngine._QUALITY_MAP`의 `best` 프리셋을 `"bestvideo*+bestaudio/best"`로 변경해 유튜브 단일 파일(360p) 대신 최고 화질 비디오+오디오 병합(1080p60 등) 선택
- [x] `requirements.txt`, `scripts/manage.sh`, `scripts/manage.bat`에 `yt-dlp[default]` 최신 버전 유지 반영 및 `rookery.spec`에 `yt_dlp_ejs` 서브모듈·번들 JS 데이터 포함
- [x] `frontend/src/utils/vodError.ts`에서 스트림 데이터 다운로드 단계의 `HTTP Error 403`(`unable to download video data`)을 삭제/비공개 영상과 분리해 `스트림 접근 거부 (403)`으로 진단
- [x] 백엔드 전체 테스트 통과 (`282 passed, 29 skipped`) 및 프런트엔드 TypeScript 검사·프로덕션 빌드 통과
- [x] 백엔드·npm 패키지·lockfile·CHANGELOG·README 버전을 `2.0.11`로 통일
- [x] PyInstaller Windows one-file 실행 파일 빌드 통과 (`FileVersion`·`ProductVersion` `2.0.11`)

빌드 산출물: `dist/Rookery.exe` (40,021,168 bytes)

SHA-256: `2B1C485CBC5A3356E0CE9A238133DB2C010DB395638C408C55DFBE9A56A31A13`

## v2.0.10 치지직 VOD HLS 다운로드 오류 수정 및 오류 원인 팝업 도입·릴리즈 준비 (2026-10-26)

- [x] 인코딩 전 치지직 다시보기(`liveRewindPlaybackJson` 기반 fMP4 HLS)에서 `#EXT-X-DISCONTINUITY` 뒤 중복 `#EXT-X-MAP`으로 `HlsFD`가 중단되는 원인 확인 및 방어 패치 적용
- [x] `http_headers["Cookie"]` 대신 재사용 가능한 Netscape 쿠키 스트림(`cookiefile`) 전달로 `Deprecated Feature` 경고 제거 및 `.naver.com` 쿠키 범위 보정
- [x] `_classify_stderr_line`에서 `Deprecated Feature:` 접두어를 `WARNING` 레벨로 분류
- [x] 치지직 성인 인증·삭제·비공개 영상 즉시 판별(`explain_chzzk_unplayable`), 클립 실패 시 원본 URL 복원, 화질 프리셋(`1080p`/`720p`/`480p`) 셀렉터 매핑 추가
- [x] VOD 다운로드 실패 시 자동 팝업 모달(`VodErrorModal`) + 토스트 알림 및 카드별 '오류 원인 보기' 버튼 추가
- [x] 백엔드 전체 테스트 통과 (`282 passed, 29 skipped`, 기준선 대비 새 테스트 8개)
- [x] 프런트엔드 TypeScript 검사와 프로덕션 빌드 통과
- [x] 백엔드·npm 패키지·lockfile·CHANGELOG·README 버전을 `2.0.10`으로 통일, 테스트 기준선을 `282 passed`로 갱신
- [x] PyInstaller Windows one-file 실행 파일 빌드 통과 (`FileVersion`·`ProductVersion` `2.0.10`)

빌드 산출물: `dist/Rookery.exe` (34,753,169 bytes)

SHA-256: `C1CE425474BAFB23852B00491E5D4391D56047BB7FA9E7A869E189ABBA9C2752`

## v2.0.9 VOD 재시도 슬롯 교착 수정·릴리즈 준비 (2026-09-26)

- [x] 재시도가 세마포어 슬롯을 쥔 채 재귀하며 슬롯을 하나 더 얻으려는 원인 확인 (`asyncio.Semaphore`는 재진입 불가)
- [x] 실패 테스트 먼저 작성: 동시 개수 1에서 혼자 실패, 기본값 3에서 세 작업이 한꺼번에 실패 (수정 전 둘 다 5초 타임아웃)
- [x] 한 번의 시도만 슬롯을 쥐도록 `_attempt_download`로 분리하고, 슬롯을 반납한 뒤 백오프·재시도
- [x] 백오프 간격(3초·6초)·오류 메시지·취소 처리·재시도 불가 오류 즉시 중단은 그대로 유지
- [x] `test_other_failures_still_retry`에서 동시 개수를 3으로 올려 두던 우회 코드 제거
- [x] 백엔드 전체 테스트 통과 (`274 passed, 29 skipped`, 기준선 대비 새 테스트 2개)
- [x] 프런트엔드 TypeScript 검사와 프로덕션 빌드 통과
- [x] 백엔드·npm 패키지·lockfile·CHANGELOG·README 버전을 `2.0.9`로 통일, 테스트 기준선을 `274 passed`로 갱신
- [x] PyInstaller Windows one-file 실행 파일 빌드 통과
- [x] 빈 폴더에서 실행 파일의 헬스 API(`version 2.0.9`)·최초 설정 상태·내장 SPA·정적 파일·SPA 폴백 확인, 첫 실행에서 `bin/yt-dlp.exe` 자동 설치 확인
- [x] 실행 파일의 `FileVersion`·`ProductVersion`이 `2.0.9`인지 확인

빌드 산출물: `dist/Rookery.exe` (37,924,356 bytes)

SHA-256: `FE9EF4CB10F5EC1552D3B44DC3A0EACA13D8BB3C55D09F25442F0009B5F73F65`

## v2.0.8 로그인 전용 TwitCasting 아카이브 처리·릴리즈 준비 (2026-09-24)

- [x] 로그인 전용 아카이브 페이지에 영상 주소 대신 `Login required to watch` 안내만 있는 것 확인
- [x] yt-dlp가 `Failed to get m3u8 playlist`로 끝날 때만 페이지를 받아 차단 이유 판별
- [x] 로그인 전용·비밀번호 영상은 재시도 없이 한국어 이유를 남기고 실패 처리
- [x] 네트워크 오류 등 다른 실패는 기존처럼 재시도하는지 테스트로 확인
- [x] 실제 로그인 전용 아카이브로 확인: 1회 시도·약 1.6초 만에 이유 표시 (이전: 3회 재시도 후 yt-dlp 버그 제보 문구)
- [x] 백엔드·npm 패키지·lockfile·CHANGELOG·README 버전을 `2.0.8`로 통일
- [x] 백엔드 전체 테스트 통과 (`272 passed, 29 skipped`)
- [x] 프런트엔드 TypeScript 검사와 프로덕션 빌드 통과
- [x] PyInstaller Windows one-file 실행 파일 빌드 통과
- [x] 빈 폴더에서 실행 파일의 헬스 API·최초 설정 상태·내장 SPA·정적 파일 확인
- [x] 실행 파일의 `FileVersion`·`ProductVersion`이 `2.0.8`인지 확인

빌드 산출물: `dist/Rookery.exe` (37,922,532 bytes)

SHA-256: `562308081299F0800AC397EB97B358F19C43F2917D9FDF3E37FF004C38AB3399`

## v2.0.6 대시보드 플랫폼 메뉴 수정·릴리즈 준비 (2026-09-05)

- [x] `PageHeader`의 `overflow-hidden`이 플랫폼 목록을 자르는 원인 확인
- [x] 장식 배경에만 잘림을 적용하고 헤더 액션 메뉴는 밖으로 표시
- [x] 모바일에서 플랫폼 메뉴를 왼쪽 기준으로 배치하고 최대 높이·세로 스크롤 적용
- [x] 프런트엔드 TypeScript 검사와 프로덕션 빌드 통과 (`npm run build`)
- [x] 격리된 Edge 브라우저 테스트 3개 통과: 1440×900, 390×844, 640×280
- [x] 네 플랫폼 항목의 클릭 가능 영역, YouTube 선택·입력 안내 변경·메뉴 닫힘, 낮은 창의 내부 스크롤 확인
- [x] 기존 헤더 잘림 속성을 복원하면 YouTube 항목이 가려지는 것을 테스트에서 재현
- [x] 백엔드·npm 패키지·lockfile·CHANGELOG 버전을 `2.0.6`으로 통일
- [x] 백엔드 전체 테스트 통과 (`242 passed, 29 skipped`)
- [x] PyInstaller Windows one-file 실행 파일 빌드 통과
- [x] 깨끗한 폴더에서 실행 파일의 헬스 API·내장 SPA·최초 설정 상태 확인
- [x] 실행 파일의 `FileVersion`·`ProductVersion`이 `2.0.6`인지 확인

브라우저 검증은 테스트 전용 API 모의 응답으로 수행했다. 실제 채널 추가 요청이나 녹화는 실행하지 않았다.
로컬 검증 스크립트: `build/platform-menu-regression.cjs` (Git 제외, Playwright 런타임 필요).

빌드 산출물: `dist/Rookery.exe` (38,076,862 bytes)

SHA-256: `C2DCF670B93CB31FE56560F941E9690685B18D308EB8639B291E758C6AF13A4E`

## v2.0.5 릴리즈 준비 (2026-08-29)

- [x] `main`과 `origin/main`이 같은 커밋인지 확인
- [x] `v2.0.4` 이후 릴리즈 대상이 정확히 6개 커밋인지 확인
- [x] 백엔드·npm 패키지·lockfile 버전을 `2.0.5`로 통일
- [x] CHANGELOG 릴리즈 항목과 비교 링크 갱신
- [x] 릴리즈 메타데이터 일관성 회귀 테스트 추가
- [x] 백엔드 전체 테스트 통과 (`242 passed, 29 skipped`)
- [x] FastAPI `0.135.2`와 CI의 `0.141.1` 환경에서 동일한 결과 확인
- [x] 프런트엔드 TypeScript 검사와 프로덕션 빌드 통과
- [x] PyInstaller Windows one-file 실행 파일 빌드 통과
- [x] 빈 폴더에서 실행 파일의 헬스 API와 내장 프런트엔드 응답 확인
- [x] 실행 파일의 `FileVersion`·`ProductVersion`이 `2.0.5`인지 확인

빌드 산출물: `dist/Rookery.exe`

SHA-256: `1BF0E47C3AEF834B2E0CB5BE31006B8815B0BB0BA8A28C6338DA16EB56D1D868`
