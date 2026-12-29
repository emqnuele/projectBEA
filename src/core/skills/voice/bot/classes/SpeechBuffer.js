/**
 * One person's turn, gathered out of the pieces discord delivers it in.
 *
 * Discord does not hand over an utterance. It opens a stream when a client
 * starts transmitting and closes it a moment after the client stops, and a
 * client stops whenever the speaker takes a breath. Every pause inside a
 * sentence used to end a stream, and each fragment went off to be transcribed
 * on its own — so "wait, no, I meant the other one" reached her as three
 * separate things somebody said, and she answered the first before hearing the
 * rest of it.
 *
 * So a turn is not a stream. A turn is held here until the person has actually
 * stopped for long enough to have finished, whatever discord did with the
 * socket in the meantime, and only then goes anywhere.
 *
 * The other thing this owns is what to do about somebody talking over her,
 * and that is a question about the two of them rather than about either one:
 * how long they have been talking *while she was*. Counting how long they have
 * been talking at all is what cut her off the instant she answered anybody
 * already mid-sentence, which in a call is simply what answering looks like.
 *
 * Pure: audio and a clock in, decisions out. It holds a buffer, it does not
 * hold a socket.
 */

const { createVoiceActivity, FRAME_MS, HANGOVER_MS } = require('./VoiceActivity');
const { BYTES_PER_MS, createDownsampler } = require('./Pcm');

// under this much actual voice a turn is a cough, a chair, a click: not words
const MIN_SPEECH_MS = 250;

/**
 * How much of the run-up to somebody talking is kept in front of their turn.
 *
 * Every packet used to be appended, from whenever the last turn was sent, and
 * the buffer was only ever emptied by sending one. So a turn arrived carrying
 * however long the room had been transmitting before anybody opened their
 * mouth — half a minute of it, in a room the gate never stopped listening to —
 * and two sentences a quarter of a minute apart reached her as one.
 *
 * The onset is sixty milliseconds long and a hard consonant lives inside it,
 * so the run-up is worth keeping. The rest of the room is not.
 */
const PREROLL_MS = 400;

/**
 * How long a turn can run before it is cut and sent as it stands. Somebody who
 * talks for a minute straight should reach her in pieces rather than as a
 * minute of silence followed by a minute of audio — and nothing that grows
 * with how long a person feels like talking should be unbounded in memory.
 */
const MAX_TURN_MS = 30000;

/**
 * How long without a packet before it is a gap in what somebody sends, rather
 * than the next packet still on its way.
 *
 * While somebody transmits, a packet lands every twenty milliseconds, and the
 * sweep lands between two of them whenever it likes. Every one of those used
 * to count as a silence heard with her not speaking: it zeroed the count of
 * how long they had been talking over her — so she was never ducked and never
 * stopped, however long they went on — reset a voice halfway through its
 * onset, and ran the clock ahead of the audio.
 */
const GAP_MS = 3 * FRAME_MS;

/**
 * How far into a silence what was said since the last one is handed over, to
 * be transcribed while the hangover is still deciding whether they are done.
 *
 * The hangover is the only way to tell a breath from the end of a turn, and
 * it is a wait nobody can see through: half a second, every turn, before the
 * transcriber is even asked. The decision does not have to move for the work
 * to start sooner. The words before a silence are the same words whether the
 * silence turns out to be a breath or the end, so each stretch between two
 * silences goes out as a piece of the turn while it is being decided, and the
 * pieces are joined once it is. Zero is off: nothing leaves before the turn is
 * over.
 */
const EARLY_MS = 60;

/**
 * How long a silence has to be, and how much has to have been said before it,
 * for the turn to be cut there.
 *
 * Going out early and being cut are two things. Between two words of the same
 * breath there are silences of a tenth of a second and more, and a transcriber
 * given what is on either side of one hears two halves of a sentence instead of
 * a sentence: real speech cut at every 150 ms pause came back with twice the
 * wrong words, at every 100 ms with five times as many. A long pause costs less,
 * and less again when neither side of it is a scrap of a few words. So a piece
 * taken back before that is not a piece: its audio goes out again, whole, with
 * what follows it (docs/performance.md#voice-turn has the numbers).
 */
const CUT_MS = 300;
const SHORT_MS = 3000;

/**
 * How much speech may go out again at every short pause. Past this the turn is
 * cut at the next one, whatever its length: a minute without a breath would
 * otherwise be transcribed from its first word every time.
 */
const LONG_MS = 10000;

// what a sweep between two packets has to say about it: nothing
const NOTHING = Object.freeze({ duck: false, interrupt: false, released: false, ended: false });

function createSpeechBuffer(options = {}) {
    const {
        duckMs = 400,
        interruptMs = 4000,
        minSpeechMs = MIN_SPEECH_MS,
        maxTurnMs = MAX_TURN_MS,
        hangoverMs = HANGOVER_MS,
        earlyMs = 0,
        cutMs: cutAfterMs = CUT_MS,
        shortMs = SHORT_MS,
        longMs = LONG_MS,
    } = options;

    const activity = createVoiceActivity({ hangoverMs });
    // one per speaker, because the filter in front of it carries the tail of
    // the last packet into the next one
    const downsample = createDownsampler();

    // what belongs to this turn, and is gone once it has been sent
    let chunks = [];
    let heldMs = 0;
    let voicedMs = 0;

    // and the last moments before it, kept rolling so that the start of a word
    // is not the first thing thrown away
    let preroll = [];
    let prerollMs = 0;

    // what belongs to this unbroken run of talking, which is usually the same
    // thing — except when somebody talks for so long that the turn is cut and
    // sent while they are still going. Re-ducking her at every cut, or telling
    // the brain twice that it was interrupted, is what keeping these together
    // would buy.
    let ducking = false;
    let pressed = false;
    let interrupted = false;
    let overheard = false;
    let started = false;
    let startedAt = null;

    // how long they have been talking *over her*, which is not how long they
    // have been talking. See `act`.
    let overlapMs = 0;

    let lastAt = null;
    // how much of the silence since the last packet the detector already has
    let counted = 0;
    // when a frame of theirs last held a voice: where the wait for her starts
    let lastVoiceAt = null;
    // where the next piece of the turn starts, and how much voice came before it
    let cutAt = 0;
    let cutMs = 0;
    let cutVoicedMs = 0;
    // a piece is out and nothing has been said since: the turn may end on it.
    // Where it ends, which becomes the cut only if the pause turns out to be long
    let pieceOut = null;

    function clearTurn() {
        chunks = [];
        heldMs = 0;
        voicedMs = 0;
        cutAt = 0;
        cutMs = 0;
        cutVoicedMs = 0;
        pieceOut = null;
    }

    // the last piece stands: what comes next starts after it
    function cutHere() {
        cutAt = pieceOut.at;
        cutMs = pieceOut.ms;
        cutVoicedMs = pieceOut.voicedMs;
        pieceOut = null;
    }

    // what a turn sent in pieces still has to send, once it is over
    function rest() {
        if (cutAt === 0) return { pieces: false };
        const covered = voicedMs - cutVoicedMs < minSpeechMs;
        return {
            pieces: true,
            covered,
            rest: covered ? null : {
                pcm: Buffer.concat(chunks.slice(cutAt)), ms: Math.round(heldMs - cutMs),
                voicedMs: voicedMs - cutVoicedMs, lastVoiceAt,
            },
        };
    }

    function clearPreroll() {
        preroll = [];
        prerollMs = 0;
    }

    function clearRun() {
        ducking = false;
        pressed = false;
        interrupted = false;
        overheard = false;
        started = false;
        startedAt = null;
        overlapMs = 0;
    }

    /**
     * Turns one answer from the detector into what the call should do about it.
     * `duck` and `interrupt` fire once each per turn; `released` says this
     * person has stopped leaning on her, which is not the same as her being
     * free to come back up — somebody else may still be talking. `patience`
     * stretches how long talking over her takes to stop her.
     */
    function act(frame, beaSpeaking, patience) {
        const report = { duck: false, interrupt: false, released: false, ended: false };

        if (frame.started && !started) {
            started = true;
            // read now, not when the stream opened: she may have started or
            // stopped talking in between, and acting on the stale answer is how
            // a reply to her gets filed as something merely overheard
            overheard = Boolean(beaSpeaking);
        }

        if (beaSpeaking && frame.speaking) {
            // seconds of somebody talking *over her*, counted from the moment
            // she opened her mouth and out of frames that were actually a voice.
            //
            // What was counted before was the length of *their* run, which
            // starts when they started. She decides to speak when she has
            // something to say, not when the room goes quiet, so answering
            // somebody already three seconds into a sentence met the threshold
            // on the first frame and cut her off inside twenty milliseconds.
            overlapMs += frame.voicedMs;
            if (!ducking && overlapMs >= duckMs) {
                ducking = true;
                report.duck = true;
            }
            if (!pressed && overlapMs >= interruptMs * patience) {
                pressed = true;
                interrupted = true;
                report.interrupt = true;
            }
        } else if (!beaSpeaking) {
            // she has the floor to herself: there is nothing to talk over, and
            // the next thing she says starts the count again from nothing
            overlapMs = 0;
            pressed = false;
        }

        if (ducking && (!frame.speaking || !beaSpeaking)) {
            ducking = false;
            report.released = true;
        }

        if (frame.ended || heldMs >= maxTurnMs) report.ended = true;
        return report;
    }

    return {
        get open() {
            return started;
        },

        get voicedMs() {
            return voicedMs;
        },

        /** Whether this much voice goes out as a turn: a cough or a click does not. */
        get certain() {
            return started && voicedMs >= minSpeechMs;
        },

        /** She has stopped to listen: what they are saying is said to her after all. */
        addressed() {
            overheard = false;
        },

        /** Decoded audio for this person, 48 khz stereo, straight off the wire. */
        push(pcm, { now = 0, beaSpeaking = false, patience = 1 } = {}) {
            lastAt = now;
            counted = 0;
            const frame = activity.push(pcm);
            // kept at 16 khz mono because that is the only form it ever leaves
            // in, and holding half a minute of 48 khz stereo per person in the
            // call to throw five sixths of it away at the end is a waste
            const mono = downsample(pcm);
            const ms = pcm.length / BYTES_PER_MS;

            if (chunks.length || frame.started || frame.speaking) {
                // the run-up comes with them the moment they are believed
                if (!chunks.length) {
                    for (const held of preroll) {
                        chunks.push(held.pcm);
                        heldMs += held.ms;
                    }
                    clearPreroll();
                }
                chunks.push(mono);
                heldMs += ms;
            } else {
                preroll.push({ pcm: mono, ms });
                prerollMs += ms;
                while (preroll.length > 1 && prerollMs - preroll[0].ms >= PREROLL_MS) {
                    prerollMs -= preroll.shift().ms;
                }
            }

            if (frame.started && startedAt === null) startedAt = now;
            voicedMs += frame.voicedMs;
            if (frame.voicedMs > 0) {
                lastVoiceAt = now;
                if (pieceOut && pieceOut.resumedAt === null) pieceOut.resumedAt = now;
            }
            return act(frame, beaSpeaking, patience);
        },

        /**
         * The sweep, looking at this person. When nothing has arrived for
         * longer than a packet takes, this is what ends a turn: it runs down
         * the hangover across the gaps discord leaves between one stream and
         * the next. Between two packets it has nothing to say.
         */
        gap(now, { beaSpeaking = false, patience = 1 } = {}) {
            if (lastAt === null) lastAt = now;
            const idle = now - lastAt;
            if (idle < GAP_MS) return NOTHING;
            // the whole silence, once: from the last packet, and then only what
            // has passed since the sweep before
            const fresh = idle - counted;
            counted = idle;
            // a breath taken while talking over her is still talking over her
            return act(activity.silence(fresh), beaSpeaking, patience);
        },

        /**
         * What was said since the last piece, handed over `earlyMs` into the
         * silence after it, once per silence and only when it holds enough
         * voice to be words. Null otherwise. The turn itself stays here.
         */
        early(now) {
            if (earlyMs <= 0 || pieceOut || lastVoiceAt === null || !started) return null;
            if (voicedMs - cutVoicedMs < minSpeechMs || now - lastVoiceAt < earlyMs) return null;
            const piece = {
                pcm: Buffer.concat(chunks.slice(cutAt)), ms: Math.round(heldMs - cutMs),
                voicedMs: voicedMs - cutVoicedMs, first: cutAt === 0, overheard, interrupted, lastVoiceAt,
            };
            pieceOut = { at: chunks.length, ms: heldMs, voicedMs, voiceAt: lastVoiceAt, resumedAt: null };
            return piece;
        },

        /**
         * Whether they went on after the last piece went out, which makes it
         * not the last. Said once per piece: `more` where the turn is worth
         * cutting, so the piece stands and another follows it; `again` anywhere
         * else, so the piece is taken back and its audio goes out whole with
         * the next. Null while nothing has been said since.
         *
         * Past `cutInMs` of talking without a stop, any pause is worth a cut:
         * the words so far are what she may break in on, and she only gets
         * them from a piece that stands. Zero is never.
         */
        resumed({ cutInMs = 0 } = {}) {
            if (!pieceOut || voicedMs <= pieceOut.voicedMs) return null;
            const held = pieceOut.ms - cutMs;
            const pause = pieceOut.resumedAt - pieceOut.voiceAt;
            const goingOn = cutInMs > 0 && startedAt !== null && pieceOut.resumedAt - startedAt >= cutInMs;
            if (((pause >= cutAfterMs || goingOn) && held >= shortMs) || held >= longMs) {
                cutHere();
                return 'more';
            }
            pieceOut = null;
            return 'again';
        },

        /**
         * Everything said, ready to send — or null when it was never speech.
         * Either way the turn is over and the next one starts clean. A turn
         * that went out in pieces also says whether anything worth sending
         * came after the last one (`covered` when not), and carries that rest.
         */
        take() {
            if (pieceOut) cutHere();
            const turn = voicedMs >= minSpeechMs
                ? { pcm: Buffer.concat(chunks), ms: Math.round(heldMs), voicedMs, overheard, interrupted,
                    lastVoiceAt, ...rest() }
                : null;
            clearTurn();
            // they may still be mid-sentence: this turn was cut for length, and
            // the rest of what they are saying belongs to the same run
            if (!activity.speaking) clearRun();
            return turn;
        },

        /** Somebody left mid-sentence: drop what they were saying. */
        abandon() {
            clearTurn();
            clearPreroll();
            clearRun();
            activity.reset();
            lastAt = null;
            counted = 0;
            lastVoiceAt = null;
        },
    };
}

module.exports = { createSpeechBuffer, MIN_SPEECH_MS, MAX_TURN_MS, PREROLL_MS, GAP_MS, EARLY_MS, CUT_MS, SHORT_MS, LONG_MS };
