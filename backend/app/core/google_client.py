"""
Rookery: Google에 등록한 이 앱의 이름표

'Google로 로그인'을 누른 사용자에게 어느 앱의 요청인지 알려 주는 값이다. 누구의 로그인 정보도 아니다.

설치형 앱은 누구나 내려받아 열어 볼 수 있으므로 Google도 여기 적힌 비밀번호를 비밀로 다루지 않는다
(https://developers.google.com/identity/protocols/oauth2#installed). 이 값을 알아도 사용자가 직접
로그인해 허용하지 않으면 아무 Drive에도 접근할 수 없다.

비어 있으면 로그인 버튼 대신 직접 설정한 rclone만 쓸 수 있다. 다른 등록을 쓰려면 .env의
GOOGLE_CLIENT_ID와 GOOGLE_CLIENT_SECRET에 적는다. 유형은 'TV 및 입력 제한 기기'여야 한다.
"""

GOOGLE_CLIENT_ID = ""
GOOGLE_CLIENT_SECRET = ""
