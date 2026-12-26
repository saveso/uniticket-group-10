// Costruisce la cartella da caricare in Chrome: dist/, per ticket.unical.it. Agente e siti stanno in config.json. Con un nome
// si usa un'altra configurazione: `node scripts/build.mjs prova` legge config.prova.json e fa dist-prova/.
import { build } from "esbuild";
import { copyFile, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const read = async (name) => JSON.parse(await readFile(`${root}${name}`, "utf8"));
const target = process.argv[2];
const { name, agent, sites } = await read(target ? `config.${target}.json` : "config.json");
const out = target ? `dist-${target}` : "dist";
const { version } = await read("package.json");

await rm(`${root}${out}`, { recursive: true, force: true });
await mkdir(`${root}${out}`, { recursive: true });

await build({
  absWorkingDir: root,
  entryPoints: { content: "src/content.ts", background: "src/background.ts" },
  outdir: out,
  bundle: true,
  format: "iife",
  platform: "browser",
  target: "es2022",
  jsx: "automatic",
  minify: true,
  // Chrome rifiuta i file con caratteri che non sa leggere: tutto quello che non è ASCII va scritto con \u
  charset: "ascii",
  legalComments: "linked",
  define: {
    "process.env.NODE_ENV": JSON.stringify("production"),
    AGENT_URL: JSON.stringify(agent),
  },
});

// l'icona in chrome://extensions e nel menu delle estensioni: i PNG vengono da icons/icon.svg, perché Chrome non legge gli SVG
const icons = {};
await mkdir(`${root}${out}/icons`);
for (const size of [16, 32, 48, 128]) {
  icons[size] = `icons/${size}.png`;
  await copyFile(`${root}${icons[size]}`, `${root}${out}/${icons[size]}`);
}

const manifest = {
  manifest_version: 3,
  name,
  description:
    "Prototipo non ufficiale: aiuta a compilare i moduli di uniTicket. Non invia mai la richiesta.",
  version,
  icons,
  permissions: ["storage"],
  host_permissions: [`${agent}/*`],
  background: { service_worker: "background.js" },
  content_scripts: [
    { matches: sites, js: ["content.js"], css: ["content.css"], run_at: "document_idle" },
  ],
};
await writeFile(`${root}${out}/manifest.json`, `${JSON.stringify(manifest, null, 2)}\n`);
