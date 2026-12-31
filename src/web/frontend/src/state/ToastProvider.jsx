import React, { createContext, useCallback, useContext, useMemo, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { AlertTriangle, Check, Info, X } from 'lucide-react';
import { Button } from '../components/ui/controls';
import { SURFACE, riseFrom } from '../lib/springs';
import { t } from '../i18n/index.js';
import { useLanguage } from '../i18n/useLanguage';

const ToastContext = createContext(null);

export function useToast() {
    const value = useContext(ToastContext);
    if (!value) throw new Error('useToast must be used inside <ToastProvider>');
    return value;
}

const TONE = {
    success: { icon: Check, color: 'var(--flux-act)' },
    error: { icon: AlertTriangle, color: 'var(--flux-err)' },
    info: { icon: Info, color: 'var(--flux-in)' },
};

// the fifth one takes the place of the oldest that was only passing by
const MOST = 4;

function makeRoom(toasts) {
    const oldest = toasts.length < MOST ? -1 : toasts.findIndex((t) => !t.sticky);
    return toasts.filter((_, i) => i !== oldest);
}

/**
 * Confirmation used to be a modal you had to dismiss. Now it just passes by.
 *
 * One that asks for something is `sticky`: it stays until its X or one of its
 * `actions` is pressed, and `onClose` hears about the X.
 */
export function ToastProvider({ children }) {
    useLanguage();
    const [toasts, setToasts] = useState([]);
    const nextId = useRef(1);

    const dismiss = useCallback((id) => {
        setToasts((prev) => prev.filter((t) => t.id !== id));
    }, []);

    const push = useCallback((toast) => {
        const id = nextId.current++;
        setToasts((prev) => {
            // when the brain goes down every page reports the same failure at once;
            // the second identical card says nothing the first did not
            const duplicate = prev.find((t) => t.title === toast.title && t.detail === toast.detail);
            if (duplicate) {
                return prev.map((t) => (t.id === duplicate.id ? { ...t, repeats: (t.repeats || 1) + 1 } : t));
            }
            return [...makeRoom(prev), { id, tone: 'info', ...toast }];
        });
        if (toast.tone !== 'error' && !toast.sticky) {
            setTimeout(() => dismiss(id), toast.duration ?? 3800);
        }
        return id;
    }, [dismiss]);

    const value = useMemo(() => ({
        push,
        dismiss,
        success: (title, detail) => push({ tone: 'success', title, detail }),
        error: (title, detail) => push({ tone: 'error', title, detail }),
        info: (title, detail) => push({ tone: 'info', title, detail }),
    }), [push, dismiss]);

    return (
        <ToastContext.Provider value={value}>
            {children}
            {/* above whatever is typed in: one that waits for an answer must not sit on the send button */}
            <div
                className="pointer-events-none fixed bottom-24 right-4 z-[200] flex w-[min(92vw,22rem)] flex-col gap-2 sm:bottom-4 sm:[body:has([data-composer])_&]:bottom-32"
                role="status"
                aria-live="polite"
            >
                <AnimatePresence initial={false}>
                    {toasts.map((toast) => {
                        const tone = TONE[toast.tone] || TONE.info;
                        const Icon = toast.icon || tone.icon;
                        const color = toast.color || tone.color;
                        return (
                            <motion.div
                                key={toast.id}
                                layout
                                {...riseFrom(12, 0.97)}
                                transition={SURFACE}
                                className="glass-quiet glass-thick pointer-events-auto flex items-start gap-3 rounded-b2 p-3"
                            >
                                <span
                                    className="mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full"
                                    style={{ background: `color-mix(in srgb, ${color} 18%, transparent)`, color }}
                                >
                                    <Icon size={12} strokeWidth={2.6} />
                                </span>
                                <div className="min-w-0 flex-1">
                                    <p className="flex items-center gap-1.5 text-[13px] font-semibold leading-tight text-text">
                                        {toast.title}
                                        {toast.repeats > 1 && (
                                            <span className="rounded-full border border-line px-1.5 font-mono text-[11px] font-normal text-faint">
                                                ×{toast.repeats}
                                            </span>
                                        )}
                                    </p>
                                    {toast.detail && (
                                        <p className="mt-1 break-words text-xs leading-snug text-dim">{toast.detail}</p>
                                    )}
                                    {toast.actions && (
                                        <div className="-mr-6 mt-2.5 flex flex-wrap items-center gap-1">
                                            {toast.actions.map((action) => <Action key={action.label} {...action} />)}
                                        </div>
                                    )}
                                </div>
                                <button
                                    onClick={() => { dismiss(toast.id); toast.onClose?.(); }}
                                    aria-label={t('toast.dismiss')}
                                    className="-m-1 rounded-b1 p-1 text-faint transition-colors hover:text-text"
                                >
                                    <X size={13} />
                                </button>
                            </motion.div>
                        );
                    })}
                </AnimatePresence>
            </div>
        </ToastContext.Provider>
    );
}

/** A place to go is a link, and the one thing the notice is about; the rest is a quiet button. */
function Action({ label, href, onClick }) {
    if (!href) return <Button variant="ghost" size="sm" className="px-2!" onClick={onClick}>{label}</Button>;
    return (
        <a
            href={href}
            target="_blank"
            rel="noreferrer noopener"
            onClick={onClick}
            className="inline-flex h-8 select-none items-center rounded-b1 bg-text px-3 text-xs font-semibold text-bg
                       transition-all duration-150 hover:opacity-90 active:scale-[0.98]"
        >
            {label}
        </a>
    );
}
