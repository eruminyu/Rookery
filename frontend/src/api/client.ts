import axios from "axios";

const API_BASE_URL = "/api";

export const client = axios.create({
    baseURL: API_BASE_URL,
    headers: {
        "Content-Type": "application/json",
    },
});

// ── Types ───────────────────────────────────────────────

export type Platform = "chzzk" | "twitcasting" | "x_spaces" | "youtube";

export const PLATFORM_LABELS: Record<Platform, string> = {
    chzzk: "치지직",
    twitcasting: "TwitCasting",
    x_spaces: "X Spaces",
    youtube: "YouTube",
};

export interface Channel {
    composite_key?: string;
    platform?: Platform;
    channel_id: string;
    auto_record: boolean;
    is_live: boolean;
    channel_name?: string;
    title?: string;
    category?: string;
    viewer_count?: number;
    thumbnail_url?: string;
    profile_image_url?: string;
    recording?: {
        is_recording: boolean;
        state: string;
        duration_seconds: number;
        output_path: string | null;
        start_time: string | null;
        // 녹화 통계
        file_size_bytes: number;
        download_speed: number;  // MB/s
        bitrate: number;  // kbps
    };
    chat_archiving?: {
        is_running: boolean;
        message_count: number;
        output_path: string;
    };
    tags?: string[];
    last_error?: string;
}

/** 녹화 시작·중지 결과. 서버는 요청을 들어주지 못했을 때도 HTTP 200으로 답하고 error에 이유를 적는다. */
export interface RecordingActionResult {
    error?: string;
}

export interface VodTask {
    task_id: string;
    url: string;
    title: string;
    state: "idle" | "downloading" | "paused" | "completed" | "error" | "cancelling" | "cancelled";
    progress: number;
    quality: string;
    output_path: string | null;
    error_message?: string;
    created_at: string;
    started_at: string | null;
    completed_at: string | null;
    // 다운로드 통계
    download_speed: number;  // MB/s
    downloaded_bytes: number;
    total_bytes: number;
    eta_seconds: number;
}

export interface VodStatusResponse {
    tasks: VodTask[];
    active_count: number;
    queued_count: number;
    total_count: number;
}

export interface Settings {
    app_name: string;
    download_dir: string;
    ffmpeg_path: string;
    monitor_interval: number;
    host: string;
    port: number;
    authenticated: boolean;
    discord_bot_configured: boolean;

    keep_download_parts: boolean;
    max_record_retries: number;

    live_format: string;
    vod_format: string;
    recording_quality: string;

    // VOD 설정
    vod_max_concurrent: number;
    vod_default_quality: string;
    vod_max_speed: number;

    // 채팅 설정
    chat_archive_enabled: boolean;

    // Google Drive 업로드 설정
    upload_enabled: boolean;
    upload_remote: string;
    upload_daily_limit_gb: number;
    upload_max_speed: number;
    /** 앱에서 Google에 로그인할 수 있거나 이미 로그인했는지. 아니면 rclone에 등록한 Drive만 쓴다. */
    upload_login_available: boolean;

    // Discord 설정
    discord_notification_channel_id?: string;
    discord_command_user_ids?: string;
    discord_command_channel_id?: string;

    // 알림 설정
    discord_webhook_configured: boolean;
    discord_notify_events: string[];
    discord_mention_events: string[];
    discord_mention_target: string;
    discord_notify_ttl: number;
    notification_kinds: NotificationKindInfo[];

    // 분할 저장 경로
    split_download_dirs: boolean;
    vod_chzzk_dir: string;
    vod_external_dir: string;

    // TwitCasting 인증
    twitcasting_client_id?: string;
    twitcasting_client_secret?: string;

    // X Spaces 인증
    x_cookie_file?: string;

    // YouTube 인증
    youtube_cookie_file?: string;
}

export interface PlatformStatus {
    chzzk: { enabled: boolean; authenticated: boolean };
    twitcasting: { enabled: boolean; authenticated: boolean };
    x_spaces: { enabled: boolean; authenticated: boolean; cookie_file_set: boolean };
    youtube: { enabled: boolean; authenticated: boolean; cookie_file_set?: boolean };
}

export interface TwitcastingSettingsUpdate {
    client_id: string;
    client_secret: string;
}

export interface GeneralSettingsUpdate {
    download_dir?: string;
    monitor_interval?: number;
    live_format?: string;
    recording_quality?: string;
    split_download_dirs?: boolean;
    vod_chzzk_dir?: string;
    vod_external_dir?: string;
}

// ── Dir Browser Types ────────────────────────────────
export interface DirEntry {
    name: string;
    path: string;
}

export interface BrowseDirsResponse {
    current: string;
    parent: string | null;
    dirs: DirEntry[];
}

export interface VodSettingsUpdate {
    vod_max_concurrent?: number;
    vod_default_quality?: string;
    vod_max_speed?: number;
    vod_format?: string;
}

export interface ChatSettingsUpdate {
    chat_archive_enabled: boolean;
}

export interface UploadSettingsUpdate {
    upload_enabled?: boolean;
    upload_remote?: string;
    upload_daily_limit_gb?: number;
    upload_max_speed?: number;
}

export interface DiscordSettingsUpdate {
    discord_bot_token?: string;
    discord_notification_channel_id?: string;
    discord_command_user_ids?: string;
    discord_command_channel_id?: string;
    discord_webhook_url?: string;
    discord_notify_events?: string[];
    discord_mention_events?: string[];
    discord_mention_target?: string;
    discord_notify_ttl?: number;
}

/** 설정 화면에 표시할 알림 종류 (백엔드가 목록을 내려준다). */
export interface NotificationKindInfo {
    value: string;
    label: string;
}

/** 알림 전송 채널의 설정/가용 상태. */
export interface NotificationTransportStatus {
    name: string;
    configured: boolean;
    available: boolean;
}

/** 알림 파이프라인 진단 결과. */
export interface NotificationStatus {
    available: boolean;
    reason?: string;
    queued?: number;
    delivered?: number;
    dropped?: number;
    expired?: number;
    pending?: number;
    transports?: NotificationTransportStatus[];
}

// ── Upload Types ─────────────────────────────────────────

/** 파일 하나의 상태. retry는 실패해서 다시 올릴 때를 기다리는 중이다. */
export type UploadFileState = "pending" | "uploading" | "retry" | "done";

export interface UploadStatus {
    /** blocked는 사람이 고칠 때까지, waiting은 정해진 시각까지 멈춘 상태다. */
    state: "off" | "paused" | "blocked" | "uploading" | "checking" | "waiting" | "idle";
    /** 멈추거나 기다리는 이유. */
    message: string | null;
    resume_at: string | null;
    current: {
        id: number;
        name: string;
        path: string;
        size_bytes: number;
        sent_bytes: number;
        speed_bytes: number;
        eta_seconds: number | null;
    } | null;
    sent_24h_bytes: number;
    /** 한도가 없으면 null. */
    limit_24h_bytes: number | null;
    /** 아직 확인하지 않았으면 null. */
    drive_free_bytes: number | null;
    totals: Record<UploadFileState, { count: number; bytes: number }>;
}

/** 앱에서 로그인한 업로드용 Google 계정. */
export interface DriveAccount {
    /** 이 버전에 Google 로그인이 들어 있는지. */
    available: boolean;
    connected: boolean;
    /** 연결하지 않았으면 null. 주소를 알 수 없는 계정이면 빈 문자열. */
    email: string | null;
    /** 사용자가 Google 페이지에 코드를 입력하기를 기다리는 로그인. */
    login: { code: string; url: string; expires_in_seconds: number } | null;
    /** 마지막 로그인이 실패한 이유. */
    error: string | null;
}

export interface UploadFile {
    id: number;
    name: string;
    path: string;
    size_bytes: number;
    state: UploadFileState;
    attempts: number;
    next_attempt_at: string | null;
    last_error: string | null;
    verified_at: string | null;
}

// ── Chat Log Types ───────────────────────────────────────

/** 여러 개를 지운 결과. 일부를 지우지 못해도 나머지는 지우고 이유를 알려준다. */
export interface DeleteResult {
    deleted: number;
    failed?: { name: string; reason: string }[];
}

export interface ChatLogFile {
    file_id: string;
    filename: string;
    channel: string;
    size_bytes: number;
    message_count: number;
    created_at: string;
    modified_at: string;
    /** 지금 녹화하는 방송의 채팅. 지울 수 없다. */
    is_recording: boolean;
}

export interface ChatMessageItem {
    timestamp: string;
    user_id: string | null;
    nickname: string;
    message: string;
}

export interface MessagesResponse {
    messages: ChatMessageItem[];
    total: number;
    page: number;
    limit: number;
    has_next: boolean;
}

// ── Stats Types ─────────────────────────────────────────

export interface ChannelLiveStat {
    /** 구버전 서버에는 없다. 그때는 channel_id로 묶어 주므로 겹치지 않는다. */
    composite_key?: string;
    platform?: Platform;
    channel_id: string;
    channel_name: string;
    session_count: number;
    total_duration_seconds: number;
    total_size_bytes: number;
    live_detected_count: number;
}

export interface LiveSession {
    id: number;
    channel_id: string;
    channel_name: string;
    started_at: string | null;
    ended_at: string | null;
    duration_seconds: number;
    file_size_bytes: number;
    output_path: string | null;
}

export interface StatsResponse {
    live: {
        total_duration_seconds: number;
        total_size_bytes: number;
        total_sessions: number;
        by_channel: ChannelLiveStat[];
    };
    vod: {
        total_completed: number;
        total_size_bytes: number;
        by_type: { chzzk: number; external: number };
    };
    storage: {
        download_dir: string;
        used_bytes: number;
        total_bytes: number;
        free_bytes: number;
    };
    recent_sessions: LiveSession[];
}

// ── System / Update Types ───────────────────────────────

export interface UpdateInfo {
    current_version: string;
    latest_version: string;
    has_update: boolean;
    release_notes: string;
    published_at: string;
    download_url: string;
    checked_at: string | null;
    /** 마지막 확인이 실패한 이유. 성공했으면 null. */
    check_error?: string | null;
    environment: "windows-exe" | "windows-zip" | "linux-native";
}

// ── System Logs Types ───────────────────────────────────

export interface SystemLogFile {
    filename: string;
    size_bytes: number;
    modified_at: string;
}

export interface SystemLogResponse {
    filename: string;
    content: string;
    total_lines: number;
    lines_returned: number;
}

// ── API Functions ───────────────────────────────────────

export const api = {
    // Channels
    addChannel: async (channel_id: string, auto_record: boolean = true) => {
        const res = await client.post("/stream/channels", {
            channel_id,
            auto_record,
        });
        return res.data;
    },
    removeChannel: async (channel_id: string) => {
        const res = await client.delete(`/stream/channels/${encodeURIComponent(channel_id)}`);
        return res.data;
    },
    toggleAutoRecord: async (channel_id: string) => {
        const res = await client.patch(`/stream/channels/${encodeURIComponent(channel_id)}/auto-record`);
        return res.data;
    },

    // Recording
    startRecording: async (channel_id: string) => {
        const res = await client.post<RecordingActionResult>(`/stream/record/${encodeURIComponent(channel_id)}/start`);
        return res.data;
    },
    stopRecording: async (channel_id: string) => {
        const res = await client.post<RecordingActionResult>(`/stream/record/${encodeURIComponent(channel_id)}/stop`);
        return res.data;
    },
    stopAllRecordings: async () => {
        const res = await client.post<{ stopped_count: number; message: string }>("/stream/record/stop-all");
        return res.data;
    },

    // Monitor

    // VOD
    downloadVod: async (url: string, quality: string = "best", output_dir?: string) => {
        const res = await client.post<{ task_id: string; message: string }>("/vod/download", {
            url,
            quality,
            output_dir,
        });
        return res.data;
    },
    getAllVodStatus: async () => {
        const res = await client.get<VodStatusResponse>("/vod/status");
        return res.data;
    },
    cancelVodDownload: async (task_id: string) => {
        const res = await client.post(`/vod/${task_id}/cancel`);
        return res.data;
    },
    pauseVodDownload: async (task_id: string) => {
        const res = await client.post(`/vod/${task_id}/pause`);
        return res.data;
    },
    resumeVodDownload: async (task_id: string) => {
        const res = await client.post(`/vod/${task_id}/resume`);
        return res.data;
    },
    retryVodDownload: async (task_id: string) => {
        const res = await client.post<{ message: string; old_task_id: string; new_task_id: string }>(`/vod/${task_id}/retry`);
        return res.data;
    },
    reorderVodTasks: async (task_ids: string[]) => {
        const res = await client.post("/vod/reorder", { task_ids });
        return res.data;
    },
    clearCompletedVodTasks: async () => {
        const res = await client.post<{ message: string; deleted_count: number; remaining_count: number }>("/vod/clear-completed");
        return res.data;
    },
    openVodFileLocation: async (task_id: string) => {
        const res = await client.post<{ message: string; path: string }>(`/vod/${task_id}/open-location`);
        return res.data;
    },

    // Settings
    getSettings: async () => {
        const res = await client.get<Settings>("/settings");
        return res.data;
    },
    updateCookies: async (nid_aut: string, nid_ses: string) => {
        const res = await client.put("/settings/cookies", { nid_aut, nid_ses });
        return res.data;
    },
    updateDownloadSettings: async (keep_download_parts: boolean, max_record_retries: number) => {
        const res = await client.put("/settings/download", { keep_download_parts, max_record_retries });
        return res.data;
    },
    updateGeneralSettings: async (data: GeneralSettingsUpdate) => {
        const res = await client.put("/settings/general", data);
        return res.data;
    },
    updateVodSettings: async (data: VodSettingsUpdate) => {
        const res = await client.put("/settings/vod", data);
        return res.data;
    },
    updateChatSettings: async (data: ChatSettingsUpdate) => {
        const res = await client.put("/settings/chat", data);
        return res.data;
    },
    updateUploadSettings: async (data: UploadSettingsUpdate) => {
        const res = await client.put("/settings/upload", data);
        return res.data;
    },
    updateDiscordSettings: async (data: DiscordSettingsUpdate) => {
        const res = await client.put("/settings/discord", data);
        return res.data;
    },
    getNotificationStatus: async (): Promise<NotificationStatus> => {
        const res = await client.get<NotificationStatus>("/settings/discord/status");
        return res.data;
    },
    sendTestNotification: async (): Promise<{ message: string }> => {
        const res = await client.post<{ message: string }>("/settings/discord/test");
        return res.data;
    },
    testCookies: async () => {
        const res = await client.post("/settings/cookies/test");
        return res.data;
    },
    browseDirs: async (path?: string): Promise<BrowseDirsResponse> => {
        const res = await client.get<BrowseDirsResponse>("/settings/browse-dirs", {
            params: path !== undefined ? { path } : {},
        });
        return res.data;
    },

    // Platform Channels (멀티 플랫폼)
    addPlatformChannel: async (platform: Platform, channel_id: string, auto_record: boolean = true) => {
        const res = await client.post("/platforms/channels", { platform, channel_id, auto_record });
        return res.data;
    },
    removePlatformChannel: async (platform: Platform, channel_id: string) => {
        const res = await client.delete(`/platforms/channels/${platform}/${encodeURIComponent(channel_id)}`);
        return res.data;
    },
    togglePlatformAutoRecord: async (platform: Platform, channel_id: string) => {
        const res = await client.patch(`/platforms/channels/${platform}/${encodeURIComponent(channel_id)}/auto-record`);
        return res.data;
    },
    scanNow: async (compositeKey?: string) => {
        const params = compositeKey ? { composite_key: compositeKey } : {};
        const res = await client.post("/platforms/scan-now", null, { params });
        return res.data;
    },
    getPlatformStatus: async (): Promise<PlatformStatus> => {
        const res = await client.get<PlatformStatus>("/platforms/status");
        return res.data;
    },
    updateTwitcastingSettings: async (data: TwitcastingSettingsUpdate) => {
        const res = await client.put("/platforms/settings/twitcasting", data);
        return res.data;
    },
    uploadXCookie: async (file: File) => {
        const form = new FormData();
        form.append("file", file);
        const res = await client.post("/platforms/x/cookie", form, {
            headers: { "Content-Type": "multipart/form-data" },
        });
        return res.data;
    },
    deleteXCookie: async () => {
        const res = await client.delete("/platforms/x/cookie");
        return res.data;
    },
    uploadYoutubeCookie: async (file: File) => {
        const form = new FormData();
        form.append("file", file);
        const res = await client.post("/platforms/youtube/cookie", form, {
            headers: { "Content-Type": "multipart/form-data" },
        });
        return res.data;
    },
    saveYoutubeCookieText: async (text: string) => {
        const res = await client.post("/platforms/youtube/cookie-text", { text });
        return res.data;
    },
    loginYoutubeBrowser: async () => {
        const res = await client.post("/platforms/youtube/browser-login");
        return res.data;
    },
    deleteYoutubeCookie: async () => {
        const res = await client.delete("/platforms/youtube/cookie");
        return res.data;
    },

    // Stats
    getStats: async (): Promise<StatsResponse> => {
        const res = await client.get<StatsResponse>("/stats/");
        return res.data;
    },
    getSessions: async (limit: number) => {
        const res = await client.get<{ sessions: LiveSession[]; total: number }>("/stats/sessions", { params: { limit } });
        return res.data;
    },
    /** 녹화 이력을 지운다. 녹화 파일은 그대로 둔다. */
    deleteSessions: async (ids: number[]) => {
        const res = await client.post<DeleteResult>("/stats/sessions/delete", { ids });
        return res.data;
    },
    /** 채널 하나의 녹화 이력과 라이브 감지 기록을 모두 지운다. */
    deleteChannelRecords: async (composite_key: string) => {
        const res = await client.delete<DeleteResult>(`/stats/channels/${encodeURIComponent(composite_key)}`);
        return res.data;
    },

    // Uploads
    getUploadStatus: async () => {
        const res = await client.get<UploadStatus>("/uploads");
        return res.data;
    },
    getUploadFiles: async (state: UploadFileState) => {
        const res = await client.get<UploadFile[]>("/uploads/files", { params: { state } });
        return res.data;
    },
    scanUploads: async () => {
        const res = await client.post<{ added: number }>("/uploads/scan");
        return res.data;
    },
    pauseUploads: async () => {
        const res = await client.post<UploadStatus>("/uploads/pause");
        return res.data;
    },
    resumeUploads: async () => {
        const res = await client.post<UploadStatus>("/uploads/resume");
        return res.data;
    },
    retryUpload: async (id: number) => {
        const res = await client.post<UploadStatus>(`/uploads/${id}/retry`);
        return res.data;
    },
    getDriveAccount: async () => {
        const res = await client.get<DriveAccount>("/uploads/account");
        return res.data;
    },
    startDriveLogin: async () => {
        const res = await client.post<DriveAccount>("/uploads/account/login");
        return res.data;
    },
    cancelDriveLogin: async () => {
        const res = await client.delete<DriveAccount>("/uploads/account/login");
        return res.data;
    },
    disconnectDrive: async () => {
        const res = await client.delete<DriveAccount>("/uploads/account");
        return res.data;
    },

    // Tags
    getTags: async () => {
        const res = await client.get<{ tags: string[] }>("/tags");
        return res.data;
    },
    createTag: async (name: string) => {
        const res = await client.post<{ tags: string[] }>("/tags", { name });
        return res.data;
    },
    /** 태그를 전역에서 지운다. 백엔드가 모든 채널에서도 함께 떼어낸다. */
    deleteTag: async (name: string) => {
        const res = await client.delete<{ status: string; deleted: string }>(`/tags/${encodeURIComponent(name)}`);
        return res.data;
    },
    updateChannelTags: async (channel_id: string, tags: string[]) => {
        const res = await client.patch<{ status: string; tags: string[] }>(`/tags/channel/${encodeURIComponent(channel_id)}`, { tags });
        return res.data;
    },

    // System & Update
    getUpdateStatus: async (): Promise<UpdateInfo> => {
        const res = await client.get<UpdateInfo>("/system/update");
        return res.data;
    },
    checkUpdateNow: async (): Promise<UpdateInfo> => {
        const res = await client.post<UpdateInfo>("/system/update/check");
        return res.data;
    },

    // Chat Logs
    getChatFiles: async () => {
        const res = await client.get<ChatLogFile[]>("/chat/files");
        return res.data;
    },
    getChatMessages: async (
        file_id: string,
        params: { page?: number; limit?: number; search?: string; nickname?: string }
    ) => {
        const res = await client.get<MessagesResponse>(`/chat/files/${file_id}/messages`, {
            params,
        });
        return res.data;
    },
    getChatDownloadUrl: (file_id: string): string =>
        `${API_BASE_URL}/chat/files/${file_id}/download`,
    deleteChatFiles: async (file_ids: string[]) => {
        const res = await client.post<DeleteResult>("/chat/files/delete", { file_ids });
        return res.data;
    },

    // System Logs
    getSystemLogFiles: async (): Promise<SystemLogFile[]> => {
        const res = await client.get<SystemLogFile[]>("/system/logs");
        return res.data;
    },
    getSystemLogContent: async (filename: string, lines?: number): Promise<SystemLogResponse> => {
        const res = await client.get<SystemLogResponse>(`/system/logs/${filename}`, {
            params: lines !== undefined ? { lines } : {},
        });
        return res.data;
    },
    deleteSystemLogs: async (filenames: string[]) => {
        const res = await client.post<DeleteResult>("/system/logs/delete", { filenames });
        return res.data;
    },
};
