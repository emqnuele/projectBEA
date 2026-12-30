import React, { useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import {
    AlertTriangle, ArrowDownToLine, Check, CheckCircle2, Minus, RefreshCw, RotateCw, X,
} from 'lucide-react';
import { cn } from '../../lib/cn';
import { useUpdate } from '../../state/UpdateProvider';
import { usePower } from '../../state/power';
import { useAuth } from '../../state/AuthProvider';
import { useToast } from '../../state/ToastProvider';
import { Glass } from '../glass/Glass';
import { Button } from '../ui/controls';
import { SecretInput } from '../ui/fields';
import { Badge, Spinner } from '../ui/feedback';
import { PromptReview, ReviewList } from './PromptReview';
import { SETTLE } from '../../lib/springs';
import { checkState, dockerUpdate } from '../../lib/update';
import { CopyField } from '../../pages/settings/parts';
import { locale, t } from '../../i18n/index.js';
import { Rich } from '../../i18n/Rich';

const STEP_ICON = {
    pending: { icon: Minus, colour: 'var(--text-faint)' },
    running: { icon: null, colour: 'var(--flux-think)' },
    done: { icon: Check, colour: 'var(--flux-act)' },
    skipped: { icon: Minus, colour: 'var(--text-faint)' },
    failed: { icon: X, colour: 'var(--flux-err)' },
};

const PROMPT_TONE = {
    merged: 'var(--flux-act)',
    kept: 'var(--flux-act)',
    untouched: 'var(--text-faint)',
    conflict: 'var(--flux-think)',
    removed: 'var(--flux-think)',
};

/**
 * The one screen that answers "am I behind, and what happens if I click".
 *
 * It is a small state machine — current, available, running, finished — and the
 * reason each state gets its own body rather than a shared one with flags is
 * that they are answering different questions. A changelog is useless while the
 * thing is installing, and a progress bar is noise once it is done.
 */
export function UpdatePanel() {
    const { status, run, report, available, running, checking, reviews, refresh, start, resolve }
        = useUpdate();
    const toast = useToast();
    const [reviewing, setReviewing] = useState(null);

    const { exposed } = useAuth();
    const [password, setPassword] = useState('');

    const finished = run?.state === 'done' && report;
    const needsPassword = Boolean(status?.needs_password);
    // exposed to the network without the machine allowing it, nothing here may change code
    const locked = exposed && !needsPassword;
    const docker = dockerUpdate(status);
    const state = checkState(status, checking);
    const offering = available && !docker && !running && !finished;

    const install = async (event) => {
        event?.preventDefault();
        try {
            await start(password);
            setPassword('');
        } catch (e) {
            toast.error(t('updatePanel.theUpdateCouldNotStart'), e.message);
        }
    };

    return (
        <Glass quiet className="rounded-b3 p-5">
            <header className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                    <p className="eyebrow text-faint">{t('updatePanel.version')}</p>
                    <h2 className="font-display text-2xl font-bold leading-tight text-text">
                        {status?.version || '—'}
                    </h2>
                    <p className="mt-1 font-mono text-[12px] text-faint">
                        {docker ? t('updatePanel.runningInDocker') : status?.current ? t('updatePanel.commit', { current: status.current }) : state === 'unsupported' ? t('updatePanel.notAGitCheckout') : ''}
                    </p>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                    {(status?.supported || state === 'failed') && !running && (
                        <Button variant="ghost" size="sm" onClick={() => refresh(true)} loading={checking}>
                            <RefreshCw size={13} /> {t('updatePanel.checkAgain')}
                        </Button>
                    )}
                    {offering && status.can_apply && !needsPassword && (
                        <Button variant="primary" size="sm" onClick={install}>
                            <ArrowDownToLine size={13} /> {t('updatePanel.installUpdate')}
                        </Button>
                    )}
                </div>
            </header>

            <div className="mt-5">
                <AnimatePresence mode="wait">
                    {running || finished ? (
                        <Fade key="run"><RunBody run={run} report={report} /></Fade>
                    ) : docker ? (
                        <Fade key="docker"><InDocker {...docker} offer={status.available && !status.busy} /></Fade>
                    ) : state === 'checking' ? (
                        <Fade key="checking"><Checking /></Fade>
                    ) : state === 'failed' ? (
                        <Fade key="failed"><CheckFailed reason={status?.reason} /></Fade>
                    ) : state === 'unsupported' ? (
                        <Fade key="unsupported"><Unsupported reason={status?.reason} /></Fade>
                    ) : available ? (
                        <Fade key="available"><WhatIsNew status={status} /></Fade>
                    ) : (
                        <Fade key="current"><UpToDate checkedAt={status?.checked_at} /></Fade>
                    )}
                </AnimatePresence>
            </div>

            {offering && !status.can_apply && (
                <p className="mt-4 text-[12px] leading-relaxed text-dim">
                    <Rich id="updatePanel.updatingFromTheDashboardIs" tags={{ code: (text) => <code className="font-mono text-text">{text}</code> }} />
                </p>
            )}
            {offering && status.can_apply && needsPassword && (
                <form onSubmit={install} className="mt-4 flex flex-wrap items-center gap-2">
                    <div className="min-w-0 flex-1 sm:max-w-xs">
                        <SecretInput
                            aria-label={t('updatePanel.yourPassword')} placeholder={t('updatePanel.yourPasswordToInstallIt')}
                            autoComplete="current-password"
                            value={password} onChange={(e) => setPassword(e.target.value)}
                        />
                    </div>
                    <Button type="submit" variant="primary" size="sm" disabled={!password}>
                        <ArrowDownToLine size={13} /> {t('updatePanel.installUpdate')}
                    </Button>
                </form>
            )}

            {reviews.length > 0 && (
                <section className="mt-6 border-t border-line pt-5">
                    <h3 className="font-display text-[13px] font-semibold text-text">
                        {t('updatePanel.promptsKept', { count: reviews.length })}
                    </h3>
                    <p className="mt-1 text-[12px] leading-relaxed text-dim">
                        {t('updatePanel.anUpdateChangedTheSame')}
                    </p>
                    <ReviewList reviews={reviews} onOpen={setReviewing} />
                </section>
            )}

            <PromptReview
                name={reviewing}
                open={Boolean(reviewing)}
                onClose={() => setReviewing(null)}
                needsPassword={needsPassword}
                locked={locked}
                onResolve={async (name, choice, confirmation) => {
                    await resolve(name, choice, confirmation);
                    toast.success(
                        choice === 'mine' ? t('updatePanel.yourVersionStays') : t('updatePanel.theNewVersionIsIn'),
                        name,
                    );
                }}
            />
        </Glass>
    );
}

function Fade({ children }) {
    return (
        <motion.div
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.18, ease: [0.16, 1, 0.3, 1] }}
        >
            {children}
        </motion.div>
    );
}

function UpToDate({ checkedAt }) {
    return (
        <div className="flex items-center gap-3">
            <span
                className="grid h-9 w-9 shrink-0 place-items-center rounded-b2"
                style={{ background: 'color-mix(in srgb, var(--flux-act) 14%, transparent)', color: 'var(--flux-act)' }}
            >
                <CheckCircle2 size={17} />
            </span>
            <div className="min-w-0">
                <p className="text-[13px] font-semibold text-text">{t('updatePanel.sheIsUpToDate')}</p>
                <p className="text-[12px] text-faint">
                    {checkedAt ? t('updatePanel.checked', { value: new Date(checkedAt * 1000).toLocaleTimeString(locale()) }) : t('updatePanel.neverChecked')}
                </p>
            </div>
        </div>
    );
}

function Checking() {
    return (
        <div className="flex items-center gap-3" role="status">
            <span
                className="grid h-9 w-9 shrink-0 place-items-center rounded-b2"
                style={{ background: 'var(--fill-2)', color: 'var(--text-faint)' }}
            >
                <Spinner size={16} />
            </span>
            <p className="text-[13px] font-semibold text-text">{t('updatePanel.lookingForANewVersion')}</p>
        </div>
    );
}

function CheckFailed({ reason }) {
    return <Warning title={t('update.couldNotLookForA')} detail={reason} />;
}

function Unsupported({ reason }) {
    return (
        <Warning
            title={t('updatePanel.thisInstallCannotUpdateItself')}
            detail={reason || t('updatePanel.updatingFromHereIsNot')}
        />
    );
}

function Warning({ title, detail }) {
    return (
        <div className="flex items-start gap-3">
            <span
                className="mt-0.5 grid h-9 w-9 shrink-0 place-items-center rounded-b2"
                style={{ background: 'var(--fill-2)', color: 'var(--text-faint)' }}
            >
                <AlertTriangle size={16} />
            </span>
            <div className="min-w-0">
                <p className="text-[13px] font-semibold text-text">{title}</p>
                {detail && <p className="mt-0.5 text-[12px] leading-relaxed text-dim">{detail}</p>}
            </div>
        </div>
    );
}

/** Nothing in the container can update her: the page says what is out and what to type on the host. */
function InDocker({ title, detail, command, offer }) {
    return (
        <div>
            <p className="text-[13px] font-semibold text-text">{title}</p>
            {detail && <p className="mt-1 text-[12px] leading-relaxed text-dim">{detail}</p>}
            {offer && <div className="mt-3"><CopyField value={command} /></div>}
        </div>
    );
}

function WhatIsNew({ status }) {
    return (
        <div>
            <Badge color="var(--vital)" dot>{t('updatePanel.aNewVersionIsReady')}</Badge>

            <p className="mt-3 text-[12px] leading-relaxed text-dim">
                {t('updatePanel.itTakesAMinuteOr')}
            </p>

            <details className="mt-3 text-[12px] text-dim">
                <summary className="cursor-pointer">
                    {t('updatePanel.whatChanged', { count: status.behind, latest: status.latest })}
                </summary>
            <ul className="mt-2 max-h-56 space-y-1 overflow-y-auto pr-1">
                {status.commits.map((commit) => (
                    <li key={commit.sha} className="flex gap-2.5 text-[12px] leading-relaxed">
                        <span className="shrink-0 font-mono text-[12px] text-faint">{commit.sha}</span>
                        <span className="min-w-0 flex-1 text-dim">{commit.subject}</span>
                    </li>
                ))}
            </ul>
            </details>
        </div>
    );
}

function RunBody({ run, report }) {
    const steps = run?.steps || [];
    const settled = steps.filter((s) => ['done', 'skipped', 'failed'].includes(s.status)).length;
    const progress = steps.length ? settled / steps.length : 0;
    const failedSteps = steps.filter((s) => s.status === 'failed');

    return (
        <div>
            <div className="h-[3px] overflow-hidden rounded-full bg-fill-2">
                <motion.div
                    className="h-full rounded-full"
                    style={{ background: 'var(--vital)' }}
                    animate={{ width: `${Math.round(progress * 100)}%` }}
                    transition={SETTLE}
                />
            </div>

            <ol className="mt-4 space-y-2">
                {steps.map((step) => <StepRow key={step.id} step={step} />)}
            </ol>

            {report && (
                <div className="mt-5 border-t border-line pt-4">
                    <p className={cn('text-[13px] font-semibold',
                        report.ok ? 'text-text' : 'text-[color:var(--flux-err)]')}>
                        {report.headline}
                    </p>
                    {report.detail && (
                        <p className="mt-1 text-[12px] leading-relaxed text-dim">{report.detail}</p>
                    )}

                    {report.blocked_paths?.length > 0 && (
                        <ul className="mt-2 space-y-0.5">
                            {report.blocked_paths.map((path) => (
                                <li key={path} className="font-mono text-[12px] text-faint">{path}</li>
                            ))}
                        </ul>
                    )}

                    {report.prompts?.length > 0 && (
                        <ul className="mt-3 space-y-1.5">
                            {report.prompts.map((prompt) => (
                                <li key={prompt.path} className="flex items-baseline gap-2 text-[12px]">
                                    <span
                                        className="h-1.5 w-1.5 shrink-0 translate-y-[-1px] rounded-full"
                                        style={{ background: PROMPT_TONE[prompt.state] || 'var(--text-faint)' }}
                                    />
                                    <span className="font-mono text-[12px] font-semibold text-text">{prompt.name}</span>
                                    <span className="min-w-0 flex-1 text-faint">{prompt.detail}</span>
                                </li>
                            ))}
                        </ul>
                    )}

                    {failedSteps.length > 0 && (
                        <p className="mt-3 text-[12px] leading-relaxed"
                           style={{ color: 'var(--flux-think)' }}>
                            {t('updatePanel.sheIsOnTheNew')}
                            {' '}{failedSteps.map((s) => s.detail).join(' ')}
                        </p>
                    )}

                    {report.backup && (
                        <p className="mt-3 font-mono text-[12px] text-faint">
                            {t('updatePanel.backupDataBackups', { backup: report.backup })}
                        </p>
                    )}

                    {report.restart_required && <RestartNotice dependencies={report.dependencies_on_restart} />}
                </div>
            )}
        </div>
    );
}

function StepRow({ step }) {
    const tone = STEP_ICON[step.status] || STEP_ICON.pending;
    const Icon = tone.icon;

    return (
        <li className="flex items-start gap-2.5">
            <span className="mt-[1px] grid h-4 w-4 shrink-0 place-items-center" style={{ color: tone.colour }}>
                {step.status === 'running' ? <Spinner size={12} /> : Icon && <Icon size={13} strokeWidth={2.6} />}
            </span>
            <span className="min-w-0 flex-1">
                <span className={cn('text-[12.5px] font-medium',
                    step.status === 'pending' ? 'text-faint' : 'text-text')}>
                    {step.label}
                </span>
                {step.detail && (
                    <span className="ml-2 text-[12px] text-faint">{step.detail}</span>
                )}
            </span>
        </li>
    );
}

/** She keeps running the code she was started with until somebody restarts her. */
function RestartNotice({ dependencies }) {
    const { canRestart, busy, restart } = usePower();
    return (
        <div
            className="mt-4 flex items-start gap-2.5 rounded-b2 border px-3 py-2.5"
            style={{
                borderColor: 'color-mix(in srgb, var(--vital) 34%, transparent)',
                background: 'var(--vital-soft)',
            }}
        >
            <RotateCw size={14} className="mt-0.5 shrink-0" style={{ color: 'var(--vital)' }} />
            <div className="min-w-0 flex-1 text-[12px] leading-relaxed text-dim">
                <p>
                    {busy === 'restart' ? t('updatePanel.sheIsComingBackThis')
                        : t('updatePanel.theNewVersionIsReady')}
                </p>
                {!canRestart && (
                    <p>
                        <Rich id={dependencies ? 'updatePanel.closeHerAndStartHerWithPackages' : 'updatePanel.closeHerAndStartHer'} tags={{ code: (text) => <code className="font-mono text-text">{text}</code> }} />
                    </p>
                )}
                {canRestart && (
                    <Button size="sm" variant="primary" className="mt-2" loading={busy === 'restart'} onClick={restart}>
                        {t('updatePanel.restartHerNow')}
                    </Button>
                )}
            </div>
        </div>
    );
}
