/**
 * 업로드에 쓸 Google 계정을 연결하는 상자.
 *
 * 로그인은 설정 저장과 별개로 바로 적용되므로, 폼과 떼어 조회와 주기 갱신을 스스로 들고 있다.
 */
import { useCallback, useEffect, useId, useState } from "react";
import { Copy, LogIn, Unlink } from "lucide-react";
import { api, type DriveAccount } from "../../api/client";
import { copyText } from "../../utils/clipboard";
import { getErrorMessage } from "../../utils/error";
import { useConfirm } from "../ui/ConfirmModal";
import { Button, StatusDot } from "../ui/primitives";
import { useToast } from "../ui/Toast";

const REFRESH_INTERVAL_MS = 2000;

/** 로그인 버튼이 사라지면 키보드 초점도 사라지므로, 이어서 누를 곳으로 옮긴다. */
const focusOnMount = (element: HTMLElement | null) => element?.focus();

interface Props {
    /** 업로드 스위치. 꺼져 있고 연결한 계정도 없으면 이 상자가 필요 없다. */
    enabled: boolean;
    /** 스위치를 켜 놓고 아직 저장하지 않았다. */
    needsSave: boolean;
    /** 연결을 해제하면 서버가 업로드를 끄므로 상위의 설정 상태를 갱신해야 한다. */
    onDisconnected: () => void;
}

export function GoogleAccountBox({ enabled, needsSave, onDisconnected }: Props) {
    const toast = useToast();
    const confirm = useConfirm();
    const codeId = useId();
    const [account, setAccount] = useState<DriveAccount | null>(null);
    const [failed, setFailed] = useState(false);
    const [busy, setBusy] = useState(false);
    /** 코드를 복사했는지. 아직 누르지 않았으면 null. */
    const [copied, setCopied] = useState<boolean | null>(null);

    const refresh = useCallback(async () => {
        try {
            setAccount(await api.getDriveAccount());
            setFailed(false);
        } catch {
            setFailed(true);
        }
    }, []);

    useEffect(() => {
        refresh();
    }, [refresh]);

    // 다른 창에서 허용하는 순간을 알려 주는 신호가 없어, 기다리는 동안만 되묻는다.
    const polling = failed || !!account?.login;
    useEffect(() => {
        if (!polling) return;
        const timer = setInterval(refresh, REFRESH_INTERVAL_MS);
        return () => clearInterval(timer);
    }, [polling, refresh]);

    if (!enabled && !account?.connected && !account?.login) return null;

    const run = async (action: () => Promise<DriveAccount>, failure: string) => {
        setBusy(true);
        try {
            setAccount(await action());
            return true;
        } catch (error) {
            toast.error(getErrorMessage(error, failure));
            return false;
        } finally {
            setBusy(false);
        }
    };

    const logIn = () => {
        setCopied(null);
        return run(api.startDriveLogin, "Google 로그인을 시작하지 못했습니다.");
    };
    const cancel = () => run(api.cancelDriveLogin, "로그인을 취소하지 못했습니다.");
    const disconnect = async () => {
        const ok = await confirm({
            title: "Google 계정 연결 해제",
            message: "이 기기에 저장된 로그인 정보를 지우고 자동 업로드를 끕니다. 이미 올린 파일은 Drive에 그대로 남습니다.\n\nGoogle에 남는 권한까지 없애려면 myaccount.google.com/linkedapps에서 Rookery를 찾아 삭제하세요.",
            confirmText: "연결 해제",
            variant: "danger",
        });
        if (ok && await run(api.disconnectDrive, "연결을 해제하지 못했습니다.")) onDisconnected();
    };

    let notice = "";
    if (account?.login) {
        if (copied === true) notice = "코드를 복사했습니다. 열린 Google 페이지에 붙여 넣으세요.";
        if (copied === false) notice = "코드를 복사하지 못했습니다. 위 코드를 직접 입력하세요.";
    } else if (account?.connected && needsSave) {
        notice = "아래의 ‘업로드 설정 저장’을 누르면 올리기 시작합니다.";
    }

    return (
        <div className="space-y-3 bg-surface-1 border border-line rounded-[var(--radius-control)] p-4 text-[13px] text-ink-muted leading-relaxed">
            <p className="font-medium">Google 계정</p>
            {renderContent()}
            {/* 화면을 읽어 주는 프로그램이 바뀐 내용을 알아채도록 비어 있을 때도 자리를 둔다. */}
            <p role="status" className="empty:-mt-3">{notice}</p>
        </div>
    );

    function renderContent() {
        if (!account) return <p>{failed ? "Google 계정을 확인하지 못했습니다." : "Google 계정을 확인하는 중입니다."}</p>;

        if (account.login) {
            const { code, url, expires_in_seconds: secondsLeft } = account.login;
            return (
                <>
                    <p>Google 페이지에서 이 코드를 입력하고 로그인하세요.</p>
                    <p id={codeId} className="font-mono text-2xl font-bold tracking-wide text-ink select-all wrap-anywhere">{code}</p>
                    <div className="flex flex-wrap gap-2">
                        {/* 복사를 기다렸다가 창을 열면 팝업으로 막는 브라우저가 있어 링크로 연다. */}
                        <a
                            href={url}
                            target="_blank"
                            rel="noopener noreferrer"
                            ref={focusOnMount}
                            aria-describedby={codeId}
                            onClick={() => copyText(code).then(setCopied)}
                            className="btn-primary inline-flex items-center justify-center gap-2 rounded-[var(--radius-control)] px-4 py-2.5 text-[14px] font-medium transition-colors"
                        >
                            <Copy className="w-4 h-4" />
                            코드 복사하고 Google 열기
                        </a>
                        <Button variant="ghost" disabled={busy} onClick={cancel}>취소</Button>
                    </div>
                    <p className="text-xs text-ink-faint">
                        휴대폰 같은 다른 기기에서 해도 됩니다. 그 기기에서{" "}
                        <span className="text-ink-muted select-all wrap-anywhere">{url}</span> 주소를 열고{" "}
                        {Math.max(1, Math.ceil(secondsLeft / 60))}분 안에 입력하세요.
                    </p>
                </>
            );
        }

        return (
            <>
                {account.connected && (
                    <>
                        <StatusDot active label={account.email || "연결됨"} />
                        <p>내 드라이브의 Rookery 폴더에 올립니다.</p>
                    </>
                )}
                {account.error && (
                    <p role="alert" className="text-danger">
                        {account.error}{account.connected && " 쓰던 계정은 그대로 둡니다."}
                    </p>
                )}
                {!account.available ? (
                    <p>이 버전에는 Google 로그인이 들어 있지 않습니다. 아래의 ‘직접 설정한 rclone 쓰기’로 연결할 수 있습니다.</p>
                ) : !account.connected && (
                    <p>Rookery가 올린 파일만 볼 수 있는 권한을 요청합니다. Drive의 다른 파일은 볼 수 없습니다.</p>
                )}
                <div className="flex flex-wrap gap-2">
                    {account.available && (
                        <Button variant={account.connected ? "secondary" : "primary"} icon={LogIn} loading={busy} onClick={logIn}>
                            {account.connected ? "다시 로그인" : "Google로 로그인"}
                        </Button>
                    )}
                    {account.connected && <Button variant="ghost" icon={Unlink} disabled={busy} onClick={disconnect}>연결 해제</Button>}
                </div>
            </>
        );
    }
}
