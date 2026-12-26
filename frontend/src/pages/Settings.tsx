import { useCallback, useEffect, useState } from "react";
import { useBlocker } from "react-router-dom";
import {
    AlertTriangle,
    Bell,
    CloudUpload,
    Download,
    Info,
    KeyRound,
    MonitorCog,
    Palette,
    RotateCcw,
    Settings as SettingsIcon,
    type LucideIcon,
} from "lucide-react";
import { api, type Settings as SettingsType } from "../api/client";
import { AppearanceTab } from "../components/settings/AppearanceTab";
import { AuthTab } from "../components/settings/AuthTab";
import { DownloadTab } from "../components/settings/DownloadTab";
import { GeneralTab } from "../components/settings/GeneralTab";
import { InfoTab } from "../components/settings/InfoTab";
import { NotificationsTab } from "../components/settings/NotificationsTab";
import { SystemTab } from "../components/settings/SystemTab";
import { UploadTab } from "../components/settings/UploadTab";
import { useConfirm } from "../components/ui/ConfirmModal";
import { AlertBanner, Badge, Button, Card, PageHeader } from "../components/ui/primitives";
import { useToast } from "../components/ui/Toast";

type TabId = "general" | "download" | "upload" | "auth" | "notifications" | "appearance" | "system" | "info";

const TABS: { id: TabId; label: string; icon: LucideIcon }[] = [
    { id: "general", label: "일반", icon: SettingsIcon },
    { id: "download", label: "다운로드", icon: Download },
    { id: "upload", label: "업로드", icon: CloudUpload },
    { id: "auth", label: "인증", icon: KeyRound },
    { id: "notifications", label: "알림", icon: Bell },
    { id: "appearance", label: "외관", icon: Palette },
    { id: "system", label: "시스템", icon: MonitorCog },
    { id: "info", label: "정보", icon: Info },
];

/** 서버 설정을 고쳐 저장하는 탭. 나머지 탭은 설정을 불러오지 못해도 쓸 수 있다. */
const SERVER_TABS: TabId[] = ["general", "download", "upload", "auth", "notifications"];

const EMPTY_DIRTY: Record<TabId, boolean> = {
    general: false,
    download: false,
    upload: false,
    auth: false,
    notifications: false,
    appearance: false,
    system: false,
    info: false,
};

export default function Settings() {
    const [settings, setSettings] = useState<SettingsType | null>(null);
    const [loading, setLoading] = useState(true);
    const [loadFailed, setLoadFailed] = useState(false);
    const [activeTab, setActiveTab] = useState<TabId>("general");
    const [dirtyTabs, setDirtyTabs] = useState<Record<TabId, boolean>>(EMPTY_DIRTY);
    const [updateAvailable, setUpdateAvailable] = useState(false);
    const toast = useToast();
    const confirm = useConfirm();

    const loadSettings = useCallback(async () => {
        setLoading(true);
        try {
            setSettings(await api.getSettings());
            setLoadFailed(false);
        } catch {
            setLoadFailed(true);
            toast.error("설정을 불러오는 데 실패했습니다.");
        } finally {
            setLoading(false);
        }
    }, [toast]);

    useEffect(() => {
        loadSettings();
        // 시스템 탭을 열기 전에도 새 버전 표시를 놓치지 않도록 상태를 미리 읽는다.
        api.getUpdateStatus()
            .then((info) => setUpdateAvailable(info.has_update))
            .catch(() => {});
    }, [loadSettings]);

    const setTabDirty = useCallback((tab: TabId, dirty: boolean) => {
        setDirtyTabs((current) => current[tab] === dirty ? current : { ...current, [tab]: dirty });
    }, []);

    const hasDirtyTab = TABS.some((tab) => dirtyTabs[tab.id]);

    const handleTabChange = async (newTab: TabId) => {
        if (activeTab === newTab) return;
        if (dirtyTabs[activeTab]) {
            const ok = await confirm({
                title: "저장되지 않은 변경사항",
                message: "현재 탭에 저장하지 않은 설정이 있습니다. 이동하시겠습니까?\n이동하면 변경사항은 초기화됩니다.",
                confirmText: "이동",
                variant: "danger",
            });
            if (!ok) return;

            setTabDirty(activeTab, false);
            loadSettings();
        }
        setActiveTab(newTab);
    };

    const blocker = useBlocker(
        ({ currentLocation, nextLocation }) =>
            currentLocation.pathname !== nextLocation.pathname && hasDirtyTab,
    );

    useEffect(() => {
        if (blocker.state !== "blocked") return;
        confirm({
            title: "저장되지 않은 변경사항",
            message: "저장하지 않은 설정이 있습니다. 페이지를 이동하시겠습니까?\n이동하면 변경사항은 초기화됩니다.",
            confirmText: "이동",
            variant: "danger",
        }).then((ok) => ok ? blocker.proceed() : blocker.reset());
    }, [blocker.state]);

    useEffect(() => {
        const warnBeforeUnload = (event: BeforeUnloadEvent) => {
            if (!hasDirtyTab) return;
            event.preventDefault();
            event.returnValue = "";
        };
        window.addEventListener("beforeunload", warnBeforeUnload);
        return () => window.removeEventListener("beforeunload", warnBeforeUnload);
    }, [hasDirtyTab]);

    return (
        <div className="space-y-6">
            <PageHeader
                icon={SettingsIcon}
                eyebrow="Application control"
                title="Settings"
                description="녹화 방식과 인증, 알림, 화면 테마 및 시스템 동작을 구성합니다."
                meta={(
                    <>
                        <Badge tone="neutral">{TABS.length} sections</Badge>
                        {hasDirtyTab && <Badge tone="warn">저장하지 않은 변경사항</Badge>}
                        {updateAvailable && <Badge tone="ok">업데이트 가능</Badge>}
                    </>
                )}
            />

            <nav className="flex gap-1.5 p-1.5 bg-surface-2 border border-line rounded-[var(--radius-card)] overflow-x-auto surface-raise" aria-label="설정 탭">
                {TABS.map((tab) => {
                    const Icon = tab.icon;
                    return (
                        <button
                            key={tab.id}
                            onClick={() => handleTabChange(tab.id)}
                            className={`flex shrink-0 items-center gap-2 px-3.5 py-2.5 rounded-[var(--radius-control)] text-[13px] font-medium whitespace-nowrap transition-all relative ${activeTab === tab.id ? "btn-ghost-primary text-ink shadow-sm" : "text-ink-faint hover:bg-surface-3 hover:text-ink-muted"}`}
                        >
                            <Icon className="w-4 h-4" />
                            {tab.label}
                            {dirtyTabs[tab.id] && <span className="w-2 h-2 rounded-full bg-warn absolute top-2 right-2 animate-pulse" />}
                            {tab.id === "system" && updateAvailable && <span className="w-2 h-2 rounded-full bg-ok absolute top-2 right-2 animate-pulse" />}
                        </button>
                    );
                })}
            </nav>

            {loadFailed && (
                <AlertBanner
                    icon={AlertTriangle}
                    action={<Button icon={RotateCcw} loading={loading} onClick={loadSettings}>다시 불러오기</Button>}
                >
                    {settings
                        ? "설정을 다시 불러오지 못했습니다. 화면의 값이 서버에 저장된 값과 다를 수 있습니다."
                        : "설정을 불러오지 못했습니다. 지금 저장하면 기본값으로 덮어쓰게 되므로 일반·다운로드·업로드·인증·알림 탭을 잠가 두었습니다."}
                </AlertBanner>
            )}

            {!settings && !loadFailed && SERVER_TABS.includes(activeTab) && (
                <Card className="space-y-5" aria-busy="true" aria-label="설정을 불러오는 중">
                    <div className="skeleton h-5 rounded w-40" />
                    {[1, 2, 3].map((item) => <div key={item} className="skeleton h-11 rounded" />)}
                </Card>
            )}

            {/* 서버 값을 모르는 채로 폼을 그리면 기본값이 저장될 수 있어, 불러온 뒤에만 그린다. */}
            {settings && activeTab === "general" && <GeneralTab settings={settings} onSaved={loadSettings} onDirtyChange={(dirty) => setTabDirty("general", dirty)} />}
            {settings && activeTab === "download" && <DownloadTab settings={settings} onSaved={loadSettings} onDirtyChange={(dirty) => setTabDirty("download", dirty)} />}
            {settings && activeTab === "upload" && <UploadTab settings={settings} onSaved={loadSettings} onDirtyChange={(dirty) => setTabDirty("upload", dirty)} />}
            {settings && activeTab === "auth" && <AuthTab settings={settings} onSaved={loadSettings} onDirtyChange={(dirty) => setTabDirty("auth", dirty)} />}
            {settings && activeTab === "notifications" && <NotificationsTab settings={settings} onSaved={loadSettings} onDirtyChange={(dirty) => setTabDirty("notifications", dirty)} />}
            {activeTab === "appearance" && <AppearanceTab settings={settings} onSaved={loadSettings} onDirtyChange={(dirty) => setTabDirty("appearance", dirty)} />}
            {activeTab === "system" && <SystemTab settings={settings} onSaved={loadSettings} onDirtyChange={(dirty) => setTabDirty("system", dirty)} onUpdateAvailabilityChange={setUpdateAvailable} />}
            {activeTab === "info" && <InfoTab settings={settings} onSaved={loadSettings} onDirtyChange={(dirty) => setTabDirty("info", dirty)} />}
        </div>
    );
}
