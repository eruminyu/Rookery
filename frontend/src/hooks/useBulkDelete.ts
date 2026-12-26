import { useState } from "react";
import type { DeleteResult } from "../api/client";
import { useConfirm } from "../components/ui/ConfirmModal";
import { useToast } from "../components/ui/Toast";
import { getErrorMessage } from "../utils/error";

interface Options<K> {
    /** 지우는 것의 이름 (예: "채팅 로그"). */
    noun: string;
    /** 확인창에 적을 내용. */
    warning: (keys: K[]) => string;
    request: (keys: K[]) => Promise<DeleteResult>;
    /** 지운 뒤 할 일 (목록 다시 불러오기). 일부를 지우지 못했을 때도 부른다. */
    onDeleted: (keys: K[]) => void;
}

/** useBulkDelete가 돌려주는 값. 화면 조각은 primitives의 SelectionBar와 SelectableRow다. */
export interface BulkDelete<K> {
    selecting: boolean;
    selected: ReadonlySet<K>;
    deleting: boolean;
    start: () => void;
    stop: () => void;
    /** 모두 골라져 있으면 모두 풀고, 아니면 모두 고른다. */
    toggle: (keys: K[]) => void;
    /** 확인을 받고 고른 것을 지운다. */
    remove: () => void;
}

/**
 * 목록에서 여러 개를 골라 한꺼번에 지우는 절차.
 *
 * 목록을 누르는 것이 평소에는 '열기'라서, 선택하는 동안에만 '고르기'로 뜻을 바꾼다.
 */
export function useBulkDelete<K extends string | number>({ noun, warning, request, onDeleted }: Options<K>): BulkDelete<K> {
    const [selecting, setSelecting] = useState(false);
    const [selected, setSelected] = useState<ReadonlySet<K>>(new Set());
    const [deleting, setDeleting] = useState(false);
    const toast = useToast();
    const confirm = useConfirm();

    const show = (visible: boolean) => {
        setSelecting(visible);
        setSelected(new Set());
    };

    const toggle = (keys: K[]) => setSelected((current) => {
        const next = new Set(current);
        if (keys.every((key) => next.has(key))) keys.forEach((key) => next.delete(key));
        else keys.forEach((key) => next.add(key));
        return next;
    });

    const remove = async () => {
        const keys = [...selected];
        const ok = await confirm({
            title: `${noun} 삭제`,
            message: warning(keys),
            confirmText: `${keys.length}개 삭제`,
            variant: "danger",
        });
        if (!ok) return;

        setDeleting(true);
        try {
            const { deleted, failed = [] } = await request(keys);
            if (deleted > 0) toast.success(`${noun} ${deleted}개를 지웠습니다.`);
            if (failed.length > 0) {
                toast.error(`${failed.length}개는 지우지 못했습니다. ${failed[0].name}: ${failed[0].reason}`);
            }
            show(false);
            onDeleted(keys);
        } catch (error) {
            toast.error(getErrorMessage(error, `${noun} 삭제에 실패했습니다.`));
        } finally {
            setDeleting(false);
        }
    };

    return {
        selecting, selected, deleting, toggle, remove,
        start: () => show(true),
        stop: () => show(false),
    };
}
