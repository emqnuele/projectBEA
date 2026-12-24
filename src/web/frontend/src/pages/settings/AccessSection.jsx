import React, { useState } from 'react';
import { api } from '../../api';
import { signInProblem } from '../../lib/access';
import { Button } from '../../components/ui/controls';
import { Field, SecretInput, TextInput } from '../../components/ui/fields';
import { useAuth } from '../../state/AuthProvider';
import { useToast } from '../../state/ToastProvider';
import { Group } from './parts';
import { StageLink } from './StageLink';
import { t } from '../../i18n/index.js';
import { Rich } from '../../i18n/Rich';

/** The account, the session in this browser, and the link OBS uses. */
export function AccessSection() {
    const { required, hasPassword, exposed } = useAuth();

    if (!required) {
        return (
            <Group title={t('settingsAccess.signInIsOff')}>
                <p className="text-[12px] leading-relaxed text-dim">
                    <Rich id="settingsAccess.signInWasSwitchedOff" tags={{ code: (text) => <code className="font-mono">{text}</code> }} />
                </p>
            </Group>
        );
    }

    return (
        <>
            {hasPassword || exposed ? <><ChangePassword /><ThisBrowser /></> : <AddPassword />}
            <Group title={t('settingsAccess.theObsBrowserSource')}>
                <StageLink />
            </Group>
        </>
    );
}

/** She was opened from her icon, which is enough on a computer nobody else uses. */
function AddPassword() {
    const { refresh } = useAuth();
    const toast = useToast();
    const [username, setUsername] = useState('');
    const [password, setPassword] = useState('');
    const [repeat, setRepeat] = useState('');
    const [problem, setProblem] = useState('');
    const [busy, setBusy] = useState(false);

    const submit = async (event) => {
        event.preventDefault();
        if (password !== repeat) {
            setProblem(t('settingsAccess.theTwoPasswordsAreNot'));
            return;
        }
        setBusy(true);
        setProblem('');
        try {
            await api.setupOwner({ code: '', username: username.trim(), password });
            toast.success(t('settingsAccess.passwordAdded'), t('settingsAccess.sheAsksForItFrom'));
            await refresh();
        } catch (e) {
            setProblem(e.message);
        } finally {
            setBusy(false);
        }
    };

    return (
        <Group
            title={t('settingsAccess.addAPassword')}
            description={t('settingsAccess.sheHasNoneHerIcon')}
        >
            <form onSubmit={submit} className="space-y-4">
                <Field label={t('settingsAccess.username')} htmlFor="new-username" help={t('settingsAccess.n3To32LettersNumbers')}>
                    <TextInput id="new-username" autoComplete="username" autoCapitalize="none" value={username} onChange={(e) => setUsername(e.target.value)} />
                </Field>
                <Field label={t('common.password')} htmlFor="first-password" help={t('settingsAccess.atLeast12CharactersA')}>
                    <SecretInput id="first-password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
                </Field>
                <Field label={t('settingsAccess.repeatThePassword')} htmlFor="first-repeat">
                    <SecretInput id="first-repeat" autoComplete="new-password" value={repeat} onChange={(e) => setRepeat(e.target.value)} />
                </Field>
                <p role="alert" className="text-[12px] empty:hidden" style={{ color: 'var(--flux-err)' }}>{problem}</p>
                <Button type="submit" size="sm" variant="primary" loading={busy} disabled={!username.trim() || !password || !repeat}>
                    {t('settingsAccess.addThePassword')}
                </Button>
            </form>
        </Group>
    );
}

function ChangePassword() {
    const { refresh, username, managed } = useAuth();
    const toast = useToast();
    const [current, setCurrent] = useState('');
    const [next, setNext] = useState('');
    const [repeat, setRepeat] = useState('');
    const [problem, setProblem] = useState('');
    const [busy, setBusy] = useState(false);

    const submit = async (event) => {
        event.preventDefault();
        if (next !== repeat) {
            setProblem(t('settingsAccess.theTwoNewPasswordsAre'));
            return;
        }
        setBusy(true);
        setProblem('');
        try {
            await api.changePassword(current, next);
            toast.success(t('settingsAccess.passwordChanged'), t('settingsAccess.signInWithTheNew'));
            await refresh();
        } catch (e) {
            const wait = e.retryAfter ? ` ${t('settingsAccess.tryAgainInS', { retryAfter: e.retryAfter })}` : '';
            setProblem(e.status === 403 ? t('settingsAccess.theCurrentPasswordIsNot') : signInProblem(e) + wait);
        } finally {
            setBusy(false);
        }
    };

    if (managed) {
        return (
            <Group title={t('settingsAccess.account')}>
                <p className="text-[12px] leading-relaxed text-dim">
                    <Rich id="settingsAccess.signedInAsTheAccount" values={{ username }} tags={{ b: (text) => <strong className="text-text">{text}</strong> }} />
                </p>
            </Group>
        );
    }

    return (
        <Group
            title={t('common.password')}
            description={t('settingsAccess.changingItSignsOutEvery')}
        >
            <form onSubmit={submit} className="space-y-4">
                {/* password managers file the new password under this name */}
                <input type="text" name="username" autoComplete="username" value={username} readOnly hidden />
                <Field label={t('settingsAccess.currentPassword')} htmlFor="current-password">
                    <SecretInput
                        id="current-password" autoComplete="current-password"
                        value={current} onChange={(e) => setCurrent(e.target.value)}
                    />
                </Field>
                <Field label={t('settingsAccess.newPassword')} htmlFor="new-password" help={t('settingsAccess.atLeast12Characters')}>
                    <SecretInput
                        id="new-password" autoComplete="new-password"
                        value={next} onChange={(e) => setNext(e.target.value)}
                    />
                </Field>
                <Field label={t('settingsAccess.repeatTheNewPassword')} htmlFor="repeat-password">
                    <SecretInput
                        id="repeat-password" autoComplete="new-password"
                        value={repeat} onChange={(e) => setRepeat(e.target.value)}
                    />
                </Field>
                <p role="alert" className="text-[12px] empty:hidden" style={{ color: 'var(--flux-err)' }}>
                    {problem}
                </p>
                <Button
                    type="submit" size="sm" variant="primary" loading={busy}
                    disabled={!current || !next || !repeat}
                >
                    {t('settingsAccess.changeThePassword')}
                </Button>
            </form>
        </Group>
    );
}

function ThisBrowser() {
    const { signOut, username, lasts } = useAuth();
    const toast = useToast();

    const leave = async () => {
        try {
            await signOut();
        } catch (e) {
            toast.error(t('settingsAccess.youAreStillSignedIn'), e.message);
        }
    };

    return (
        <Group
            title={t('settingsAccess.thisBrowser')}
            description={t('settingsAccess.signedInAs', { username, lasts })}
        >
            <Button size="sm" variant="outline" onClick={leave}>{t('settingsAccess.signOut')}</Button>
        </Group>
    );
}
