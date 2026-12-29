import React from 'react';
import { Skeleton } from './ui/feedback';

/** The shape of a page whose code is still arriving. */
export function PageLoading() {
    return (
        <div className="grid h-full auto-rows-min grid-cols-1 gap-2.5 md:grid-cols-6 xl:grid-cols-12" aria-busy="true">
            <Skeleton className="h-48 md:col-span-6 xl:col-span-5 xl:row-span-2 xl:h-auto" />
            <Skeleton className="h-28 md:col-span-3 xl:col-span-7" />
            <Skeleton className="h-28 md:col-span-3 xl:col-span-7" />
        </div>
    );
}
