import React, { useEffect, useRef } from 'react';
import { cn } from '../../lib/cn';

const FADE = 36;

/**
 * Tabs that may not all fit: they scroll sideways, the end with more in it fades, and
 * the current one is always brought into view.
 */
export function ScrollRow({ current, className, children, ...props }) {
    const ref = useRef(null);

    useEffect(() => {
        const row = ref.current;
        const mark = () => {
            const left = row.scrollLeft;
            const right = row.scrollWidth - row.clientWidth - left;
            // as wide as what is hidden, so the fade grows out of nothing
            row.style.setProperty('--fade-start', `${Math.min(FADE, Math.max(0, left))}px`);
            row.style.setProperty('--fade-end', `${Math.min(FADE, Math.max(0, right))}px`);
        };
        mark();
        row.addEventListener('scroll', mark, { passive: true });
        const observer = new ResizeObserver(mark);
        observer.observe(row);
        for (const child of row.children) observer.observe(child);
        return () => {
            row.removeEventListener('scroll', mark);
            observer.disconnect();
        };
    }, []);

    useEffect(() => {
        const row = ref.current;
        const tab = row.querySelector('[aria-current="page"]');
        // by hand: scrollIntoView would move the page around it too
        if (tab) row.scrollTo({ left: tab.offsetLeft - (row.clientWidth - tab.offsetWidth) / 2 });
    }, [current]);

    return <nav ref={ref} className={cn('scroll-row relative', className)} {...props}>{children}</nav>;
}
