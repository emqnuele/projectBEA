import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { flushSync } from 'react-dom';
import { DEFAULTS, readAppearance } from '../lib/appearance';
import { canRefract } from '../lib/lens';

const STORAGE_KEY = 'bea.appearance';

const AppearanceContext = createContext(null);

/**
 * Light to dark in one frame is a flash of the whole screen. Where the browser
 * can snapshot the page, the two themes cross-fade instead (see
 * ::view-transition in index.css); anywhere else, and with reduced motion, it
 * simply switches.
 */
function crossfade(theme, apply) {
    const root = document.documentElement;
    const still = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    if (!document.startViewTransition || still || root.dataset.theme === theme) {
        apply();
        return;
    }
    document.startViewTransition(() => {
        flushSync(apply);
        root.dataset.theme = theme; // the snapshot is taken now, not after the effect
    });
}

export function useAppearance() {
    const value = useContext(AppearanceContext);
    if (!value) throw new Error('useAppearance must be used inside <AppearanceProvider>');
    return value;
}

function load() {
    try {
        return readAppearance(localStorage.getItem(STORAGE_KEY));
    } catch {
        return { ...DEFAULTS };
    }
}

/** The operator asked the system for solid surfaces: glass gives way to them. */
function usePrefersSolid() {
    const query = '(prefers-reduced-transparency: reduce)';
    const [solid, setSolid] = useState(() => typeof window !== 'undefined' && window.matchMedia?.(query).matches);
    useEffect(() => {
        const media = window.matchMedia?.(query);
        if (!media) return undefined;
        const onChange = () => setSolid(media.matches);
        media.addEventListener?.('change', onChange);
        return () => media.removeEventListener?.('change', onChange);
    }, []);
    return Boolean(solid);
}

export function AppearanceProvider({ children }) {
    const [settings, setSettings] = useState(load);
    const solid = usePrefersSolid();
    // the lens is the one part of the glass that only some engines can draw
    const lens = settings.glass && !solid && canRefract();

    useEffect(() => {
        const root = document.documentElement;
        root.dataset.theme = settings.theme;
        root.dataset.glass = settings.glass ? 'on' : 'off';
        root.dataset.lens = lens ? 'on' : 'off';
        root.style.setProperty('--accent-raw', settings.accent);
        root.style.setProperty('--lg-frost', `${settings.frost}px`);
        root.style.setProperty('--lg-light', String(settings.light));
        root.style.setProperty('--lg-depth', String(settings.depth));
        root.style.setProperty('--lg-saturate', String(settings.saturate));
        try {
            localStorage.setItem(STORAGE_KEY, JSON.stringify(settings));
        } catch { /* private mode: the session still works, it just won't persist */ }
    }, [settings, lens]);

    const set = useCallback((key, value) => {
        const apply = () => setSettings((prev) => ({ ...prev, [key]: value }));
        if (key === 'theme') crossfade(value, apply);
        else apply();
    }, []);
    const reset = useCallback(() => setSettings({ ...DEFAULTS }), []);
    const toggleTheme = useCallback(() => {
        const next = document.documentElement.dataset.theme === 'light' ? 'dark' : 'light';
        crossfade(next, () => setSettings((prev) => ({ ...prev, theme: next })));
    }, []);

    const value = useMemo(
        () => ({ settings, lens, set, reset, toggleTheme }),
        [settings, lens, set, reset, toggleTheme],
    );

    return <AppearanceContext.Provider value={value}>{children}</AppearanceContext.Provider>;
}
