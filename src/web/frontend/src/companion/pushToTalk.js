/**
 * Hold to talk, including the part where the hold ends before the microphone opens.
 *
 * Asking for the microphone can take as long as a person reading a permission
 * prompt. A release in that window must leave nothing recording. Pure: opening
 * the microphone is passed in and answers with something that can `stop`.
 */

// under this, whatever was captured is a tap and not a sentence
export const MIN_TAKE_BYTES = 800;

export function createPushToTalk({ open, onTake, onChange, onError }) {
    let held = false;
    let take = null;
    let opening = false;
    let status = 'idle';

    const set = (next) => {
        if (next === status) return;
        status = next;
        onChange?.(next);
    };

    return {
        get status() {
            return status;
        },

        async press() {
            if (held) return;
            held = true;
            if (opening || take) return;
            opening = true;
            set('opening');
            try {
                const opened = await open();
                if (!held) {
                    opened.discard();
                    set('idle');
                    return;
                }
                take = opened;
                set('recording');
            } catch (error) {
                held = false;
                set('idle');
                onError?.(error);
            } finally {
                opening = false;
            }
        },

        async release() {
            if (!held) return;
            held = false;
            const finished = take;
            take = null;
            if (!finished) return;
            set('idle');
            const result = await finished.stop();
            if (result && result.blob.size > MIN_TAKE_BYTES) onTake(result);
        },

        cancel() {
            held = false;
            take?.discard();
            take = null;
            set('idle');
        },
    };
}
