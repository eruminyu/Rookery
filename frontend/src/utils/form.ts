/**
 * 저장하기 직전에 입력칸을 확인한다. 잘못된 칸이 있으면 첫 칸으로 포커스를 옮기고 false를 돌려준다.
 *
 * 포커스가 가야 화면 밖에 있던 칸도 보이고, 스크린 리더가 그 칸의 오류를 읽는다.
 */
export function checkInputs(...inputs: (HTMLInputElement | null)[]): boolean {
    const invalid = inputs.filter((input) => input !== null && !input.checkValidity());
    invalid[0]?.focus();
    return invalid.length === 0;
}
