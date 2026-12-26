import { registerHooks } from 'node:module';
import { existsSync } from 'node:fs';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { dirname, resolve as join } from 'node:path';
const mock = new URL('./express.cjs', import.meta.url), pack = new URL('./pack.cjs', import.meta.url);
for (const name of ['ok', 'list', 'one', 'live', 'show']) globalThis[name] = () => {};
registerHooks({
  resolve(name, context, next) {
    const required = context.conditions?.includes('require'), to = file => required ? file : pathToFileURL(file).href;
    if (name === 'express') return next(to(fileURLToPath(mock)), context);
    if (name === 'pack') return next(to(fileURLToPath(pack)), context);
    if (name.startsWith('.') && context.parentURL) {
      const base = join(dirname(fileURLToPath(context.parentURL)), name);
      for (const one of [base, `${base}.ts`, `${base}.js`, `${base}/index.ts`, `${base}/index.js`]) if (/\.\w+$/.test(one) && existsSync(one)) return next(to(one), context);
    }
    return next(name, context);
  },
});
