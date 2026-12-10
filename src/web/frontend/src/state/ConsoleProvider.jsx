import React, { createContext, useCallback, useContext, useMemo, useState } from 'react';
import { api } from '../api';
import MinecraftConsole from '../components/console/MinecraftConsole';
import { useAuth } from './AuthProvider';
import { useToast } from './ToastProvider';

const ConsoleContext = createContext({ available: false, open: () => { } });

const FALLBACK_URL = 'ws://127.0.0.1:8080';

/**
 * The Minecraft console, openable from anywhere.
 *
 * It used to live behind one button on the Abilities page, so whoever was in
 * Settings, Minecraft (where the mod is configured) had no idea it existed.
 * Now the Abilities card, the Minecraft settings and the command palette all
 * open the same one.
 *
 * The console dials the mod from this browser, which only works on the machine
 * beside the game: on an exposed dashboard it is not offered at all.
 */
export function ConsoleProvider({ children }) {
    const { exposed } = useAuth();
    const toast = useToast();
    const [serverUrl, setServerUrl] = useState(null);

    const open = useCallback(async () => {
        if (exposed) return;
        try {
            const config = await api.config();
            setServerUrl(config?.skills?.minecraft?.server_url || FALLBACK_URL);
        } catch (e) {
            toast.info('Using the default address', e.message);
            setServerUrl(FALLBACK_URL);
        }
    }, [exposed, toast]);

    const close = useCallback(() => setServerUrl(null), []);
    const value = useMemo(() => ({ available: !exposed, open }), [exposed, open]);

    return (
        <ConsoleContext.Provider value={value}>
            {children}
            {serverUrl && <MinecraftConsole serverUrl={serverUrl} onClose={close} />}
        </ConsoleContext.Provider>
    );
}

export function useMinecraftConsole() {
    return useContext(ConsoleContext);
}
