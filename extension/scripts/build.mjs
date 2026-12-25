// Costruisce dist/, la cartella da caricare in Chrome. Agente e siti si cambiano in config.json.
import { build } from "esbuild";
import { mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const read = async (name) => JSON.parse(await readFile(`${root}${name}`, "utf8"));
const { agent, sites } = await read("config.json");
const { version } = await read("package.json");

await rm(`${root}dist`, { recursive: true, force: true });
await mkdir(`${root}dist`, { recursive: true });

await build({
  absWorkingDir: root,
  entryPoints: { content: "src/content.ts", background: "src/background.ts" },
  outdir: "dist",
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

const manifest = {
  manifest_version: 3,
  name: "Assistente uniTicket (prototipo)",
  description:
    "Prototipo non ufficiale: aiuta a compilare i moduli di uniTicket. Non invia mai la richiesta.",
  version,
  permissions: ["storage"],
  host_permissions: [`${agent}/*`],
  background: { service_worker: "background.js" },
  content_scripts: [
    { matches: sites, js: ["content.js"], css: ["content.css"], run_at: "document_idle" },
  ],
};
await writeFile(`${root}dist/manifest.json`, `${JSON.stringify(manifest, null, 2)}\n`);
