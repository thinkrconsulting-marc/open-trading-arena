import {createServer} from 'node:http';
import {readFile} from 'node:fs/promises';
import {extname, resolve, sep} from 'node:path';
import {readFeed} from './lib/public-feed.mjs';

const root = resolve('public');
const mime = {'.html':'text/html; charset=utf-8','.css':'text/css','.js':'text/javascript','.mjs':'text/javascript','.svg':'image/svg+xml','.png':'image/png','.woff2':'font/woff2'};
createServer(async (req, res) => {
  try {
    if (req.method !== 'GET' && req.method !== 'HEAD') { res.writeHead(405).end(); return; }
    const url = new URL(req.url, 'http://localhost');
    if (url.pathname === '/health') { res.writeHead(200).end('ok'); return; }
    if (url.pathname.startsWith('/api/')) {
      const result = await readFeed(url.pathname.slice(5), url.searchParams);
      res.writeHead(result.status, Object.fromEntries(result.headers)).end(await result.text());
      return;
    }
    const file = resolve(root, '.' + (url.pathname === '/' ? '/index.html' : decodeURIComponent(url.pathname)));
    if (!file.startsWith(root + sep)) { res.writeHead(404).end(); return; }
    const bytes = await readFile(file);
    res.writeHead(200, {'Content-Type':mime[extname(file)] || 'application/octet-stream'}).end(bytes);
  } catch { res.writeHead(404).end(); }
}).listen(Number(process.env.PORT || 3000), '0.0.0.0');
