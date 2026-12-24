import React, { useEffect, useRef } from 'react';
import { ExternalLink } from 'lucide-react';
import { t } from '../../i18n/index.js';

/** One thing to do in a numbered list of them. */
export function Step({ n, children }) {
    return (
        <li className="flex items-start gap-3">
            <span aria-hidden="true" className="mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full border border-line-strong text-[12px] font-semibold text-dim">{n}</span>
            <div className="min-w-0 flex-1 self-center">{children}</div>
        </li>
    );
}

/** What went wrong, announced, with the service's own words folded away. */
export function Problem({ children, detail }) {
    const said = React.Children.toArray(children).some((child) => child !== '');
    const box = useRef(null);
    // on a small screen it lands under the fold, where a key seems to do nothing
    useEffect(() => {
        if (said) box.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }, [said]);
    return (
        <div role="alert" ref={box}>
            {said && (
                <div className="mt-4 rounded-b2 border p-3.5 text-[14px] leading-snug text-text"
                    style={{ borderColor: 'color-mix(in srgb, var(--flux-err) 40%, transparent)', background: 'color-mix(in srgb, var(--flux-err) 9%, transparent)' }}>
                    {children}
                    {detail && (
                        <details className="mt-1.5 text-[12px] text-dim">
                            <summary className="cursor-pointer">{t('steps.theirExactWords')}</summary>
                            <p className="mt-1 break-words font-mono text-[11px]">{detail}</p>
                        </details>
                    )}
                </div>
            )}
        </div>
    );
}

/** The step that happens on somebody else's site, in a tab of its own. */
export function OpenSite({ href, children }) {
    return (
        <a
            href={href} target="_blank" rel="noreferrer"
            className="inline-flex items-center gap-2 rounded-b2 border border-line-strong bg-fill-2 px-3.5 py-2 text-[14px] font-semibold text-text hover:bg-fill-3"
        >
            {children} <ExternalLink size={14} aria-hidden="true" />
        </a>
    );
}
