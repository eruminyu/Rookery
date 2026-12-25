import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { AlertCircle, CheckCircle2, ClipboardPaste, Globe, KeyRound, Save, Shield, Trash2, Upload } from "lucide-react";
import { api, type Settings as SettingsType } from "../../api/client";
import { getErrorMessage } from "../../utils/error";
import { useSettingsSave } from "../../hooks/useSettingsSave";
import { useConfirm } from "../ui/ConfirmModal";
import { useToast } from "../ui/Toast";
import { Badge, Button, Card, CardHeader, Field, Input, StatusDot } from "../ui/primitives";

interface Props {
    settings: SettingsType | null;
    /** 저장 후 상위의 설정 상태를 갱신한다. */
    onSaved: () => void;
    /** 변경사항 유무를 상위 탭 전환 경고에 알린다. */
    onDirtyChange?: (dirty: boolean) => void;
}

type CookieStatus = "valid" | "invalid" | "checking" | "unknown";

export function AuthTab({ settings, onSaved, onDirtyChange }: Props) {
    const toast = useToast();
    const confirm = useConfirm();
    const cookieFileInputRef = useRef<HTMLInputElement>(null);
    const ytCookieFileInputRef = useRef<HTMLInputElement>(null);
    const [nidAut, setNidAut] = useState("");
    const [nidSes, setNidSes] = useState("");
    const [cookieStatus, setCookieStatus] = useState<CookieStatus>("unknown");
    const [nickname, setNickname] = useState<string | null>(null);
    const [twitcastingClientId, setTwitcastingClientId] = useState("");
    const [twitcastingClientSecret, setTwitcastingClientSecret] = useState("");
    const { saving: chzzkSaving, save: saveChzzk } = useSettingsSave(onSaved);
    const { saving: twitcastingSaving, save: saveTwitcasting } = useSettingsSave(onSaved);
    const [xCookieFileSet, setXCookieFileSet] = useState(false);
    const [xCookieUploading, setXCookieUploading] = useState(false);
    const [ytCookieFileSet, setYtCookieFileSet] = useState(false);
    const [ytCookieUploading, setYtCookieUploading] = useState(false);
    const [ytBrowserLoggingIn, setYtBrowserLoggingIn] = useState(false);
    const [ytCookieText, setYtCookieText] = useState("");
    const [ytCookieTextSaving, setYtCookieTextSaving] = useState(false);

    useEffect(() => {
        if (settings) {
            setXCookieFileSet(!!settings.x_cookie_file);
            setYtCookieFileSet(!!settings.youtube_cookie_file);
        }
    }, [settings]);

    const dirty = nidAut !== "" || nidSes !== "" || twitcastingClientId !== "" || twitcastingClientSecret !== "" || ytCookieText !== "";
    useEffect(() => onDirtyChange?.(dirty), [dirty, onDirtyChange]);

    const checkCookieStatus = async (showToast = false) => {
        setCookieStatus("checking");
        try {
            const response = await api.testCookies();
            if (response.valid) {
                setCookieStatus("valid");
                setNickname(response.user_status?.nickname || null);
                if (showToast) toast.success(`인증 성공! 닉네임: ${response.user_status?.nickname || "User"}`);
            } else {
                setCookieStatus("invalid");
                if (showToast) toast.error("쿠키가 유효하지 않습니다.");
            }
        } catch (error) {
            setCookieStatus("invalid");
            if (showToast) toast.error(getErrorMessage(error, "검증에 실패했습니다."));
        }
    };

    useEffect(() => {
        checkCookieStatus();
    }, []);

    const handleUpdateCookies = async () => {
        const aut = nidAut.trim();
        const ses = nidSes.trim();
        const deleting = !aut && !ses;
        // 서버는 빈 값을 '그대로 유지'로, 둘 다 비면 '삭제'로 받는다. 실수로 누른 저장이 삭제가 되지 않게 묻는다.
        if (deleting) {
            const ok = await confirm({
                title: "치지직 쿠키 삭제",
                message: "두 칸이 모두 비어 있습니다. 저장된 치지직 쿠키를 삭제할까요?\n삭제하면 비로그인 상태로 동작합니다.",
                confirmText: "삭제",
                variant: "danger",
            });
            if (!ok) return;
        }
        await saveChzzk({
            request: () => api.updateCookies(aut, ses),
            success: deleting ? "치지직 쿠키가 삭제되었습니다." : "쿠키가 저장되었습니다!",
            failure: deleting ? "쿠키 삭제에 실패했습니다." : "쿠키 저장에 실패했습니다.",
            afterSuccess: () => {
                setNidAut("");
                setNidSes("");
                checkCookieStatus();
            },
        });
    };

    const handleSaveTwitcasting = () => {
        if (!twitcastingClientId || !twitcastingClientSecret) {
            toast.error("Client ID와 Client Secret을 모두 입력하세요.");
            return;
        }
        saveTwitcasting({
            request: () => api.updateTwitcastingSettings({
                client_id: twitcastingClientId,
                client_secret: twitcastingClientSecret,
            }),
            success: "TwitCasting 인증 설정이 저장되었습니다.",
            failure: "TwitCasting 설정 저장에 실패했습니다.",
            // 성공했을 때만 비운다. 실패하면 다시 입력하지 않아도 되도록.
            afterSuccess: () => {
                setTwitcastingClientId("");
                setTwitcastingClientSecret("");
            },
        });
    };

    const handleUploadXCookie = async (event: ChangeEvent<HTMLInputElement>) => {
        const file = event.target.files?.[0];
        if (!file) return;
        setXCookieUploading(true);
        try {
            await api.uploadXCookie(file);
            setXCookieFileSet(true);
            toast.success("쿠키 파일이 업로드되었습니다.");
            onSaved();
        } catch (error) {
            toast.error(getErrorMessage(error, "쿠키 파일 업로드에 실패했습니다."));
        } finally {
            setXCookieUploading(false);
            if (cookieFileInputRef.current) cookieFileInputRef.current.value = "";
        }
    };

    const handleDeleteXCookie = async () => {
        const ok = await confirm({
            title: "쿠키 파일 삭제",
            message: "저장된 X 쿠키 파일을 삭제하시겠습니까?",
            confirmText: "삭제",
            variant: "danger",
        });
        if (!ok) return;
        try {
            await api.deleteXCookie();
            setXCookieFileSet(false);
            toast.success("쿠키 파일이 삭제되었습니다.");
            onSaved();
        } catch (error) {
            toast.error(getErrorMessage(error, "쿠키 파일 삭제에 실패했습니다."));
        }
    };

    const handleYoutubeBrowserLogin = async () => {
        setYtBrowserLoggingIn(true);
        try {
            await api.loginYoutubeBrowser();
            setYtCookieFileSet(true);
            toast.success("브라우저 로그인을 통해 YouTube 쿠키가 자동 저장되었습니다!");
            onSaved();
        } catch (error) {
            toast.error(getErrorMessage(error, "YouTube 브라우저 로그인에 실패했습니다."));
        } finally {
            setYtBrowserLoggingIn(false);
        }
    };

    const handleUploadYoutubeCookie = async (event: ChangeEvent<HTMLInputElement>) => {
        const file = event.target.files?.[0];
        if (!file) return;
        setYtCookieUploading(true);
        try {
            await api.uploadYoutubeCookie(file);
            setYtCookieFileSet(true);
            toast.success("YouTube 쿠키 파일이 업로드되었습니다.");
            onSaved();
        } catch (error) {
            toast.error(getErrorMessage(error, "YouTube 쿠키 파일 업로드에 실패했습니다."));
        } finally {
            setYtCookieUploading(false);
            if (ytCookieFileInputRef.current) ytCookieFileInputRef.current.value = "";
        }
    };

    const handleSaveYoutubeCookieText = async () => {
        if (!ytCookieText.trim()) {
            toast.error("cURL 명령어 또는 쿠키 문자열을 붙여넣어 주세요.");
            return;
        }
        setYtCookieTextSaving(true);
        try {
            await api.saveYoutubeCookieText(ytCookieText);
            setYtCookieFileSet(true);
            setYtCookieText("");
            toast.success("YouTube 쿠키가 변환되어 저장되었습니다.");
            onSaved();
        } catch (error) {
            toast.error(getErrorMessage(error, "YouTube 쿠키 변환 및 저장에 실패했습니다."));
        } finally {
            setYtCookieTextSaving(false);
        }
    };

    const handleDeleteYoutubeCookie = async () => {
        const ok = await confirm({
            title: "YouTube 쿠키 삭제",
            message: "저장된 YouTube 인증 쿠키를 삭제하시겠습니까?",
            confirmText: "삭제",
            variant: "danger",
        });
        if (!ok) return;
        try {
            await api.deleteYoutubeCookie();
            setYtCookieFileSet(false);
            toast.success("YouTube 쿠키가 삭제되었습니다.");
            onSaved();
        } catch (error) {
            toast.error(getErrorMessage(error, "YouTube 쿠키 삭제에 실패했습니다."));
        }
    };

    const cookieBadge = cookieStatus === "checking" ? (
        <Badge>확인 중...</Badge>
    ) : cookieStatus === "valid" ? (
        <Badge tone="ok"><Shield className="w-3 h-3" /> 유효함 {nickname && `(${nickname})`}</Badge>
    ) : cookieStatus === "invalid" ? (
        <Badge tone="danger"><AlertCircle className="w-3 h-3" /> 만료/미설정</Badge>
    ) : (
        <Button variant="ghost" onClick={() => checkCookieStatus()}>상태 확인</Button>
    );

    return (
        <div className="space-y-6">
            <Card className="space-y-5">
                <CardHeader
                    icon={KeyRound}
                    title="치지직 (Chzzk)"
                    description="바꿀 쿠키만 입력하면 비워 둔 쪽은 저장된 값을 유지합니다. 둘 다 비우고 저장하면 삭제됩니다."
                    action={cookieBadge}
                />
                <Field label="NID_AUT">
                    <Input type="password" value={nidAut} onChange={(event) => setNidAut(event.target.value)} placeholder="NID_AUT 쿠키 값 입력..." />
                </Field>
                <Field label="NID_SES">
                    <Input type="password" value={nidSes} onChange={(event) => setNidSes(event.target.value)} placeholder="NID_SES 쿠키 값 입력..." />
                </Field>
                <div className="flex gap-3">
                    <Button icon={Save} loading={chzzkSaving} onClick={handleUpdateCookies} className="flex-1">저장</Button>
                    <Button variant="primary" icon={Shield} onClick={() => checkCookieStatus(true)} className="flex-1">검증</Button>
                </div>
            </Card>

            <Card className="space-y-5">
                <CardHeader
                    icon={KeyRound}
                    title="TwitCasting"
                    description={<><a href="https://twitcasting.tv/developer.php" target="_blank" rel="noopener noreferrer" className="text-twitcasting hover:underline">개발자 페이지</a>에서 앱 등록 후 발급받은 API v2 인증 정보를 입력하세요.</>}
                />
                <Field label="Client ID">
                    <Input value={twitcastingClientId} onChange={(event) => setTwitcastingClientId(event.target.value)} placeholder="TwitCasting Client ID..." />
                </Field>
                <Field label="Client Secret">
                    <Input type="password" value={twitcastingClientSecret} onChange={(event) => setTwitcastingClientSecret(event.target.value)} placeholder="TwitCasting Client Secret..." />
                </Field>
                <Button variant="primary" icon={Save} loading={twitcastingSaving} onClick={handleSaveTwitcasting} className="w-full">
                    {twitcastingSaving ? "저장 중..." : "TwitCasting 설정 저장"}
                </Button>
            </Card>

            <Card className="space-y-5">
                <CardHeader icon={KeyRound} title="X Spaces" description="X Spaces 녹화 시 사용할 Netscape 형식 쿠키 파일을 업로드하세요." />
                <div className="flex flex-wrap items-center gap-3">
                    <StatusDot active={xCookieFileSet} label={xCookieFileSet ? "업로드됨" : "없음"} />
                    <input ref={cookieFileInputRef} type="file" accept=".txt" className="hidden" onChange={handleUploadXCookie} />
                    <Button icon={Upload} loading={xCookieUploading} onClick={() => cookieFileInputRef.current?.click()}>
                        {xCookieUploading ? "업로드 중..." : "파일 선택"}
                    </Button>
                    {xCookieFileSet && <Button variant="danger" icon={Trash2} onClick={handleDeleteXCookie}>삭제</Button>}
                </div>
                {xCookieFileSet && <p className="flex items-center gap-2 text-xs text-ok"><CheckCircle2 className="w-4 h-4" /> X Spaces 인증 파일이 준비되었습니다.</p>}
            </Card>

            <Card className="space-y-5">
                <CardHeader
                    icon={KeyRound}
                    title="YouTube"
                    description="연령 제한(성인 인증) 또는 멤버십 전용 영상을 받을 때 사용할 유튜브 로그인 세션을 저장합니다."
                />
                <div className="flex flex-wrap items-center gap-3">
                    <StatusDot active={ytCookieFileSet} label={ytCookieFileSet ? "인증됨" : "미설정"} />
                    <Button
                        variant="primary"
                        icon={Globe}
                        loading={ytBrowserLoggingIn}
                        onClick={handleYoutubeBrowserLogin}
                    >
                        {ytBrowserLoggingIn ? "브라우저 로그인 대기 중..." : "브라우저 로그인 창 열기"}
                    </Button>
                    <input
                        ref={ytCookieFileInputRef}
                        type="file"
                        accept=".txt"
                        className="hidden"
                        onChange={handleUploadYoutubeCookie}
                    />
                    <Button
                        icon={Upload}
                        loading={ytCookieUploading}
                        onClick={() => ytCookieFileInputRef.current?.click()}
                    >
                        {ytCookieUploading ? "업로드 중..." : "cookies.txt 파일 선택"}
                    </Button>
                    {ytCookieFileSet && (
                        <Button variant="danger" icon={Trash2} onClick={handleDeleteYoutubeCookie}>
                            삭제
                        </Button>
                    )}
                </div>

                <Field
                    label="cURL / 쿠키 문자열 직접 붙여넣기 (원격 서버·Linux 공용)"
                    hint="유튜브 탭에서 F12 → Network 탭의 요청 우클릭 → Copy → Copy as cURL (또는 Cookie 헤더/Netscape 텍스트)을 붙여넣으면 자동 변환됩니다."
                >
                    <div className="space-y-2.5">
                        <textarea
                            rows={3}
                            value={ytCookieText}
                            onChange={(event) => setYtCookieText(event.target.value)}
                            placeholder="curl 'https://www.youtube.com/...' -b 'LOGIN_INFO=...; SAPISID=...' 또는 Cookie: LOGIN_INFO=...; SAPISID=..."
                            className="w-full rounded-[var(--radius-control)] border border-line bg-surface-1 px-3.5 py-2.5 text-[13px] text-ink placeholder:text-ink-faint focus:border-[var(--primary)] focus:outline-none font-mono"
                        />
                        <Button
                            icon={ClipboardPaste}
                            loading={ytCookieTextSaving}
                            onClick={handleSaveYoutubeCookieText}
                            className="w-full sm:w-auto"
                        >
                            {ytCookieTextSaving ? "변환 및 저장 중..." : "쿠키 변환 및 저장"}
                        </Button>
                    </div>
                </Field>

                {ytCookieFileSet && (
                    <p className="flex items-center gap-2 text-xs text-ok">
                        <CheckCircle2 className="w-4 h-4" /> YouTube 인증 쿠키가 준비되었습니다.
                    </p>
                )}
            </Card>
        </div>
    );
}
