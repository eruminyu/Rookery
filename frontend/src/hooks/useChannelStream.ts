import { useCallback, useEffect, useRef, useState } from "react";
import { client, type Channel } from "../api/client";

/** SSE가 조용할 때를 대비한 보조 조회 간격. */
const POLL_INTERVAL_MS = 30_000;

interface ChannelStreamState {
    channels: Channel[];
    /** channels를 받은 시각(performance.now 기준). 녹화 경과 시간은 여기서부터 이어서 센다. */
    receivedAt: number;
    initialLoading: boolean;
    connectionError: boolean;
    fetchChannels: () => Promise<void>;
}

/** SSE가 끊겨도 직접 조회한 마지막 채널 목록을 유지한다. */
export function useChannelStream(): ChannelStreamState {
    const [snapshot, setSnapshot] = useState<{ channels: Channel[]; receivedAt: number }>({ channels: [], receivedAt: 0 });
    const [initialLoading, setInitialLoading] = useState(true);
    const [connectionError, setConnectionError] = useState(false);
    const streamDownRef = useRef(false);
    // 조회는 보낸 순서, SSE는 도착한 순서로 번호를 매긴다. 화면에 있는 것보다 번호가 낮으면
    // 늦게 도착한 옛 목록이므로 버린다.
    const lastTicketRef = useRef(0);
    const shownTicketRef = useRef(0);

    const showChannels = useCallback((ticket: number, channels: Channel[]) => {
        if (ticket < shownTicketRef.current) return;
        shownTicketRef.current = ticket;
        setSnapshot({ channels, receivedAt: performance.now() });
    }, []);

    const fetchChannels = useCallback(async () => {
        const ticket = ++lastTicketRef.current;
        try {
            const response = await client.get<Channel[]>("/platforms/channels");
            showChannels(ticket, response.data);
            // 목록을 받았더라도 실시간 연결이 끊긴 동안에는 안내를 남겨 둔다.
            setConnectionError(streamDownRef.current);
        } catch {
            setConnectionError(true);
        }
    }, [showChannels]);

    useEffect(() => {
        let eventSource: EventSource | null = null;
        let reconnectTimeout: ReturnType<typeof setTimeout> | undefined;
        let disposed = false;

        const connect = () => {
            if (disposed) return;
            const baseUrl = client.defaults.baseURL || "/api";
            eventSource = new EventSource(`${baseUrl}/events`);

            eventSource.onmessage = (event) => {
                if (!event.data || event.data === "ping") return;
                try {
                    const message = JSON.parse(event.data) as { type?: string; data?: Channel[] };
                    if (message.type === "status_update" && message.data) {
                        streamDownRef.current = false;
                        showChannels(++lastTicketRef.current, message.data);
                        setConnectionError(false);
                        setInitialLoading(false);
                    }
                } catch (error) {
                    console.error("SSE 메시지 파싱 실패:", error);
                }
            };

            eventSource.onerror = () => {
                streamDownRef.current = true;
                setConnectionError(true);
                eventSource?.close();
                // 재연결 전에도 목록을 갱신해 SSE 장애가 화면 공백으로 이어지지 않게 한다.
                fetchChannels();
                reconnectTimeout = setTimeout(connect, 5000);
            };
        };

        connect();
        // 최초 이벤트가 늦거나 실패해도 목록을 바로 보여주기 위해 직접 한 번 조회한다.
        fetchChannels().finally(() => setInitialLoading(false));

        // 연결은 살아 있는데 이벤트가 오지 않는 경우까지 대비한다. 보고 있지 않은 탭은 쉬고,
        // 다시 보는 순간 한 번 확인한다.
        const pollWhenVisible = () => {
            if (!document.hidden) fetchChannels();
        };
        const pollTimer = setInterval(pollWhenVisible, POLL_INTERVAL_MS);
        document.addEventListener("visibilitychange", pollWhenVisible);

        return () => {
            disposed = true;
            eventSource?.close();
            if (reconnectTimeout) clearTimeout(reconnectTimeout);
            clearInterval(pollTimer);
            document.removeEventListener("visibilitychange", pollWhenVisible);
        };
    }, [fetchChannels, showChannels]);

    return { ...snapshot, initialLoading, connectionError, fetchChannels };
}
