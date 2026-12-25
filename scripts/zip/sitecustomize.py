"""zip에 든 파이썬(Rookery.exe)이 켜질 때마다 가장 먼저 실행된다."""

import os
import sys

# 앱이 이 표시를 보고 설정과 데이터를 Rookery.exe 옆에 둔다. (backend/app/core/runtime.py)
sys.rookery_zip = True

# 더블클릭하면 인자가 없다. 인자가 있으면 앱이 yt-dlp를 돌리려고 부른 것이다.
if len(sys.orig_argv) == 1:
    import runpy
    import traceback

    script = os.path.join(os.path.dirname(sys.executable), "app", "backend", "run.py")
    sys.argv = [script]
    code = 0
    try:
        runpy.run_path(script, run_name="__main__")
    except SystemExit as error:
        code = error.code if isinstance(error.code, int) else int(error.code is not None)
    except BaseException:
        traceback.print_exc()
        code = 1
    # 파이썬이 아직 켜지는 도중이라 SystemExit을 그대로 올리면 치명적 오류로 끝난다.
    sys.stdout.flush()
    os._exit(code)
