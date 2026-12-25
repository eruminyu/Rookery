@echo off
if "%~1"=="--utf8" goto :main
chcp 65001 >nul
if /i "%~1"=="start" cmd /d /c ""%~f0" --utf8 %*" <nul && exit /b 0 || exit /b 1
cmd /d /c ""%~f0" --utf8 %*" && exit /b 0 || exit /b 1

:main
REM cmd는 켜질 때의 코드 페이지를 기준으로 배치 파일의 줄 시작을 찾는다. 한국어 Windows의 949에서
REM 켜진 cmd는 도중에 65001로 바꿔도 한글 줄의 뒷부분을 명령으로 실행한다. 그래서 코드 페이지를
REM 먼저 바꾸고 cmd를 새로 띄워 이 파일을 읽는다. start에서 입력을 비우는 것은 Ctrl+C로 서버를 끌 때
REM "일괄 작업을 끝내시겠습니까"를 두 번 묻지 않게 하기 위해서다.
shift /1
setlocal

REM ═══════════════════════════════════════════════════════════
REM  Rookery — 통합 관리 스크립트 (Windows)
REM
REM    scripts\manage.bat install    의존성 설치 + 프론트엔드 빌드
REM    scripts\manage.bat start      서버 실행
REM    scripts\manage.bat dev        개발 모드 (백엔드/프론트 창 분리)
REM    scripts\manage.bat update     최신 코드로 갱신 후 재설치
REM    scripts\manage.bat status     상태 확인
REM ═══════════════════════════════════════════════════════════

cd /d "%~dp0\.."
set "ROOT=%CD%"
set "VENV=%ROOT%\backend\.venv"
set "PY=%VENV%\Scripts\python.exe"

REM yt-dlp가 3.11부터 지원하고, chzzkpy가 고정한 aiohttp는 3.14용 설치 파일이 없어
REM 컴파일러 없이는 설치되지 않는다.
set "PYTHON_RANGE=import sys; sys.exit(not (3, 11) <= sys.version_info[:2] <= (3, 13))"
REM 가상환경을 만들다 중단되면 pip이 없는 채로 남으므로 pip까지 확인한다.
set "VENV_CHECK=import sys, pip; sys.exit(sys.version_info < (3, 11))"

set "CMD=%~1"
if "%CMD%"=="" goto :help
if /i "%CMD%"=="help"      goto :help
if /i "%CMD%"=="--help"    goto :help
if /i "%CMD%"=="install"   goto :install
if /i "%CMD%"=="start"     goto :start
if /i "%CMD%"=="dev"       goto :dev
if /i "%CMD%"=="update"    goto :update
if /i "%CMD%"=="status"    goto :status

echo [!] 알 수 없는 명령: %CMD%
echo.
goto :help


:install
echo.
echo ^> Python 가상환경
REM Python을 지우거나 옮기면 폴더만 남으므로 실제로 실행되는지 확인한다.
"%PY%" -c "%VENV_CHECK%" >nul 2>&1
if not errorlevel 1 (
    echo   [+] 이미 존재함
    goto :install_deps
)
call :find_python
if not defined PYTHON (
    echo [X] 사용할 수 있는 Python을 찾지 못했습니다. Python 3.12를 설치해 주세요.
    echo     https://www.python.org/downloads/  ^(3.11~3.13에서 동작합니다^)
    exit /b 1
)
if exist "%VENV%" echo   [!] 지금 있는 가상환경은 쓸 수 없어 다시 만듭니다.
call %PYTHON% -m venv --clear "%VENV%"
if errorlevel 1 (
    echo [X] 가상환경을 만들지 못했습니다. 실행 중인 Rookery가 있으면 종료한 뒤 다시 시도하세요.
    exit /b 1
)
echo   [+] 생성 완료

:install_deps
echo.
echo ^> Python 의존성
"%PY%" -m pip install --upgrade pip -q
"%PY%" -m pip install -r "%ROOT%\backend\requirements.txt" -q
if errorlevel 1 (
    echo [X] 의존성 설치 실패
    exit /b 1
)
"%PY%" -m pip install --upgrade "yt-dlp[default]" -q
if errorlevel 1 (
    echo [X] yt-dlp 설치 실패
    exit /b 1
)
echo   [+] 설치 완료

echo.
echo ^> 프론트엔드 빌드
where npm >nul 2>&1
if errorlevel 1 (
    echo   [!] npm을 찾을 수 없어 빌드를 건너뜁니다.
    echo       Node.js 20 이상을 설치하면 웹 UI를 빌드할 수 있습니다: https://nodejs.org
    goto :install_done
)
pushd "%ROOT%\frontend"
call npm ci --no-audit --no-fund --loglevel=error
if not errorlevel 1 call npm run build
if errorlevel 1 (
    popd
    echo [X] 프론트엔드 빌드 실패. 위 메시지를 확인하세요.
    exit /b 1
)
popd
echo   [+] 빌드 완료

:install_done
echo.
echo [완료] 실행: scripts\manage.bat start
echo.
exit /b 0


:start
call :require_venv
if errorlevel 1 exit /b 1
call :read_env
REM 앱의 기본값은 다른 기기의 접속도 받는 0.0.0.0이다. 이 명령으로 켠 서버는 지금까지 이 PC에서만
REM 접속할 수 있었고 앱에는 로그인이 없으므로, HOST를 직접 정한 경우에만 넓힌다.
if not defined APP_HOST (
    set "APP_HOST=127.0.0.1"
    set "HOST=127.0.0.1"
)
echo [INFO] 서버를 시작합니다. 종료하려면 Ctrl+C 를 누르세요.
echo [INFO] 접속: http://localhost:%APP_PORT%
if not "%APP_HOST%"=="127.0.0.1" if /i not "%APP_HOST%"=="localhost" (
    echo [INFO] HOST=%APP_HOST% 설정에 따라 다른 기기에서도 접속할 수 있습니다.
)
echo.
"%PY%" "%ROOT%\backend\run.py"
exit /b %errorlevel%


:dev
call :require_venv
if errorlevel 1 exit /b 1
echo [INFO] 개발 서버를 시작합니다 (백엔드 / 프론트엔드 창이 각각 열립니다).
start "Rookery — Backend"  cmd /k ""%PY%" -m uvicorn app.main:app --reload --app-dir backend --timeout-graceful-shutdown 5"
start "Rookery — Frontend" cmd /k "cd /d "%ROOT%\frontend" && npm run dev"
echo [INFO] 두 창이 열렸습니다.
goto :eof


:update
where git >nul 2>&1
if errorlevel 1 (
    echo [X] git을 찾을 수 없습니다. https://git-scm.com 에서 설치하세요.
    exit /b 1
)
echo.
echo ^> 최신 코드 가져오기
REM cmd는 배치 파일을 실행하면서 한 줄씩 읽는다. pull이 이 파일을 바꾸면 다음 줄부터 엉뚱한 곳을
REM 읽게 되므로, 괄호로 묶어 미리 읽게 하고 설치는 새로 받은 파일을 처음부터 실행한다.
(
    git -C "%ROOT%" pull --ff-only
    if errorlevel 1 (
        echo [X] 업데이트 실패. 로컬 변경사항이 있는지 확인하세요.
        exit /b 1
    )
    echo   [+] 완료
    "%~f0" install
)


:status
echo.
if exist "%ROOT%\backend\app\version.py" (
    for /f "tokens=2 delims==" %%v in ('findstr /r "^__version__" "%ROOT%\backend\app\version.py"') do (
        for %%w in (%%v) do echo   버전   %%~w
    )
)
echo   경로   %ROOT%
"%PY%" -c "" >nul 2>&1
if errorlevel 1 (echo   환경   미구성 - manage.bat install 필요) else (echo   환경   구성됨)

call :read_env
echo   포트   %APP_PORT%
curl -sf http://localhost:%APP_PORT%/health >nul 2>&1
if errorlevel 1 (echo   서버   응답 없음) else (echo   서버   응답 정상)
echo.
goto :eof


:help
echo.
echo   Rookery 관리 명령
echo.
echo     scripts\manage.bat install    의존성 설치 + 프론트엔드 빌드
echo     scripts\manage.bat start      서버 실행
echo     scripts\manage.bat dev        개발 모드 (백엔드/프론트 창 분리)
echo     scripts\manage.bat update     최신 코드로 갱신 후 재설치
echo     scripts\manage.bat status     상태 확인
echo.
echo   Linux / macOS 에서는 scripts/manage.sh 를 사용하세요.
echo.
goto :eof


REM ── 공통 처리 ──────────────────────────────────────────────

:require_venv
"%PY%" -c "" >nul 2>&1
if not errorlevel 1 exit /b 0
echo [X] 가상환경이 없거나 실행할 수 없습니다. 먼저 실행하세요: scripts\manage.bat install
exit /b 1


REM 쓸 수 있는 Python을 찾아 PYTHON에 담는다. 자동 테스트가 도는 3.12를 먼저 고른다.
:find_python
set "PYTHON="
REM py 실행기는 설정에 따라 없는 버전을 내려받아 설치하기도 하므로 찾기만 하게 한다.
set "PYTHON_MANAGER_AUTOMATIC_INSTALL=false"
for %%p in ("py -3.12" "python" "py -3.13" "py -3.11") do (
    if not defined PYTHON (
        call %%~p -c "%PYTHON_RANGE%" >nul 2>&1
        if not errorlevel 1 set "PYTHON=%%~p"
    )
)
exit /b 0


REM 앱과 같은 규칙으로 HOST와 PORT를 찾는다. 환경 변수, .env 순서로 우선한다.
:read_env
set "APP_HOST=%HOST%"
set "APP_PORT=%PORT%"
set "ENV_FILE=%ROOT%\.env"
if not exist "%ENV_FILE%" set "ENV_FILE=%ROOT%\backend\.env"
if exist "%ENV_FILE%" (
    for /f "usebackq eol=# tokens=1,2 delims==' " %%a in ("%ENV_FILE%") do (
        if /i "%%a"=="HOST" if not defined HOST set "APP_HOST=%%~b"
        if /i "%%a"=="PORT" if not defined PORT set "APP_PORT=%%~b"
    )
)
if not defined APP_PORT set "APP_PORT=8000"
exit /b 0
