/**
 * 화면을 그리다 난 오류를 받아 내는 경계.
 *
 * 경계가 없으면 컴포넌트 하나의 오류로 React가 앱 전체를 내린다. 오류가 난 자리에 따라
 * 페이지만, 앱 틀, 라우터 바깥(토스트 등)의 세 단계로 나눠 받는다.
 */
import { Component, type ReactNode } from "react";
import { isRouteErrorResponse, useLocation, useNavigate, useRouteError } from "react-router-dom";
import { AlertTriangle, RotateCcw } from "lucide-react";
import { Button, Card, EmptyState } from "./ui/primitives";

function ErrorNotice({ title, guide, error, action }: {
    title: string;
    guide: string;
    error: unknown;
    action: ReactNode;
}) {
    return (
        <div role="alert">
            <EmptyState
                icon={AlertTriangle}
                title={title}
                description={(
                    <>
                        {guide}
                        <span className="block mt-3 font-mono text-[11px] break-all">
                            {error instanceof Error ? error.message : String(error)}
                        </span>
                    </>
                )}
                action={action}
            />
        </div>
    );
}

/** 페이지 하나의 오류. 사이드바는 그대로 남아 있고, 다른 메뉴로 이동하면 풀린다. */
export function PageError() {
    const error = useRouteError();
    const navigate = useNavigate();
    const { pathname, search } = useLocation();

    return (
        <Card>
            <ErrorNotice
                title="이 화면을 표시하지 못했습니다."
                guide="진행 중인 녹화에는 영향이 없습니다. 다시 시도하거나 다른 메뉴로 이동하세요."
                error={error}
                action={(
                    <Button icon={RotateCcw} onClick={() => navigate(pathname + search, { replace: true })}>
                        다시 시도
                    </Button>
                )}
            />
        </Card>
    );
}

function AppErrorScreen({ children }: { children: ReactNode }) {
    return (
        <div className="app-canvas fixed inset-0 flex items-center justify-center p-4 text-ink font-sans">
            <Card className="relative z-10 w-full max-w-lg">{children}</Card>
        </div>
    );
}

function AppCrash({ error }: { error: unknown }) {
    return (
        <AppErrorScreen>
            <ErrorNotice
                title="앱 화면을 표시하지 못했습니다."
                guide="진행 중인 녹화에는 영향이 없습니다. 새로고침한 뒤에도 계속되면 아래 내용을 제보해 주세요."
                error={error}
                action={<Button icon={RotateCcw} onClick={() => window.location.reload()}>새로고침</Button>}
            />
        </AppErrorScreen>
    );
}

/** 사이드바나 초기 설정 화면처럼 앱 틀에서 난 오류. 없는 주소로 들어온 경우도 여기로 온다. */
export function RootError() {
    const error = useRouteError();
    const navigate = useNavigate();

    if (isRouteErrorResponse(error) && error.status === 404) {
        return (
            <AppErrorScreen>
                <EmptyState
                    icon={AlertTriangle}
                    title="없는 주소입니다."
                    action={<Button onClick={() => navigate("/", { replace: true })}>대시보드로 이동</Button>}
                />
            </AppErrorScreen>
        );
    }
    return <AppCrash error={error} />;
}

/** 라우터 바깥에서 난 오류. 라우터의 errorElement가 닿지 않는 토스트와 확인 창까지 감싼다. */
export class AppErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean; error: unknown }> {
    state = { failed: false, error: null as unknown };

    static getDerivedStateFromError(error: unknown) {
        return { failed: true, error };
    }

    render() {
        return this.state.failed ? <AppCrash error={this.state.error} /> : this.props.children;
    }
}
