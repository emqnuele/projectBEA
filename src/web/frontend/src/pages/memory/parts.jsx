import React, { useEffect, useRef, useState } from 'react';
import { Check, Pencil, Plus, Trash2, X } from 'lucide-react';
import { Glass } from '../../components/glass/Glass';
import { Button, IconButton } from '../../components/ui/controls';
import { Skeleton } from '../../components/ui/feedback';
import { cn } from '../../lib/cn';
import { useDialog } from '../../state/DialogProvider';
import { useToast } from '../../state/ToastProvider';

/** A titled pane: icon, title, what it is, a count and one action. */
export function Panel({ icon: Icon, title, hint, count, action, tone, className, children, bodyClassName }) {
    return (
        <Glass quiet className={cn('rounded-b3', className)}>
            <header className="flex items-start gap-2.5 px-4 pb-2.5 pt-3.5">
                {Icon && (
                    <span
                        className="mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-b1 border border-line bg-fill"
                        style={tone ? { color: tone } : undefined}
                    >
                        <Icon size={13} />
                    </span>
                )}
                <div className="min-w-0 flex-1">
                    <h2 className="flex items-center gap-2 font-display text-[13px] font-semibold text-text">
                        {title}
                        {count !== undefined && count !== null && (
                            <span className="tnum rounded-full bg-fill-2 px-1.5 py-px font-mono text-[10px] font-medium text-faint">{count}</span>
                        )}
                    </h2>
                    {hint && <p className="mt-0.5 text-[11px] leading-snug text-faint">{hint}</p>}
                </div>
                {action}
            </header>
            <div className={cn('px-4 pb-4', bodyClassName)}>{children}</div>
        </Glass>
    );
}

/**
 * One line she wrote down, with its own edit and delete. Editing happens in
 * place: Enter saves, Escape puts it back, Shift+Enter starts a new line.
 */
export function EditableRow({ text, meta, onSave, onDelete, confirmDelete, multiline = false, className, children }) {
    const [editing, setEditing] = useState(false);
    const [draft, setDraft] = useState(text);
    const [busy, setBusy] = useState(false);
    const box = useRef(null);
    const dialog = useDialog();
    const toast = useToast();

    useEffect(() => { if (!editing) setDraft(text); }, [text, editing]);
    useEffect(() => {
        if (!editing || !box.current) return;
        box.current.focus();
        box.current.setSelectionRange(box.current.value.length, box.current.value.length);
    }, [editing]);

    const save = async () => {
        const next = draft.trim();
        if (!next || next === text) { setEditing(false); return; }
        setBusy(true);
        try {
            await onSave(next);
            setEditing(false);
        } catch (e) {
            toast.error('Could not save the change', e.message);
        } finally {
            setBusy(false);
        }
    };

    const remove = async () => {
        if (confirmDelete) {
            const ok = await dialog.confirm({ danger: true, confirmLabel: 'Delete', ...confirmDelete });
            if (!ok) return;
        }
        setBusy(true);
        try {
            await onDelete();
        } catch (e) {
            toast.error('Could not delete it', e.message);
            setBusy(false);
        }
    };

    if (editing) {
        return (
            <div className={cn('rounded-b2 border border-line-strong bg-fill-2 p-2', className)}>
                <textarea
                    ref={box}
                    value={draft}
                    rows={multiline ? Math.min(12, Math.max(3, Math.ceil(draft.length / 70))) : Math.min(4, Math.max(1, Math.ceil(draft.length / 70)))}
                    onChange={(e) => setDraft(e.target.value)}
                    onKeyDown={(e) => {
                        if (e.key === 'Escape') { e.preventDefault(); setEditing(false); }
                        if (e.key === 'Enter' && !e.shiftKey && !multiline) { e.preventDefault(); save(); }
                        if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); save(); }
                    }}
                    aria-label="Edit"
                    className="bare w-full resize-y bg-transparent text-[12.5px] leading-relaxed text-text outline-none"
                />
                <div className="mt-1.5 flex items-center justify-end gap-1.5">
                    <span className="mr-auto font-mono text-[10px] text-faint">
                        {multiline ? 'Ctrl+Enter to save' : 'Enter to save'} · Esc to cancel
                    </span>
                    <Button size="sm" variant="ghost" onClick={() => setEditing(false)}><X size={12} /> Cancel</Button>
                    <Button size="sm" variant="primary" onClick={save} loading={busy}><Check size={12} /> Save</Button>
                </div>
            </div>
        );
    }

    return (
        <div
            className={cn(
                'group relative rounded-b2 border border-transparent px-2.5 py-2 transition-colors hover:border-line hover:bg-fill',
                busy && 'opacity-50',
                className,
            )}
        >
            <div className="pr-16">
                {children ?? <p className="whitespace-pre-wrap text-[12.5px] leading-snug text-text">{text}</p>}
                {meta && <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 font-mono text-[10px] text-faint">{meta}</div>}
            </div>
            <div className="absolute right-1.5 top-1.5 flex gap-0.5 opacity-0 transition-opacity focus-within:opacity-100 group-hover:opacity-100 [@media(hover:none)]:opacity-100">
                {onSave && (
                    <IconButton size="sm" label="Edit" onClick={() => setEditing(true)}><Pencil size={12} /></IconButton>
                )}
                {onDelete && (
                    <IconButton size="sm" label="Delete" onClick={remove} className="hover:text-[color:var(--flux-err)]">
                        <Trash2 size={12} />
                    </IconButton>
                )}
            </div>
        </div>
    );
}

/** A single line that adds something: type, Enter. */
export function AddRow({ placeholder, onAdd, label = 'Add', className, extra }) {
    const [text, setText] = useState('');
    const [busy, setBusy] = useState(false);
    const toast = useToast();

    const submit = async (event) => {
        event.preventDefault();
        const value = text.trim();
        if (!value) return;
        setBusy(true);
        try {
            await onAdd(value);
            setText('');
        } catch (e) {
            toast.error('Could not add it', e.message);
        } finally {
            setBusy(false);
        }
    };

    return (
        <form onSubmit={submit} className={cn('flex items-center gap-1.5', className)}>
            <div className="flex min-w-0 flex-1 items-center gap-2 rounded-b2 border border-dashed border-line bg-fill px-2.5 transition-colors focus-within:border-line-strong">
                <Plus size={12} className="shrink-0 text-faint" />
                <input
                    value={text}
                    onChange={(e) => setText(e.target.value)}
                    placeholder={placeholder}
                    aria-label={placeholder}
                    className="bare h-8 min-w-0 flex-1 bg-transparent text-[12.5px] text-text outline-none placeholder:text-faint"
                />
            </div>
            {extra}
            <Button size="sm" variant="outline" type="submit" loading={busy} disabled={!text.trim()}>{label}</Button>
        </form>
    );
}

/** A search box that sits inside a pane's toolbar. */
export function SearchBox({ value, onChange, placeholder, icon: Icon, className, autoFocus }) {
    return (
        <label className={cn('flex h-8 min-w-0 items-center gap-2 rounded-b2 border border-line bg-fill px-2.5 transition-colors focus-within:border-line-strong', className)}>
            {Icon && <Icon size={13} className="shrink-0 text-faint" />}
            <input
                value={value}
                autoFocus={autoFocus}
                onChange={(e) => onChange(e.target.value)}
                placeholder={placeholder}
                aria-label={placeholder}
                className="bare min-w-0 flex-1 bg-transparent text-[12.5px] text-text outline-none placeholder:text-faint"
            />
            {value && (
                <button type="button" onClick={() => onChange('')} className="text-faint hover:text-text" aria-label="Clear">
                    <X size={12} />
                </button>
            )}
        </label>
    );
}

/** A small pill toggle row, lighter than Segmented, for filters. */
export function Chips({ value, onChange, options, className }) {
    return (
        <div className={cn('flex flex-wrap gap-1', className)}>
            {options.map((option) => {
                const active = option.value === value;
                return (
                    <button
                        key={option.value}
                        type="button"
                        onClick={() => onChange(option.value)}
                        aria-pressed={active}
                        className={cn(
                            'inline-flex h-7 items-center gap-1.5 rounded-full border px-2.5 text-[11px] font-semibold transition-colors',
                            active ? 'border-line-strong bg-fill-3 text-text' : 'border-line text-faint hover:text-dim',
                        )}
                    >
                        {option.icon}
                        {option.label}
                        {option.count !== undefined && <span className="tnum font-mono text-[10px] font-medium text-faint">{option.count}</span>}
                    </button>
                );
            })}
        </div>
    );
}

/** The warmth bar: where she stands with someone, cold to warm. */
export function WarmthBar({ reading, className }) {
    return (
        <div className={cn('flex items-center gap-2', className)}>
            <div className="relative h-1.5 flex-1 overflow-hidden rounded-full bg-fill-3">
                <span className="absolute inset-y-0 left-1/2 w-px bg-[color:var(--line-strong)]" />
                <span
                    className="absolute inset-y-0 rounded-full"
                    style={{
                        left: `${Math.min(50, reading.percent)}%`,
                        right: `${100 - Math.max(50, reading.percent)}%`,
                        background: reading.value < 0 ? 'var(--text-faint)' : 'var(--vital)',
                    }}
                />
            </div>
            <span className="w-16 shrink-0 text-right font-mono text-[10px] text-faint">{reading.label}</span>
        </div>
    );
}

export function SectionSkeleton() {
    return (
        <div className="grid gap-2.5 sm:grid-cols-2 xl:grid-cols-3">
            {[0, 1, 2, 3, 4, 5].map((i) => <Skeleton key={i} className="h-36" />)}
        </div>
    );
}
