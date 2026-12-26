import { useEffect, useId, useRef, type ReactNode } from "react";
import { CloudUpload, Save } from "lucide-react";
import { api, type Settings as SettingsType } from "../../api/client";
import { useSettingDraft } from "../../hooks/useSettingDraft";
import { useSettingsSave } from "../../hooks/useSettingsSave";
import { checkInputs } from "../../utils/form";
import { Button, Card, CardHeader, Disclosure, Field, Input, NumberField, SettingRow, Switch } from "../ui/primitives";
import { GoogleAccountBox } from "./GoogleAccountBox";
import { UploadStatusCard } from "./UploadStatusCard";

function GuideLink({ children }: { children: ReactNode }) {
    return (
        <a
            href="https://github.com/eruminyu/Rookery/blob/main/docs/drive-upload-guide.md"
            target="_blank"
            rel="noopener noreferrer"
            className="text-[var(--primary)] hover:underline"
        >
            {children}
        </a>
    );
}

interface Props {
    settings: SettingsType | null;
    /** 저장 후 상위의 설정 상태를 갱신한다. */
    onSaved: () => void;
    /** 변경사항 유무를 상위 탭 전환 경고에 알린다. */
    onDirtyChange?: (dirty: boolean) => void;
}

export function UploadTab({ settings, onSaved, onDirtyChange }: Props) {
    const [enabled, setEnabled] = useSettingDraft(settings?.upload_enabled ?? false);
    const [remote, setRemote] = useSettingDraft(settings?.upload_remote ?? "");
    const [dailyLimit, setDailyLimit] = useSettingDraft(String(settings?.upload_daily_limit_gb ?? ""));
    const [maxSpeed, setMaxSpeed] = useSettingDraft(String(settings?.upload_max_speed ?? ""));
    const remoteId = useId();
    const dailyLimitRef = useRef<HTMLInputElement>(null);
    const maxSpeedRef = useRef<HTMLInputElement>(null);
    const { saving, save } = useSettingsSave(onSaved);

    const dirty = !!settings && (
        enabled !== settings.upload_enabled ||
        remote !== settings.upload_remote ||
        dailyLimit !== String(settings.upload_daily_limit_gb) ||
        maxSpeed !== String(settings.upload_max_speed)
    );

    useEffect(() => onDirtyChange?.(dirty), [dirty, onDirtyChange]);

    const canLogIn = !!settings?.upload_login_available;
    // 이름을 적는 도중에 계정 상자가 사라져 입력칸이 밀리지 않도록, 저장된 뒤에 바꾼다.
    // 이름을 지웠을 때는 저장하기 전에 로그인해야 하므로 바로 보여준다.
    const usesOwnRclone = !!settings?.upload_remote && !!remote.trim();

    const handleSave = () => {
        if (!checkInputs(dailyLimitRef.current, maxSpeedRef.current)) return;
        save({
            request: () => api.updateUploadSettings({
                upload_enabled: enabled,
                upload_remote: remote,
                upload_daily_limit_gb: Number(dailyLimit),
                upload_max_speed: Number(maxSpeed),
            }),
            success: "업로드 설정이 저장되었습니다.",
            failure: "업로드 설정 저장에 실패했습니다.",
        });
    };

    const remoteField = (
        <Field
            label="Drive 이름"
            htmlFor={remoteId}
            hint={<>
                rclone에 등록한 이름입니다. {canLogIn && "적으면 앱에서 로그인한 계정 대신 여기에 올립니다. "}
                폴더를 붙이면 그 안에 올립니다. (예: gdrive:Rookery) {canLogIn && <GuideLink>준비 방법</GuideLink>}
            </>}
        >
            <Input
                id={remoteId}
                value={remote}
                onChange={(event) => setRemote(event.target.value)}
                placeholder="gdrive:Rookery"
                autoComplete="off"
                // 휴대폰 자판이 첫 글자를 대문자로 바꾸면 등록한 이름과 달라진다.
                autoCapitalize="none"
                autoCorrect="off"
                spellCheck={false}
            />
        </Field>
    );

    return (
        <div className="space-y-6">
            <Card className="space-y-5">
                <CardHeader
                    icon={CloudUpload}
                    title="Google Drive 업로드"
                    description={<>
                        끝난 녹화와 VOD를 내 Google Drive에 하나씩 올립니다. 원본 파일은 지우지 않습니다.{" "}
                        {canLogIn
                            ? <GuideLink>사용 방법</GuideLink>
                            : <>처음 한 번은 내 Drive를 rclone에 등록해야 합니다. <GuideLink>준비 방법</GuideLink></>}
                    </>}
                />
                <SettingRow
                    label="자동 업로드"
                    hint="켜면 저장 폴더에 이미 있는 영상도 오래된 것부터 올립니다. 업로드 프로그램 rclone이 없거나 오래됐으면 새로 내려받습니다(약 30MB)."
                    control={<Switch checked={enabled} onChange={setEnabled} label="자동 업로드" />}
                />
                {!canLogIn && remoteField}
                {canLogIn && usesOwnRclone && enabled && (
                    <p className="text-[13px] text-ink-muted leading-relaxed wrap-anywhere">
                        직접 설정한 rclone의 <span className="font-mono">{settings.upload_remote}</span>에 올립니다.
                        앱에서 로그인한 계정으로 바꾸려면 아래에서 Drive 이름을 지우세요.
                    </p>
                )}
                {canLogIn && !usesOwnRclone && (
                    <GoogleAccountBox
                        enabled={enabled}
                        needsSave={enabled && !settings?.upload_enabled}
                        onDisconnected={onSaved}
                    />
                )}
                <NumberField
                    ref={dailyLimitRef}
                    label="하루 최대 용량 (GB)"
                    hint="24시간 동안 이만큼만 보냅니다. 0 = 무제한. Google의 하루 한도(750GB)보다 작게 두는 편이 좋습니다."
                    min={0}
                    max={100000}
                    value={dailyLimit}
                    onChange={setDailyLimit}
                />
                <NumberField
                    ref={maxSpeedRef}
                    label="최대 업로드 속도 (MB/s)"
                    hint="0 = 무제한. 바꾼 값은 다음 파일부터 적용됩니다."
                    min={0}
                    max={1000}
                    value={maxSpeed}
                    onChange={setMaxSpeed}
                />
                {canLogIn && (
                    <Disclosure title="직접 설정한 rclone 쓰기 (고급)" defaultOpen={!!settings.upload_remote}>
                        {remoteField}
                    </Disclosure>
                )}
                <Button variant="primary" icon={Save} loading={saving} onClick={handleSave} className="w-full">
                    {saving ? "Drive 확인 후 저장 중..." : "업로드 설정 저장"}
                </Button>
            </Card>

            {settings?.upload_enabled && <UploadStatusCard />}
        </div>
    );
}
