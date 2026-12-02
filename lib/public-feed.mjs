const RAW = 'https://raw.githubusercontent.com/thinkrconsulting-marc/open-trading-arena';
const FEEDS = new Set(['status', 'events', 'trades']);
const JSON_HEADERS = {'content-type': 'application/json; charset=utf-8', 'access-control-allow-origin': '*'};

export async function readFeed(path, params, fetcher = fetch) {
  const day = params.get('day');
  const ref = params.get('commit') ?? 'ledger';
  if (!FEEDS.has(path)) return error(404, 'Onbekende gegevensbron.');
  if ((day !== null && (path !== 'events' || !/^\d{4}-\d{2}-\d{2}$/.test(day))) ||
      (ref !== 'ledger' && !/^[0-9a-f]{40}$/.test(ref))) return error(400, 'Ongeldige selectie.');
  const file = day ? 'days/' + day : path;
  try {
    const url = new URL(RAW + '/' + ref + '/' + file + '.json');
    // GitHub cachet branch-URL's minutenlang. Een vaste commit is onveranderlijk.
    if (ref === 'ledger') url.searchParams.set('window', String(Math.floor(Date.now() / 10000)));
    const upstream = await fetcher(url.href, {signal: AbortSignal.timeout(8000)});
    if (!upstream.ok) return error(day && upstream.status === 404 ? 404 : 503, 'Journaal tijdelijk niet beschikbaar.');
    const data = await upstream.json();
    return new Response(JSON.stringify(data), {headers: {
      ...JSON_HEADERS, 'cache-control': 'public, max-age=5, s-maxage=10', 'x-audit-source': url.href
    }});
  } catch {
    return error(503, 'Journaal tijdelijk onbereikbaar.');
  }
}

function error(status, message) {
  return new Response(JSON.stringify({error: message}), {status, headers: {...JSON_HEADERS, 'cache-control': 'no-store'}});
}
