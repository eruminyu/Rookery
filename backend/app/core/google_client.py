"""
Rookery: Google에 등록한 이 앱의 이름표

'Google로 로그인'을 누른 사용자에게 어느 앱의 요청인지 알려 주는 값이다. 누구의 로그인 정보도 아니다.

등록하면 계속 관리해야 해서 일부러 비워 두었다. 비어 있으면 화면에 로그인 버튼이 나오지 않고, 사용자가
rclone에 직접 등록한 Drive만 쓴다. 두 값을 채우면 버튼이 나온다. 유형은 'TV 및 입력 제한 기기'여야 한다.
다시 빌드하지 않고 시험할 때는 .env의 GOOGLE_CLIENT_ID와 GOOGLE_CLIENT_SECRET에 적는다.

설치형 앱은 누구나 내려받아 열어 볼 수 있으므로 Google도 여기 적힌 비밀번호를 비밀로 다루지 않는다
(https://developers.google.com/identity/protocols/oauth2#installed). 이 값을 알아도 사용자가 직접
로그인해 허용하지 않으면 아무 Drive에도 접근할 수 없다.
"""

GOOGLE_CLIENT_ID = ""
GOOGLE_CLIENT_SECRET = ""
