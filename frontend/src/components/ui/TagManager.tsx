import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Tag, X, Plus, Check, Trash2 } from "lucide-react";
import { clsx } from "clsx";

/** 메뉴와 태그 줄, 메뉴와 화면 가장자리 사이의 간격(px). */
const MENU_GAP = 6;

interface TagManagerProps {
    availableTags: string[];
    selectedTags: string[];
    onAddTag: (tag: string) => void;
    onRemoveTag: (tag: string) => void;
    onCreateTag: (tag: string) => void;
    /**
     * 태그를 전역에서 지운다.
     *
     * 넘기지 않으면 삭제 버튼이 아예 그려지지 않는다. 채널 카드에서는 일부러 넘기지
     * 않는다 — "이 채널에서 떼기"와 "전역에서 지우기"가 나란히 놓이면 잘못 누르기 쉽다.
     */
    onDeleteTag?: (tag: string) => void;
    disabled?: boolean;
}

export function TagManager({
    availableTags,
    selectedTags,
    onAddTag,
    onRemoveTag,
    onCreateTag,
    onDeleteTag,
    disabled = false,
}: TagManagerProps) {
    const [isOpen, setIsOpen] = useState(false);
    const [inputValue, setInputValue] = useState("");
    const containerRef = useRef<HTMLDivElement>(null);
    const menuRef = useRef<HTMLDivElement>(null);
    const inputRef = useRef<HTMLInputElement>(null);

    const close = () => {
        setIsOpen(false);
        setInputValue("");
    };

    /** 메뉴를 태그 줄 바로 아래에 둔다. 아래가 좁고 위에 자리가 있으면 위로 연다. */
    const placeMenu = useCallback(() => {
        const menu = menuRef.current;
        const container = containerRef.current;
        if (!menu || !container) return;
        const anchor = container.getBoundingClientRect();
        const { clientWidth, clientHeight } = document.documentElement;
        const below = anchor.bottom + MENU_GAP;
        const above = anchor.top - MENU_GAP - menu.offsetHeight;
        const openUp = below + menu.offsetHeight > clientHeight && above >= 0;
        const maxLeft = clientWidth - menu.offsetWidth - MENU_GAP;
        menu.style.top = `${openUp ? above : below}px`;
        menu.style.left = `${Math.max(MENU_GAP, Math.min(anchor.left, maxLeft))}px`;
    }, []);

    // 채널 카드와 목록은 넘치는 내용을 자른다. 잘리지 않게 화면 최상위 레이어(popover)에 띄우고
    // 위치를 직접 맞춘다. CSS만으로 맞추는 앵커 배치는 Firefox에서 동작하지 않는다.
    useLayoutEffect(() => {
        if (!isOpen) return;
        menuRef.current?.togglePopover?.(true);
        placeMenu();
        inputRef.current?.focus();
        window.addEventListener("scroll", placeMenu, true);
        window.addEventListener("resize", placeMenu);
        return () => {
            window.removeEventListener("scroll", placeMenu, true);
            window.removeEventListener("resize", placeMenu);
        };
    }, [isOpen, placeMenu]);

    // 태그를 고르거나 채널 목록이 갱신되면 태그 줄의 위치와 크기가 바뀐다.
    useLayoutEffect(placeMenu);

    // 내부 클릭 이외 시 닫기
    useEffect(() => {
        function handleClickOutside(event: MouseEvent) {
            if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
                close();
            }
        }
        if (isOpen) {
            document.addEventListener("mousedown", handleClickOutside);
        }
        return () => {
            document.removeEventListener("mousedown", handleClickOutside);
        };
    }, [isOpen]);

    const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
        if (e.key === "Enter" && inputValue.trim()) {
            e.preventDefault();
            const newTag = inputValue.trim();
            if (!availableTags.includes(newTag)) {
                onCreateTag(newTag);
            }
            if (!selectedTags.includes(newTag)) {
                onAddTag(newTag);
            }
            setInputValue("");
        }
        if (e.key === "Escape") {
            close();
        }
    };

    const toggleTag = (tag: string) => {
        if (selectedTags.includes(tag)) {
            onRemoveTag(tag);
        } else {
            onAddTag(tag);
        }
    };

    const unselectedTags = availableTags.filter((t) => !selectedTags.includes(t));
    const filteredAvailable = unselectedTags.filter((t) =>
        t.toLowerCase().includes(inputValue.toLowerCase())
    );

    const isExactMatchFree =
        inputValue.trim() !== "" && !availableTags.includes(inputValue.trim());

    return (
        <div
            className="inline-flex items-center gap-1.5 flex-wrap"
            ref={containerRef}
            onBlur={(event) => {
                // 최상위 레이어는 모달보다 위에 그려진다. 다른 창으로 포커스가 옮겨 가면 닫아 가리지 않게 한다.
                if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) close();
            }}
        >
            {/* 선택된 태그 목록 */}
            {selectedTags.map((tag) => (
                <span
                    key={tag}
                    className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-medium btn-ghost-primary border border-transparent"
                >
                    {tag}
                    {!disabled && (
                        <button
                            onClick={() => onRemoveTag(tag)}
                            className="hover:bg-surface-4/70 rounded-full p-0.5 transition-colors focus:outline-none"
                        >
                            <X className="w-2.5 h-2.5" />
                        </button>
                    )}
                </span>
            ))}

            {/* 태그 추가 버튼 */}
            {!disabled && (
                <button
                    onClick={() => setIsOpen(true)}
                    className="inline-flex items-center justify-center w-5 h-5 rounded-full border border-dashed border-line-strong hover:border-[var(--primary)] hover:bg-surface-3 text-ink-faint hover:text-[var(--primary)] transition-colors focus:outline-none"
                    title="태그 관리"
                >
                    <Plus className="w-3 h-3" />
                </button>
            )}

            {/* 드롭다운 */}
            {isOpen && !disabled && (
                <div
                    ref={menuRef}
                    popover="manual"
                    className="fixed w-52 bg-surface-2 border border-line-strong rounded-[var(--radius-control)] shadow-xl z-50 overflow-hidden text-sm text-inherit surface-raise"
                >
                    <div className="p-2 border-b border-line bg-surface-1/70">
                        <div className="relative flex items-center">
                            <Tag className="absolute left-2 w-3.5 h-3.5 text-ink-faint" />
                            <input
                                ref={inputRef}
                                type="text"
                                value={inputValue}
                                onChange={(e) => setInputValue(e.target.value)}
                                onKeyDown={handleKeyDown}
                                placeholder="태그 검색 또는 생성..."
                                className="w-full bg-transparent text-ink placeholder:text-ink-faint pl-7 pr-2 py-1 text-xs focus:outline-none"
                            />
                        </div>
                    </div>
                    <div className="max-h-40 overflow-y-auto scrollbar-thin py-1">
                        {isExactMatchFree && (
                            <button
                                onClick={() => {
                                    const newTag = inputValue.trim();
                                    onCreateTag(newTag);
                                    onAddTag(newTag);
                                    setInputValue("");
                                }}
                                className="w-full text-left px-3 py-1.5 text-xs text-[var(--primary)] hover:bg-surface-3 transition-colors flex items-center gap-2"
                            >
                                <Plus className="w-3.5 h-3.5" />
                                <span>"{inputValue.trim()}" 생성</span>
                            </button>
                        )}
                        {filteredAvailable.map((tag) => (
                            // 버튼 안에 버튼을 넣을 수 없어 행을 감싼다.
                            <div key={tag} className="flex items-center group/tag">
                                <button
                                    onClick={() => toggleTag(tag)}
                                    className={clsx(
                                        "flex-1 min-w-0 text-left px-3 py-1.5 text-xs transition-colors flex items-center justify-between",
                                        selectedTags.includes(tag)
                                            ? "text-[var(--primary)] bg-[var(--primary-dim)]"
                                            : "text-ink-muted hover:bg-surface-3 hover:text-ink"
                                    )}
                                >
                                    <span className="truncate mr-2">{tag}</span>
                                    {selectedTags.includes(tag) && <Check className="w-3 h-3 shrink-0" />}
                                </button>
                                {onDeleteTag && (
                                    <button
                                        onClick={() => {
                                            // 삭제를 확인받는 창을 메뉴가 가리지 않게 먼저 닫는다.
                                            close();
                                            onDeleteTag(tag);
                                        }}
                                        title={`'${tag}' 태그를 전역에서 삭제`}
                                        aria-label={`${tag} 태그를 전역에서 삭제`}
                                        className="shrink-0 px-2 py-1.5 text-ink-faint opacity-0 group-hover/tag:opacity-100 focus-visible:opacity-100 hover:text-danger transition-opacity focus:outline-none"
                                    >
                                        <Trash2 className="w-3 h-3" />
                                    </button>
                                )}
                            </div>
                        ))}
                        {filteredAvailable.length === 0 && !isExactMatchFree && (
                            <div className="px-3 py-2 text-xs text-ink-faint text-center">
                                결과 없음
                            </div>
                        )}
                    </div>
                </div>
            )}
        </div>
    );
}
