import { useEffect, useId, useRef } from "react";
import { CloudUpload, Save } from "lucide-react";
import { api, type Settings as SettingsType } from "../../api/client";
import { useSettingDraft } from "../../hooks/useSettingDraft";
import { useSettingsSave } from "../../hooks/useSettingsSave";
import { checkInputs } from "../../utils/form";
import { Button, Card, CardHeader, Field, Input, NumberField, SettingRow, Switch } from "../ui/primitives";
import { UploadStatusCard } from "./UploadStatusCard";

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

    return (
        <div className="space-y-6">
            <Card className="space-y-5">
                <CardHeader
                    icon={CloudUpload}
                    title="Google Drive 업로드"
                    description={<>끝난 녹화와 VOD를 Google Drive에 하나씩 올립니다. 원본 파일은 지우지 않습니다. 켜기 전에 rclone 설치와 로그인이 필요합니다. <a href="https://github.com/eruminyu/Rookery/blob/main/docs/drive-upload-guide.md" target="_blank" rel="noopener noreferrer" className="text-[var(--primary)] hover:underline">준비 방법</a></>}
                />
                <SettingRow
                    label="자동 업로드"
                    hint="켜면 저장 폴더에 이미 있는 영상도 오래된 것부터 올립니다."
                    control={<Switch checked={enabled} onChange={setEnabled} label="자동 업로드" />}
                />
                <Field
                    label="Drive 이름"
                    htmlFor={remoteId}
                    hint="rclone에 등록한 이름입니다. 폴더를 붙이면 그 안에 올립니다. (예: gdrive:녹화)"
                >
                    <Input id={remoteId} value={remote} onChange={(event) => setRemote(event.target.value)} placeholder="gdrive:" autoComplete="off" spellCheck={false} />
                </Field>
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
                <Button variant="primary" icon={Save} loading={saving} onClick={handleSave} className="w-full">
                    {saving ? "Drive 확인 후 저장 중..." : "업로드 설정 저장"}
                </Button>
            </Card>

            {settings?.upload_enabled && <UploadStatusCard />}
        </div>
    );
}
