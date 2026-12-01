/**
 * Her sentences, one after the other, and how far the listener has got.
 *
 * The engine keeps time off what this reports, so `played_ms` counts audio that
 * actually came out of this line: the silence between two sentences is not
 * played time. Pure: the clock, the output and the reporting are passed in.
 */

// room for a late timer when nothing is queued, so a first sentence never starts in the past
const START_MARGIN_S = 0.06;
// how often a line says how far it is, well inside the engine's two second patience
const REPORT_EVERY_S = 0.25;

export function createVoiceQueue({ now, schedule, report }) {
    const lines = new Map();
    const stopped = new Set();
    let queueEnd = 0;

    const playedSeconds = (line, at) => line.segments.reduce(
        (sum, segment) => sum + Math.min(segment.duration, Math.max(0, at - segment.start)), 0,
    );

    const send = (id, line, state, at) => {
        const played = playedSeconds(line, at);
        line.reportedAt = at;
        line.reportedSegments = line.segments.filter((s) => at >= s.start + s.duration).length;
        report({ type: 'playback', utterance_id: id, played_ms: Math.round(played * 1000), state });
    };

    const forget = (id) => {
        lines.delete(id);
        stopped.add(id);
        if (stopped.size > 64) stopped.delete(stopped.values().next().value);
    };

    return {
        get playing() {
            return lines.size > 0;
        },

        audio(header, samples) {
            const id = header.utterance_id;
            if (stopped.has(id)) return;
            let line = lines.get(id);
            if (!line) {
                line = { segments: [], ended: false, reportedAt: null, reportedSegments: 0 };
                lines.set(id, line);
            }
            const duration = samples.length / header.sample_rate;
            const start = Math.max(queueEnd, now() + START_MARGIN_S);
            queueEnd = start + duration;
            line.segments.push({ start, duration, handle: schedule(samples, header.sample_rate, start) });
        },

        end(id) {
            const line = lines.get(id);
            if (line) {
                line.ended = true;
                this.tick();
            } else if (!stopped.has(id)) {
                // nothing of it ever arrived here, and the engine still waits for an answer
                report({ type: 'playback', utterance_id: id, played_ms: 0, state: 'done' });
            }
        },

        stop(id, rampMs = 0) {
            const line = lines.get(id);
            if (!line) {
                report({ type: 'playback', utterance_id: id, played_ms: 0, state: 'stopped' });
                stopped.add(id);
                return;
            }
            const at = now();
            line.segments.forEach((segment) => segment.handle?.stop(rampMs / 1000));
            send(id, line, 'stopped', at);
            forget(id);
            queueEnd = Math.max(at, ...[...lines.values()].flatMap(
                (other) => other.segments.map((s) => s.start + s.duration),
            ));
        },

        /** Drops everything without a word, for a socket that is already gone. */
        clear() {
            for (const [id, line] of lines) {
                line.segments.forEach((segment) => segment.handle?.stop(0));
                forget(id);
            }
            queueEnd = 0;
        },

        tick() {
            const at = now();
            for (const [id, line] of lines) {
                const first = line.segments[0];
                if (!first || at < first.start) continue;
                const last = line.segments[line.segments.length - 1];
                if (line.ended && at >= last.start + last.duration) {
                    send(id, line, 'done', at);
                    forget(id);
                    continue;
                }
                const crossed = line.segments.filter((s) => at >= s.start + s.duration).length;
                if (line.reportedAt === null || crossed > line.reportedSegments
                    || at - line.reportedAt >= REPORT_EVERY_S) {
                    // a line that has run dry and is waiting for more has nothing new to say
                    if (line.reportedAt !== null && at >= last.start + last.duration
                        && crossed === line.reportedSegments) continue;
                    send(id, line, 'playing', at);
                }
            }
        },
    };
}
