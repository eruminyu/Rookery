import { useEffect, useState } from "react";

/**
 * 서버 값에서 시작하는 입력값.
 *
 * 설정 전체를 다시 불러와도 이 항목의 서버 값이 그대로면 입력을 건드리지 않는다.
 * 한 탭에 저장 버튼이 여러 개일 때, 하나를 저장해도 다른 카드에서 바꾸던 값이 남는다.
 */
export function useSettingDraft<T extends string | boolean>(serverValue: T) {
    const [draft, setDraft] = useState(serverValue);
    useEffect(() => setDraft(serverValue), [serverValue]);
    return [draft, setDraft] as const;
}
