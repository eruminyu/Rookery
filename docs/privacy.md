# 개인정보 처리방침

[English](#english)

Rookery는 사용자의 컴퓨터나 서버에서 실행되는 오픈소스 프로그램입니다. 개발자는 서버를 운영하지 않으며, Rookery가 다루는 정보를 받거나 볼 수 없습니다.

이 문서는 선택 기능인 [Google Drive 업로드](drive-upload-guide.md)가 Google 계정을 어떻게 쓰는지 설명합니다. 이 기능에 로그인하지 않으면 Google 계정 정보를 전혀 다루지 않습니다.

## 요청하는 권한

`https://www.googleapis.com/auth/drive.file` 하나만 요청합니다. Rookery가 만든 파일과 폴더만 보고 바꿀 수 있으며, Drive의 다른 파일은 볼 수 없습니다.

## 사용하는 정보

| 정보 | 쓰는 이유 | 저장 위치 |
|---|---|---|
| 로그인 토큰 | 사용자의 Drive에 파일 올리기 | 사용자 기기의 `data/rclone.conf` |
| 계정의 이메일 주소 | 연결된 계정을 설정 화면에 표시 | 사용자 기기의 `data/rclone.conf` |
| 올린 파일의 이름, 크기, MD5, Drive 파일 ID | 제대로 올라갔는지 확인하고 두 번 올리지 않기 | 사용자 기기의 `data/rookery.db` |
| Drive의 남은 용량 | 화면에 표시하고 부족하면 알리기 | 저장하지 않음 |

소스로 실행하거나 Linux에 설치했다면 `data/` 대신 `backend/data/`입니다.

## 전달하는 정보

파일과 로그인 정보는 사용자의 기기와 Google 사이에서만 오갑니다. 전송은 사용자의 기기에서 실행되는 오픈소스 프로그램 [rclone](https://rclone.org/)이 맡습니다. Google에서 받은 정보를 개발자나 다른 회사에 보내지 않고, 광고나 AI 학습에 쓰지 않습니다.

사용자가 Discord 알림을 직접 연결했다면 업로드 결과(파일 이름, 개수와 용량, Drive의 남은 용량)가 사용자가 정한 Discord 채널로 전송됩니다. 계정의 이메일 주소와 로그인 토큰은 보내지 않습니다.

Rookery가 Google API에서 받은 정보를 사용하고 전달하는 방식은 제한적 사용(Limited Use) 요구사항을 포함한 [Google API 서비스 사용자 데이터 정책](https://developers.google.com/terms/api-services-user-data-policy)을 따릅니다.

## 지우는 방법

- **설정 → 업로드 → 연결 해제**를 누르면 기기에 저장된 로그인 토큰과 이메일 주소가 지워집니다.
- Google에 남은 권한은 Google 계정의 [연결된 앱](https://myaccount.google.com/linkedapps)에서 없앨 수 있습니다.
- 이미 올린 파일은 사용자의 Drive에 그대로 남으며, 사용자가 직접 지울 수 있습니다.

## 문의

[GitHub Issues](https://github.com/eruminyu/Rookery/issues)에 남겨 주세요. 공개되는 곳이므로 개인정보는 적지 마세요.

---

## English

Rookery is an open-source program that runs on your own computer or server. The developer operates no server and cannot receive or see any data Rookery handles.

**Google Drive upload** is an optional feature. If you never sign in, Rookery does not access any Google account data.

- **Scope:** only `https://www.googleapis.com/auth/drive.file`. Rookery can see and change only the files and folders it created. It cannot see anything else in your Drive.
- **Data used:** sign-in tokens (to upload to your Drive), your account email address (to show which account is connected), the name, size, MD5 and Drive file ID of uploaded files (to verify uploads and avoid duplicates), and your remaining Drive storage (shown on screen, not stored).
- **Storage:** on your device only, in `data/rclone.conf` and `data/rookery.db`.
- **Sharing:** data moves only between your device and Google. It is never sent to the developer or any other company, and never used for advertising or AI training. If you connect your own Discord notifications, upload results (file names, counts, sizes and remaining Drive storage) are sent to the Discord channel you chose. Your email address and tokens are never sent there.
- **Deletion:** **Settings → Upload → Disconnect** (설정 → 업로드 → 연결 해제) removes the tokens and email address from your device. You can revoke Rookery's access in your Google Account's [linked apps](https://myaccount.google.com/linkedapps). Files already uploaded stay in your Drive until you delete them.

Rookery's use and transfer of information received from Google APIs adheres to the [Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy), including the Limited Use requirements.

Questions: [GitHub Issues](https://github.com/eruminyu/Rookery/issues). Issues are public, so please do not include personal information.
