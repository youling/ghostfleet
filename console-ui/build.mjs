import { build } from 'esbuild';
import { readFileSync, readdirSync } from 'node:fs';

const licenses = ['LICENSE.shadcn'];
for (const name of ['react', 'react-dom', 'scheduler', 'lucide-react', '@tanstack/query-core',
  '@tanstack/react-query', '@radix-ui/react-slot', '@radix-ui/react-compose-refs',
  'class-variance-authority', 'clsx']) {
  const dir = 'node_modules/' + name;
  licenses.push(dir + '/' + readdirSync(dir).find(f => /^licen[sc]e(\.\w+)?$/i.test(f)));
}
const notices = licenses.map(path => path + '\n' + readFileSync(path, 'utf8')).join('\n');
await build({
  entryPoints: ['src/enrollment.jsx'], outfile: '../console/enrollment.js',
  jsx: 'automatic', bundle: true, minify: true, format: 'esm', target: 'es2022',
  define: { 'process.env.NODE_ENV': '"production"' },
  footer: { js: '/*!\n' + notices.replaceAll('*/', '* /') + '\n*/' },
});
