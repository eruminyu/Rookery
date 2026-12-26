/**
 * 업로드 현황 카드.
 *
 * 무엇을 저장할지가 아니라 지금 무엇이 올라가고 있는지를 보여주므로, 설정 폼과 떼어
 * 조회와 주기 갱신을 스스로 들고 있다.
 */
import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, CloudUpload, FolderSync, Loader2, Pause, Play, RotateCw } from "lucide-react";
import { clsx } from "clsx";
import { api, type UploadFile, type UploadFileState, type UploadStatus } from "../../api/client";
import { getErrorMessage } from "../../utils/error";
import { formatDate, formatDecimalBytes, formatDuration } from "../../utils/format";
import { AlertBanner, Badge, Button, Card, CardHeader, Divider, ProgressBar } from "../ui/primitives";
import { useToast } from "../ui/Toast";

const REFRESH_INTERVAL_MS = 3000;

const STATE_LABELS: Record<UploadStatus["state"], { label: string; tone: "neutral" | "ok" | "warn" | "danger" | "info" }> = {
    off: { label: "꺼짐", tone: "neutral" },
    paused: { label: "일시정지", tone: "warn" },
    blocked: { label: "정지됨", tone: "danger" },
    uploading: { label: "업로드 중", tone: "info" },
    checking: { label: "파일 확인 중", tone: "info" },
    waiting: { label: "기다리는 중", tone: "warn" },
    idle: { label: "올릴 파일 없음", tone: "ok" },
};

const FILE_LISTS: { state: UploadFileState; label: string; empty: string }[] = [
    { state: "pending", label: "대기", empty: "기다리는 파일이 없습니다." },
    { state: "retry", label: "실패", empty: "실패한 파일이 없습니다." },
    { state: "done", label: "완료", empty: "아직 올린 파일이 없습니다." },
];

function describeCurrent({ size_bytes, sent_bytes, speed_bytes, eta_seconds }: NonNullable<UploadStatus["current"]>): string {
    return [
        `${formatDecimalBytes(sent_bytes)} / ${formatDecimalBytes(size_bytes)}`,
        speed_bytes > 0 && `${formatDecimalBytes(speed_bytes)}/s`,
        eta_seconds && `남은 시간 ${formatDuration(eta_seconds, "eta")}`,
    ].filter(Boolean).join(" · ");
}

export function UploadStatusCard() {
    const toast = useToast();
    const [status, setStatus] = useState<UploadStatus | null>(null);
    const [list, setList] = useState<UploadFileState>("pending");
    /** 어느 목록인지 함께 둔다. 목록을 바꾼 직후에 앞 목록의 파일을 보여주지 않기 위해서다. */
    const [loaded, setLoaded] = useState<{ list: UploadFileState; files: UploadFile[] }>();
    const [failed, setFailed] = useState(false);
    const [busy, setBusy] = useState(false);

    const refresh = useCallback(async () => {
        try {
            const [newStatus, files] = await Promise.all([api.getUploadStatus(), api.getUploadFiles(list)]);
            setStatus(newStatus);
            setLoaded({ list, files });
            setFailed(false);
        } catch {
            setFailed(true);
        }
    }, [list]);

    useEffect(() => {
        refresh();
        const timer = setInterval(refresh, REFRESH_INTERVAL_MS);
        return () => clearInterval(timer);
    }, [refresh]);

    const run = async (action: () => Promise<unknown>, failure: string) => {
        setBusy(true);
        try {
            await action();
            await refresh();
        } catch (error) {
            toast.error(getErrorMessage(error, failure));
        } finally {
            setBusy(false);
        }
    };

    const handleScan = () => run(async () => {
        const { added } = await api.scanUploads();
        toast.success(added > 0 ? `올릴 파일 ${added}개를 찾았습니다.` : "새로 올릴 파일이 없습니다.");
    }, "저장 폴더를 확인하지 못했습니다.");
    const resume = () => run(api.resumeUploads, "업로드를 다시 시작하지 못했습니다.");

    if (!status) {
        return (
            <Card className="text-[13px] text-ink-faint">
                {failed ? "업로드 현황을 불러오지 못했습니다." : "업로드 현황을 불러오는 중입니다."}
            </Card>
        );
    }

    const { state, message, resume_at: resumeAt, current, totals } = status;
    const { label, tone } = STATE_LABELS[state];
    const files = loaded?.list === list ? loaded.files : [];
    const numbers: { label: string; value: string; detail?: string; danger?: boolean }[] = [
        {
            label: "24시간 동안 보냄",
            value: formatDecimalBytes(status.sent_24h_bytes),
            detail: status.limit_24h_bytes === null ? "한도 없음" : `한도 ${formatDecimalBytes(status.limit_24h_bytes)}`,
        },
        {
            label: "Drive 남은 용량",
            value: status.drive_free_bytes === null ? "-" : formatDecimalBytes(status.drive_free_bytes),
        },
        ...FILE_LISTS.map((item) => ({
            label: item.label,
            value: `${totals[item.state].count.toLocaleString()}개`,
            detail: formatDecimalBytes(totals[item.state].bytes),
            danger: item.state === "retry" && totals.retry.count > 0,
        })),
    ];

    return (
        <Card>
            <CardHeader
                icon={CloudUpload}
                title="업로드 현황"
                action={<span role="status"><Badge tone={tone}>{label}</Badge></span>}
            />

            <div className="space-y-4">
                {failed && (
                    <p className="text-[13px] text-warn">현황을 새로 불러오지 못했습니다. 아래 내용은 마지막으로 확인한 것입니다.</p>
                )}
                {state === "blocked" && (
                    <AlertBanner icon={AlertTriangle} action={<Button icon={Play} loading={busy} onClick={resume}>다시 시작</Button>}>
                        {message}
                    </AlertBanner>
                )}
                {state === "waiting" && (
                    <p className="text-[13px] text-ink-muted leading-relaxed wrap-anywhere">
                        {message}
                        <br />
                        {formatDate(resumeAt)}에 다시 시작합니다.
                    </p>
                )}
                {state === "paused" && (
                    <p className="text-[13px] text-ink-muted">다시 시작할 때까지 올리지 않습니다. 앱을 다시 켜도 멈춰 있습니다.</p>
                )}

                {current && (
                    <div className="space-y-2 bg-surface-3 border border-line rounded-[var(--radius-control)] px-3.5 py-3">
                        <p className="text-[13px] font-medium text-ink wrap-anywhere">{current.name}</p>
                        {state === "uploading" ? (
                            <>
                                <ProgressBar value={current.sent_bytes} max={current.size_bytes} label={`${current.name} 업로드`} />
                                <p className="text-xs text-ink-faint">{describeCurrent(current)}</p>
                            </>
                        ) : (
                            <p className="flex items-center gap-2 text-xs text-ink-faint">
                                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                                {current.sent_bytes > 0 ? "올린 파일을 확인하고 있습니다." : "Drive에 같은 파일이 있는지 확인하고 있습니다."}
                            </p>
                        )}
                    </div>
                )}

                <dl className="grid grid-cols-2 sm:grid-cols-5 gap-3">
                    {numbers.map((item) => (
                        <div key={item.label}>
                            <dt className="text-[11px] text-ink-faint">{item.label}</dt>
                            <dd className={clsx("text-lg font-semibold mt-0.5", item.danger ? "text-danger" : "text-ink")}>{item.value}</dd>
                            {item.detail && <dd className="text-[11px] text-ink-faint">{item.detail}</dd>}
                        </div>
                    ))}
                </dl>

                <div className="flex flex-wrap gap-2">
                    {state === "paused" && <Button icon={Play} loading={busy} onClick={resume}>다시 시작</Button>}
                    {state !== "paused" && state !== "blocked" && (
                        <Button icon={Pause} loading={busy} onClick={() => run(api.pauseUploads, "업로드를 멈추지 못했습니다.")}>일시정지</Button>
                    )}
                    <Button icon={FolderSync} disabled={busy} onClick={handleScan}>저장 폴더 다시 확인</Button>
                </div>
            </div>

            <Divider className="my-5" />

            <div className="flex gap-1.5" role="group" aria-label="파일 목록 고르기">
                {FILE_LISTS.map((item) => (
                    <button
                        key={item.state}
                        type="button"
                        aria-pressed={list === item.state}
                        onClick={() => setList(item.state)}
                        className={clsx(
                            "px-3 py-1.5 rounded-[var(--radius-control)] text-[13px] font-medium transition-colors",
                            list === item.state ? "btn-ghost-primary" : "text-ink-faint hover:bg-surface-3 hover:text-ink-muted",
                        )}
                    >
                        {item.label}
                    </button>
                ))}
            </div>

            {totals[list].count === 0 ? (
                <p className="text-[13px] text-ink-faint py-6 text-center">{FILE_LISTS.find((item) => item.state === list)?.empty}</p>
            ) : (
                <ul className="mt-3 divide-y divide-line/70">
                    {files.map((file) => (
                        <li key={file.id} className="flex items-center gap-3 py-3">
                            <div className="flex-1 min-w-0">
                                <p className="text-[13px] text-ink-muted wrap-anywhere" title={file.path}>{file.name}</p>
                                {file.state === "retry" && (
                                    <p className="text-xs text-danger mt-1 leading-relaxed wrap-anywhere">
                                        {file.last_error}
                                        <br />
                                        <span className="text-ink-faint">{formatDate(file.next_attempt_at)}에 다시 시도합니다.</span>
                                    </p>
                                )}
                            </div>
                            <div className="text-right text-xs text-ink-faint shrink-0">
                                <p>{formatDecimalBytes(file.size_bytes)}</p>
                                {file.verified_at && <p className="mt-0.5">{formatDate(file.verified_at)}</p>}
                            </div>
                            {file.state === "retry" && (
                                <Button
                                    icon={RotateCw}
                                    disabled={busy}
                                    onClick={() => run(() => api.retryUpload(file.id), "다시 시도하지 못했습니다.")}
                                    className="px-3! py-1.5! text-xs! shrink-0"
                                >
                                    지금 다시 시도
                                </Button>
                            )}
                        </li>
                    ))}
                </ul>
            )}
            {files.length > 0 && files.length < totals[list].count && (
                <p className="text-xs text-ink-faint text-center pt-3">먼저 {files.length}개만 보여줍니다.</p>
            )}
        </Card>
    );
}
