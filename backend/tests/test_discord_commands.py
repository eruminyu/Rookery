"""
test_discord_commands.py
Discord 슬래시 커맨드가 어느 채널을 고르는지 테스트
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

discord_bot = pytest.importorskip(
    "app.services.discord_bot",
    reason="discord.py가 설치되지 않았습니다.",
)


def _channel(platform: str, channel_id: str, name: str | None = None) -> dict:
    return {
        "composite_key": f"{platform}:{channel_id}",
        "platform": platform,
        "channel_id": channel_id,
        "channel_name": name,
        "is_live": False,
        "recording": None,
    }


@pytest.fixture
def recorder() -> MagicMock:
    service = MagicMock()
    service.start_channel = AsyncMock(return_value={})
    service.stop_channel = AsyncMock(return_value={})
    service.get_channels.return_value = [
        _channel("chzzk", "abc", "치지직 채널"),
        _channel("twitcasting", "same_id", "트윗캐스팅"),
        _channel("x_spaces", "same_id"),
        _channel("twitcasting", "g:123"),
    ]
    return service


async def _run(recorder: MagicMock, command: str, *args) -> AsyncMock:
    """명령을 실행하고 followup.send의 호출 기록을 돌려준다."""
    bot = discord_bot.DiscordBotService(recorder_service=recorder)._build_bot()
    interaction = MagicMock()
    interaction.response.defer = AsyncMock()
    interaction.followup.send = AsyncMock()
    await bot.tree.get_command(command).callback(interaction, *args)
    interaction.followup.send.assert_awaited_once()
    return interaction.followup.send


@pytest.mark.asyncio
@pytest.mark.parametrize("command", ["start", "stop"])
class TestChannelSelection:
    @pytest.mark.parametrize(("entered", "target"), [
        ("abc", "chzzk:abc"),
        ("chzzk:abc", "chzzk:abc"),
        ("g:123", "twitcasting:g:123"),
        ("twitcasting:g:123", "twitcasting:g:123"),
        ("twitcasting:same_id", "twitcasting:same_id"),
        ("x_spaces:same_id", "x_spaces:same_id"),
        (" x_spaces:same_id ", "x_spaces:same_id"),
    ])
    async def test_runs_on_the_channel_that_was_entered(self, recorder, command, entered, target):
        await _run(recorder, command, entered)

        getattr(recorder, f"{command}_channel").assert_awaited_once_with(target)

    async def test_same_id_on_two_platforms_asks_which_one(self, recorder, command):
        """엉뚱한 채널의 녹화를 멈추느니 실행하지 않고 되묻는다."""
        send = await _run(recorder, command, "same_id")

        getattr(recorder, f"{command}_channel").assert_not_awaited()
        message = send.call_args.args[0]
        assert "`twitcasting:same_id`" in message
        assert "`x_spaces:same_id`" in message
        assert "chzzk:abc" not in message
        assert send.call_args.kwargs["ephemeral"] is True

    @pytest.mark.parametrize("entered", ["none", "youtube:same_id", "chzzk:same_id"])
    async def test_unknown_channel_is_refused(self, recorder, command, entered):
        send = await _run(recorder, command, entered)

        getattr(recorder, f"{command}_channel").assert_not_awaited()
        assert "등록되지 않은 채널 ID입니다" in send.call_args.args[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [None, "방송 중이 아닙니다."])
async def test_start_tells_whether_recording_started(recorder, error):
    recorder.start_channel.return_value = {"error": error} if error else {}

    embed = (await _run(recorder, "start", "abc")).call_args.kwargs["embed"]

    assert ("녹화 시작" in embed.title) is (error is None)
    assert "자동 녹화 ON" in embed.description
    if error:
        assert error in embed.description


@pytest.mark.asyncio
async def test_list_shows_what_to_enter(recorder):
    """/list에 보이는 값을 그대로 넣으면 그 채널이 골라져야 한다."""
    embed = (await _run(recorder, "list")).call_args.kwargs["embed"]

    assert embed.description.splitlines() == [
        "⚫ OFF **치지직 채널** `(abc)`",
        "⚫ OFF **트윗캐스팅** `(twitcasting:same_id)`",
        "⚫ OFF **same_id** `(x_spaces:same_id)`",
        "⚫ OFF **g:123** `(g:123)`",
    ]
