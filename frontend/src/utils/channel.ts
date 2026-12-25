import type { Channel } from "../api/client";

/**
 * 채널을 가리키는 단일 키.
 *
 * 플랫폼이 다르면 channel_id가 겹칠 수 있어 백엔드가 composite_key를 내려준다.
 * 치지직 단일 플랫폼 시절에 추가된 채널에는 아직 없어서 channel_id로 물러선다.
 */
export function getChannelKey(channel: Channel): string {
    return channel.composite_key || channel.channel_id;
}

/**
 * 지금 녹화 중인지.
 *
 * 실패하거나 끝난 녹화도 다음 녹화를 시작할 때까지 recording에 남아 있으므로 state로 가린다.
 */
export function isRecording(channel: Channel): boolean {
    return channel.recording?.state === "recording";
}
