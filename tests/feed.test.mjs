import test from 'node:test';
import assert from 'node:assert/strict';
import {readFeed} from '../lib/public-feed.mjs';

test('Leest een gedateerd archief op een specifieke commit', async () => {
  const commit = 'a'.repeat(40);
  const opts = new URLSearchParams({day:'2026-12-02', commit});
  const result = await readFeed('events', opts, async url => {
    assert.ok(url.endsWith('/' + commit + '/days/2026-12-02.json'));
    return Response.json({events:[]});
  });
  assert.deepEqual(await result.json(), {events:[]});
  assert.equal(result.headers.get('access-control-allow-origin'), '*');
});

test('Verwerpt ongeldige invoer en rapporteert bronuitval', async () => {
  assert.equal((await readFeed('events', new URLSearchParams({day:'../status'}))).status, 400);
  assert.equal((await readFeed('status', new URLSearchParams(), async () => { throw Error(); })).status, 503);
});

test('De actuele branch krijgt een kort cachevenster voor onafhankelijke waarnemers', async () => {
  const result = await readFeed('events', new URLSearchParams(), async url => {
    assert.match(url, /events\.json\?window=\d+$/);
    return Response.json({events:[]});
  });
  assert.equal(result.status, 200);
});
