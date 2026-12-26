/**
 * 공용 에러 핸들링 유틸리티.
 */
import { AxiosError } from "axios";

/** FastAPI가 422 응답의 detail에 담아 주는 검증 오류 한 건. */
interface ValidationIssue {
    type?: string;
    loc?: (string | number)[];
    msg?: string;
    ctx?: Record<string, unknown>;
}

/** 서버 필드명을 화면에 적힌 이름과 단위로 바꾼다. */
const FIELD_NAMES: Record<string, { label: string; unit?: string }> = {
    monitor_interval: { label: "감시 주기", unit: "초" },
    max_record_retries: { label: "자동 재시도 횟수", unit: "회" },
    vod_max_concurrent: { label: "동시 다운로드 개수", unit: "개" },
    vod_max_speed: { label: "최대 다운로드 속도", unit: "MB/s" },
    upload_daily_limit_gb: { label: "하루 최대 용량", unit: "GB" },
    upload_max_speed: { label: "최대 업로드 속도", unit: "MB/s" },
    discord_notify_ttl: { label: "알림 유효 시간", unit: "초" },
    download_dir: { label: "저장 경로" },
    nid_aut: { label: "NID_AUT" },
    nid_ses: { label: "NID_SES" },
    client_id: { label: "Client ID" },
    client_secret: { label: "Client Secret" },
};

function describeIssue({ type, loc = [], msg = "", ctx = {} }: ValidationIssue): string {
    const field = loc.filter((part) => typeof part === "string" && part !== "body").pop() ?? "입력값";
    const { label, unit = "" } = FIELD_NAMES[field] ?? { label: field };

    switch (type) {
        case "greater_than_equal": return `${label}: ${ctx.ge}${unit} 이상이어야 합니다.`;
        case "less_than_equal": return `${label}: ${ctx.le}${unit} 이하여야 합니다.`;
        case "int_type":
        case "int_parsing":
        case "int_from_float": return `${label}: 정수로 입력해야 합니다.`;
        case "missing": return `${label}: 값이 필요합니다.`;
        // 서버가 직접 적은 문구라 그대로 보여 주는 편이 더 구체적이다.
        case "value_error": return `${label}: ${msg.replace(/^Value error, /, "")}`;
        default: return `${label}: 올바르지 않은 값입니다.`;
    }
}

/**
 * 서버 응답의 detail을 화면에 보여 줄 문자열로 바꾼다. 보여 줄 내용이 없으면 null.
 *
 * detail은 보통 문자열이지만 422 검증 오류에서는 객체 배열이다. 그대로 화면에 넘기면
 * React가 객체를 그리지 못해 렌더링이 중단된다.
 */
export function describeDetail(detail: unknown): string | null {
    if (typeof detail === "string") return detail || null;
    if (Array.isArray(detail) && detail.length > 0) return detail.map(describeIssue).join(" ");
    return null;
}

/**
 * catch 블록에서 사용자에게 보여줄 에러 메시지를 추출한다.
 */
export function getErrorMessage(e: unknown, fallback: string): string {
    if (e instanceof AxiosError) {
        return describeDetail(e.response?.data?.detail) ?? fallback;
    }
    if (e instanceof Error) return e.message;
    return fallback;
}
