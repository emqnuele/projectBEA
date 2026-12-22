import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { eventLine, modelError, probeError } from '../src/lib/modelError.js';

const failed = (rest) => `A turn failed: ProviderError: ${rest}`;

describe('model errors', () => {
    it('reads a spent quota out of a 429', () => {
        const found = modelError(failed('some-model: HTTP 429: {"error":{"message":"Account token allocation exhausted."}}'));
        assert.equal(found.title, 'some-model has no quota left');
        assert.equal(found.link.to, '/dashboard/settings/engine');
        assert.match(found.raw, /allocation exhausted/);
    });

    it('tells a rate limit from a spent quota', () => {
        const found = modelError(failed('some-model: HTTP 429: slow down'));
        assert.equal(found.title, 'some-model is receiving too many requests');
    });

    it('keeps a model name that carries colons', () => {
        const found = modelError(failed('vendor/model:free: HTTP 401: nope'));
        assert.equal(found.title, 'vendor/model:free refused the API key');
    });

    it('quotes the provider when the status says little', () => {
        const found = modelError(failed('m: HTTP 400: {"error":{"message":"bad \\"tools\\" field","code":1'));
        assert.equal(found.hint, 'bad "tools" field');
    });

    it('reads the last answer when every model of a role failed', () => {
        const found = modelError('A turn failed: ModelPoolError: every model in mind[ResponsesClient(a), ResponsesClient(b)] failed. '
            + 'Last error: b: HTTP 401: {"error":{"message":"Invalid API Key"}}');
        assert.equal(found.title, 'b refused the API key');
    });

    it('names a stalled provider', () => {
        const found = modelError('A turn failed: ProviderStalled: m: no answer within 20s');
        assert.equal(found.title, 'The model did not answer in time');
    });

    it('reads a test probe detail', () => {
        assert.equal(probeError('m: HTTP 402: x').title, 'm has no quota left');
        assert.equal(probeError('no such file'), null);
    });

    it('leaves other failures alone', () => {
        assert.equal(modelError('A turn failed: KeyError: x'), null);
        assert.equal(eventLine({ category: 'error', message: 'boom' }), 'boom');
        assert.equal(eventLine({ category: 'output', message: failed('m: HTTP 500: x') }), failed('m: HTTP 500: x'));
    });
});
