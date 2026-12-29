import React from 'react';
import { Check } from 'lucide-react';
import { cn } from '../../lib/cn';

/**
 * One of a few things to choose between, each saying what it costs.
 *
 * The name never breaks and the tag beside it goes to its own line when there is no
 * room for both, in whatever language; the tick always has its place, so choosing a
 * card moves nothing in it.
 */
export function OptionCard({ name, tag, note, foot, chosen, onChoose, className, ...props }) {
    return (
        <button
            type="button"
            onClick={onChoose}
            className={cn(
                // a button centres its content by default: with one note a line longer
                // than its neighbours, every name sat lower
                'relative flex h-full flex-col items-stretch justify-start rounded-b2 border p-3.5 text-left',
                'transition-[background-color,border-color,box-shadow,transform] duration-150 ease-out active:scale-[0.99] active:duration-75',
                chosen
                    ? 'border-[color-mix(in_srgb,var(--vital)_55%,transparent)] bg-vital-soft'
                    : 'border-line bg-fill hover:border-line-strong hover:bg-fill-2',
                className,
            )}
            {...props}
        >
            <span className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 pr-7">
                <span className="text-[14px] font-semibold text-text">{name}</span>
                {tag && <span className="whitespace-nowrap text-[12px] text-dim">{tag}</span>}
            </span>
            {note && <span className="mt-1 block text-[12px] leading-snug text-dim">{note}</span>}
            {foot && <span className="mt-auto block pt-2 text-[12px] leading-snug text-faint">{foot}</span>}
            <span
                aria-hidden="true"
                className={cn(
                    'absolute right-3 top-3.5 grid h-5 w-5 place-items-center rounded-full transition-[opacity,transform] duration-150',
                    chosen ? 'opacity-100' : 'scale-75 opacity-0',
                )}
                style={{ background: 'var(--vital)', color: 'var(--bg)' }}
            >
                <Check size={12} strokeWidth={3} />
            </span>
        </button>
    );
}
