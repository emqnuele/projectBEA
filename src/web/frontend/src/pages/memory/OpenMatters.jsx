import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Check, Lock, MessageCircleQuestion } from 'lucide-react';
import { api } from '../../api';
import { dayAndTime } from '../../lib/format';
import { fromNow } from '../../lib/memory';
import { useToast } from '../../state/ToastProvider';
import { Button } from '../../components/ui/controls';
import { Badge } from '../../components/ui/feedback';
import { Panel } from './parts';

/** What is still open between her and people. She opens and settles these herself; here they can be closed. */
export default function OpenMatters() {
    const [matters, setMatters] = useState(null);
    const [closing, setClosing] = useState(null);
    const toast = useToast();

    const load = useCallback(() => api.matters().then(setMatters)
        .catch((e) => toast.error('Could not read what is still open', e.message)), [toast]);
    useEffect(() => { load(); }, [load]);

    const close = async (id) => {
        setClosing(id);
        try {
            setMatters(await api.closeMatter(id));
        } catch (e) {
            toast.error('Could not close it', e.message);
            load();
        } finally {
            setClosing(null);
        }
    };

    return (
        <Panel
            icon={MessageCircleQuestion}
            tone="var(--cognition)"
            title="Still open with people"
            hint="Promises, debts and questions left hanging, one per person. She lets one go after two weeks with no news. Closing it here leaves no memory of how it ended."
            count={matters?.length}
            bodyClassName="space-y-1"
        >
            {matters?.length === 0 && <p className="py-4 text-center text-[12px] text-faint">Nothing left hanging.</p>}
            {matters?.map((matter) => (
                <div key={matter.id} className="flex items-start gap-3 rounded-b2 px-2.5 py-2 hover:bg-fill">
                    <div className="min-w-0 flex-1">
                        <p className="text-[12.5px] leading-snug text-text">{matter.what}</p>
                        <p className="mt-1 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[10.5px] text-faint">
                            <Link to={`/dashboard/memory/people/${encodeURIComponent(matter.person_id)}`} className="underline-offset-2 hover:text-text hover:underline">
                                with {matter.person}
                            </Link>
                            <span title={dayAndTime(matter.opened_at)}>opened {fromNow(matter.opened_at)}</span>
                            {matter.private && (
                                <span title="Said to her in private: she only brings it up alone with them">
                                    <Badge color="var(--cognition)"><Lock size={9} /> private</Badge>
                                </span>
                            )}
                        </p>
                    </div>
                    <Button size="sm" variant="outline" onClick={() => close(matter.id)} loading={closing === matter.id}>
                        <Check size={12} /> Close
                    </Button>
                </div>
            ))}
        </Panel>
    );
}
