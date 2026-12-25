"""하위 프로세스 제어 테스트 (실제 프로세스를 띄운다)."""

import asyncio
import sys
import time

import pytest

from app.core.process import SPAWN_OPTIONS, drain, kill_tree, stop_tree

# 자식을 하나 더 띄우고, 자식은 살아 있는 동안 파일에 계속 덧붙인다.
_PARENT = """
import subprocess, sys, time
child = "import sys, time\\nwhile True:\\n open(sys.argv[1], 'a').write('x'); time.sleep(0.05)"
subprocess.Popen([sys.executable, "-c", child, sys.argv[1]])
time.sleep(60)
"""


async def _spawn(*args, **kwargs):
    return await asyncio.create_subprocess_exec(sys.executable, *args, **SPAWN_OPTIONS, **kwargs)


async def _wait_until(condition, timeout=10.0):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "제한 시간 안에 조건이 충족되지 않았습니다."
        await asyncio.sleep(0.02)


@pytest.mark.asyncio
@pytest.mark.parametrize("finish", [kill_tree, lambda proc: stop_tree(proc, timeout=1.0)])
async def test_grandchildren_are_stopped_too(tmp_path, finish):
    """맨 위 프로세스만 끝내면 실제로 녹화하는 손자 프로세스가 남는다."""
    heartbeat = tmp_path / "beat"
    proc = await _spawn("-c", _PARENT, str(heartbeat))
    await _wait_until(heartbeat.exists)

    await finish(proc)
    await proc.wait()

    await asyncio.sleep(0.3)
    size = heartbeat.stat().st_size
    await asyncio.sleep(0.3)
    assert heartbeat.stat().st_size == size


@pytest.mark.asyncio
async def test_drain_reads_everything_but_keeps_only_the_tail():
    code = "import sys; sys.stderr.write('a' * 300_000 + ' 마지막 줄')"
    proc = await _spawn("-X", "utf8", "-c", code, stderr=asyncio.subprocess.PIPE)
    text = await asyncio.wait_for(drain(proc.stderr, keep=100), timeout=20)
    assert await proc.wait() == 0
    assert text.endswith("마지막 줄")
    assert len(text) <= 100


@pytest.mark.asyncio
async def test_stopping_an_ended_process_is_harmless():
    proc = await _spawn("-c", "pass")
    await proc.wait()
    await stop_tree(proc)
    await kill_tree(proc)
