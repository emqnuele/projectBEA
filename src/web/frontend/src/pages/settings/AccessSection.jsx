import React, { useState } from 'react';
import { api } from '../../api';
import { signInProblem } from '../../lib/access';
import { Button } from '../../components/ui/controls';
import { Field, SecretInput, TextInput } from '../../components/ui/fields';
import { useAuth } from '../../state/AuthProvider';
import { useToast } from '../../state/ToastProvider';
import { Group } from './parts';
import { StageLink } from './StageLink';

/** The account, the session in this browser, and the link OBS uses. */
export function AccessSection() {
    const { required, hasPassword, exposed } = useAuth();

    if (!required) {
        return (
            <Group title="Sign-in is off">
                <p className="text-[12px] leading-relaxed text-dim">
                    Sign-in was switched off with <code className="font-mono">BEA_AUTH=off</code> or
                    <code className="font-mono"> server.auth</code>, so anything on this computer can
                    drive her. Set it back to <code className="font-mono">auto</code> and restart to
                    use an account.
                </p>
            </Group>
        );
    }

    return (
        <>
            {hasPassword || exposed ? <><ChangePassword /><ThisBrowser /></> : <AddPassword />}
            <Group title="The OBS browser source">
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
            setProblem('The two passwords are not the same.');
            return;
        }
        setBusy(true);
        setProblem('');
        try {
            await api.setupOwner({ code: '', username: username.trim(), password });
            toast.success('Password added', 'She asks for it from the next browser on.');
            await refresh();
        } catch (e) {
            setProblem(e.message);
        } finally {
            setBusy(false);
        }
    };

    return (
        <Group
            title="Add a password"
            description="She has none: her icon opens her for whoever uses this computer. Add one if other people use it too, or if you want to sign in from a browser yourself."
        >
            <form onSubmit={submit} className="space-y-4">
                <Field label="Username" htmlFor="new-username" help="3 to 32 letters, numbers, dots, dashes or underscores.">
                    <TextInput id="new-username" autoComplete="username" autoCapitalize="none" value={username} onChange={(e) => setUsername(e.target.value)} />
                </Field>
                <Field label="Password" htmlFor="first-password" help="At least 12 characters. A few unrelated words work well.">
                    <SecretInput id="first-password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
                </Field>
                <Field label="Repeat the password" htmlFor="first-repeat">
                    <SecretInput id="first-repeat" autoComplete="new-password" value={repeat} onChange={(e) => setRepeat(e.target.value)} />
                </Field>
                <p role="alert" className="text-[12px] empty:hidden" style={{ color: 'var(--flux-err)' }}>{problem}</p>
                <Button type="submit" size="sm" variant="primary" loading={busy} disabled={!username.trim() || !password || !repeat}>
                    Add the password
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
            setProblem('The two new passwords are not the same.');
            return;
        }
        setBusy(true);
        setProblem('');
        try {
            await api.changePassword(current, next);
            toast.success('Password changed', 'Sign in with the new one.');
            await refresh();
        } catch (e) {
            const wait = e.retryAfter ? ` Try again in ${e.retryAfter} s.` : '';
            setProblem(e.status === 403 ? 'The current password is not right.' : signInProblem(e) + wait);
        } finally {
            setBusy(false);
        }
    };

    if (managed) {
        return (
            <Group title="Account">
                <p className="text-[12px] leading-relaxed text-dim">
                    Signed in as <strong className="text-text">{username}</strong>. The account comes from the
                    environment: change it there and restart her.
                </p>
            </Group>
        );
    }

    return (
        <Group
            title="Password"
            description="Changing it signs out every browser, this one included, and replaces the OBS link."
        >
            <form onSubmit={submit} className="space-y-4">
                {/* password managers file the new password under this name */}
                <input type="text" name="username" autoComplete="username" value={username} readOnly hidden />
                <Field label="Current password" htmlFor="current-password">
                    <SecretInput
                        id="current-password" autoComplete="current-password"
                        value={current} onChange={(e) => setCurrent(e.target.value)}
                    />
                </Field>
                <Field label="New password" htmlFor="new-password" help="At least 12 characters.">
                    <SecretInput
                        id="new-password" autoComplete="new-password"
                        value={next} onChange={(e) => setNext(e.target.value)}
                    />
                </Field>
                <Field label="Repeat the new password" htmlFor="repeat-password">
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
                    Change the password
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
            toast.error('You are still signed in', e.message);
        }
    };

    return (
        <Group
            title="This browser"
            description={`Signed in as ${username}. ${lasts}`}
        >
            <Button size="sm" variant="outline" onClick={leave}>Sign out</Button>
        </Group>
    );
}
