import { mergeConfig, type Plugin } from 'vite';
import { createDemo } from './demo/api.js';
import base from './vite.config.ts';

// `npm run demo`: the whole interface with made-up titles, no backend and no media server.
const demo: Plugin = {
  name: 'spyglass-demo',
  configureServer(server) {
    const handle = createDemo();
    server.middlewares.use('/api', (req, res) => {
      const chunks: Buffer[] = [];
      req.on('data', (chunk) => chunks.push(chunk));
      req.on('end', () => {
        let body = {};
        try {
          body = JSON.parse(Buffer.concat(chunks).toString() || '{}');
        } catch {
          // Not JSON: treat it as empty.
        }
        const answer = handle(req.method ?? 'GET', req.url ?? '/', body);
        res.writeHead(answer.status, { 'Content-Type': 'application/json' });
        res.end(answer.body === null ? undefined : JSON.stringify(answer.body));
      });
    });
  },
};

export default mergeConfig(base, { plugins: [demo] });
