/**
 * 글을 클립보드에 복사하고 성공했는지 알려 준다.
 *
 * navigator.clipboard는 https나 localhost로 접속했을 때만 있다. 다른 기기에서
 * http 주소로 접속하면 없으므로 예전 방식으로 복사한다.
 */
export async function copyText(text: string): Promise<boolean> {
    try {
        await navigator.clipboard.writeText(text);
        return true;
    } catch {
        return copyWithSelection(text);
    }
}

/** 보이지 않는 입력칸을 선택해 복사한다. 버튼을 누른 처리 안에서만 동작한다. */
function copyWithSelection(text: string): boolean {
    const previousFocus = document.activeElement;
    const field = document.createElement("textarea");
    field.value = text;
    field.readOnly = true;
    field.style.cssText = "position:fixed;top:0;opacity:0";
    document.body.append(field);
    field.select();
    try {
        return document.execCommand("copy");
    } finally {
        field.remove();
        // 선택하면서 옮겨 간 포커스를 되돌린다.
        if (previousFocus instanceof HTMLElement) previousFocus.focus({ preventScroll: true });
    }
}
