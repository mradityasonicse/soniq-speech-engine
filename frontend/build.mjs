import { copyFileSync, existsSync, mkdirSync } from 'node:fs';
import { spawnSync } from 'node:child_process';

mkdirSync('./dist/assets', { recursive: true });

const cssRes = spawnSync(
  process.execPath,
  ['./node_modules/tailwindcss/lib/cli.js', '-i', './src/index.css', '-o', './dist/assets/styles.css', '--minify'],
  { stdio: 'inherit' },
);
if (cssRes.status !== 0) {
  process.exit(cssRes.status ?? 1);
}

const jsRes = await Bun.build({
  entrypoints: ['./src/main.tsx'],
  outdir: './dist/assets',
  minify: true,
  sourcemap: 'linked',
  naming: '[name].[ext]',
});
if (!jsRes.success) {
  console.error(jsRes.logs);
  process.exit(1);
}

copyFileSync('./index.html', './dist/index.html');
if (existsSync('./public/favicon.svg')) {
  copyFileSync('./public/favicon.svg', './dist/favicon.svg');
}
console.log('Frontend built cleanly into ./dist');
