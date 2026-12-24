import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { api, whenSignedOut } from '../api';
import { gateView, isExposed, openTicket, sessionNote, signInRequired } from '../lib/access';
import SignInPage from '../pages/SignInPage';
import TicketPage from '../pages/TicketPage';
import { Spinner } from '../components/ui/feedback';
import { useLanguage } from '../i18n/useLanguage';

const AuthContext = createContext(null);

export function useAuth() {
    const value = useContext(AuthContext);
    if (!value) throw new Error('useAuth must be used inside <AuthProvider>');
    return value;
}

/** Spends the ticket in the address, which is good once, and takes it out of sight and history. */
async function comeIn() {
    const ticket = openTicket(window.location.hash);
    if (!ticket) return;
    window.history.replaceState(null, '', window.location.pathname + window.location.search);
    // spent, expired, or she has a password: what the session says next is what counts
    await api.openWithTicket(ticket).catch(() => {});
}

/**
 * The gate in front of the app.
 *
 * Everything below it is unmounted while nobody is signed in, so the timers and
 * the event stream stop with the session and nothing it showed stays on screen.
 */
export function AuthProvider({ children }) {
    useLanguage();
    const [session, setSession] = useState(null);
    const asking = useRef(null);

    // a dozen requests are refused at once when a session ends: ask only once
    const refresh = useCallback(() => {
        asking.current ??= comeIn()
            .then(() => api.authSession())
            .catch(() => ({ unreachable: true }))
            .then(setSession)
            .finally(() => { asking.current = null; });
        return asking.current;
    }, []);

    useEffect(() => { refresh(); }, [refresh]);
    useEffect(() => whenSignedOut(refresh), [refresh]);

    // nothing refuses anything on a server with sign-in off, so only asking again finds that out
    const unreachable = Boolean(session?.unreachable);
    useEffect(() => {
        if (!unreachable) return undefined;
        const timer = setInterval(refresh, 4000);
        return () => clearInterval(timer);
    }, [unreachable, refresh]);

    const signOut = useCallback(async () => {
        await api.logout();
        await refresh();
    }, [refresh]);

    const required = signInRequired(session);
    const exposed = isExposed(session);
    const username = session?.username || '';
    const hasPassword = Boolean(session?.has_password);
    const managed = Boolean(session?.managed_by_environment);
    const lasts = sessionNote(session?.session);
    const value = useMemo(
        () => ({ required, exposed, username, hasPassword, managed, lasts, signOut, refresh }),
        [required, exposed, username, hasPassword, managed, lasts, signOut, refresh],
    );
    const view = gateView(session);

    return (
        <AuthContext.Provider value={value}>
            {view === 'app' && children}
            {view === 'checking' && (
                <div className="grid h-full place-items-center"><Spinner size={22} /></div>
            )}
            {view === 'ticket' && <TicketPage onRetry={refresh} />}
            {(view === 'login' || view === 'setup') && (
                <SignInPage key={view} mode={view} needsCode={Boolean(session.setup_code_required)} />
            )}
        </AuthContext.Provider>
    );
}
