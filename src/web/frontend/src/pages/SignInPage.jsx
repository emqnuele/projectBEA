import React, { useEffect, useState } from 'react';
import { api } from '../api';
import { signInProblem } from '../lib/access';
import { Glass } from '../components/glass/Glass';
import { Button } from '../components/ui/controls';
import { Field, SecretInput, TextInput } from '../components/ui/fields';
import { useAuth } from '../state/AuthProvider';
import { t } from '../i18n/index.js';

/** The door when she asks who you are: signing in, or creating the account. */
export default function SignInPage({ mode, needsCode }) {
    const setup = mode === 'setup';
    const { refresh } = useAuth();
    const [code, setCode] = useState('');
    const [username, setUsername] = useState('');
    const [password, setPassword] = useState('');
    const [repeat, setRepeat] = useState('');
    const [problem, setProblem] = useState('');
    const [busy, setBusy] = useState(false);
    const [wait, setWait] = useState(0);

    useEffect(() => {
        if (wait <= 0) return undefined;
        const timer = setTimeout(() => setWait((left) => left - 1), 1000);
        return () => clearTimeout(timer);
    }, [wait]);

    const submit = async (event) => {
        event.preventDefault();
        if (setup && password !== repeat) {
            setProblem(t('signIn.theTwoPasswordsAreNot'));
            return;
        }
        setBusy(true);
        setProblem('');
        try {
            await (setup
                ? api.setupOwner({ code: code.trim(), username: username.trim(), password })
                : api.login(username.trim(), password));
            await refresh();
        } catch (e) {
            // somebody chose the password first: this screen is out of date
            if (setup && e.status === 409) await refresh();
            setProblem(signInProblem(e, mode));
            setWait(e.retryAfter || 0);
        } finally {
            setBusy(false);
        }
    };

    const ready = username.trim() && password && (!setup || (repeat && (!needsCode || code.trim())));

    return (
        <main className="grid h-full place-items-center overflow-y-auto p-5">
            <Glass className="w-full max-w-sm rounded-b4 p-8">
                <h1 className="font-display text-4xl font-extrabold leading-none tracking-tight text-text">
                    {setup ? t('signIn.createYourAccount') : t('signIn.signIn')}
                </h1>
                <p className="mt-3 text-[13px] leading-relaxed text-dim">
                    {!setup && t('signIn.openTheControlRoom')}
                    {setup && !needsCode && t('signIn.thisIsTheFirstStart')}
                    {setup && needsCode && t('signIn.nobodyOwnsHerYetThe')}
                </p>

                <form onSubmit={submit} className="mt-6 space-y-4">
                    {setup && needsCode && (
                        <Field label={t('signIn.setupCode')} htmlFor="setup-code">
                            <TextInput
                                id="setup-code" autoFocus autoComplete="off" spellCheck="false"
                                value={code} onChange={(e) => setCode(e.target.value)}
                                className="font-mono"
                            />
                        </Field>
                    )}
                    <Field
                        label={t('signIn.username')}
                        htmlFor="username"
                        help={setup ? t('signIn.n3To32LettersNumbers') : undefined}
                    >
                        <TextInput
                            id="username" name="username" autoComplete="username" spellCheck="false"
                            autoCapitalize="none" autoFocus={!(setup && needsCode)}
                            value={username} onChange={(e) => setUsername(e.target.value)}
                        />
                    </Field>
                    <Field
                        label={t('common.password')}
                        htmlFor="password"
                        help={setup ? t('signIn.atLeast12CharactersA') : undefined}
                    >
                        <SecretInput
                            id="password"
                            autoComplete={setup ? 'new-password' : 'current-password'}
                            value={password} onChange={(e) => setPassword(e.target.value)}
                        />
                    </Field>
                    {setup && (
                        <Field label={t('signIn.repeatThePassword')} htmlFor="repeat">
                            <SecretInput
                                id="repeat" autoComplete="new-password"
                                value={repeat} onChange={(e) => setRepeat(e.target.value)}
                            />
                        </Field>
                    )}

                    <p role="alert" className="text-[12px] leading-snug empty:hidden" style={{ color: 'var(--flux-err)' }}>
                        {problem}{wait > 0 ? ` ${t('signIn.tryAgainInS', { wait })}` : ''}
                    </p>

                    <Button
                        type="submit" variant="primary" size="lg" className="w-full"
                        loading={busy} disabled={!ready || wait > 0}
                    >
                        {setup ? t('signIn.createTheAccount') : t('signIn.signIn')}
                    </Button>
                </form>
            </Glass>
        </main>
    );
}
