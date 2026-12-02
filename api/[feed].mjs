import {readFeed} from '../lib/public-feed.mjs';

export default async function handler(req, res) {
  if (req.method !== 'GET' && req.method !== 'HEAD') return res.status(405).end();
  const url = new URL(req.url, 'https://localhost');
  const feed = req.query.feed || url.pathname.split('/').pop();
  const result = await readFeed(feed, url.searchParams);
  for (const [key, value] of result.headers) res.setHeader(key, value);
  res.status(result.status).end(req.method === 'HEAD' ? undefined : await result.text());
}
