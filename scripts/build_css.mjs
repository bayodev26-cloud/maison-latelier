// Compilation locale reproductible de Tailwind CSS v4.0.14 (MIT) sans CDN.
// Usage : node scripts/build_css.mjs
// Utilise le paquet déjà présent dans commerce-main (aucune installation).
import { readFile, readdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const COMMERCE_BASE = process.env.TAILWIND_BASE || "/data/data/com.termux/files/home/commerce-main";
const TW_NODE_ESM =
  process.env.TAILWIND_NODE_ESM ||
  "/data/data/com.termux/files/home/commerce-main/node_modules/.pnpm/@tailwindcss+node@4.0.14/node_modules/@tailwindcss/node/dist/index.mjs";

const { compile } = await import(pathToFileURL(TW_NODE_ESM).href);

async function listFiles(dir) {
  const out = [];
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...(await listFiles(full)));
    else if (/\.(html|js)$/.test(entry.name) && entry.name !== "htmx.min.js") out.push(full);
  }
  return out.sort();
}

function extractCandidates(source) {
  const candidates = new Set();
  // Attributs class="..." / class='...' et littéraux de chaînes (JS + conditions Jinja).
  for (const match of source.matchAll(/["'`]([^"'`\\]*)["'`]/g)) {
    for (const token of match[1].split(/\s+/)) {
      if (token && token.length <= 140 && !token.includes("{") && !token.includes("}")) {
        candidates.add(token);
      }
    }
  }
  return candidates;
}

const sourceFiles = [
  ...(await listFiles(path.join(ROOT, "templates"))),
  ...(await listFiles(path.join(ROOT, "static", "js"))),
  path.join(ROOT, "salon", "adapters", "web", "icons.py"),
];

const candidates = new Set();
for (const file of sourceFiles) {
  const text = await readFile(file, "utf8");
  for (const c of extractCandidates(text)) candidates.add(c);
}

// Classes ajoutées dynamiquement en JavaScript ou par htmx / conditions Jinja composées.
[
  "border-2", "border-primary", "bg-primary", "text-on-primary", "font-semibold",
  "border-sage", "bg-success-container", "text-on-success-container", "border-outline",
  "bg-surface-container", "text-on-surface-variant", "opacity-60", "line-through",
  "cursor-not-allowed", "hidden", "sr-only", "peer", "bg-error-container",
  "text-on-error-container", "bg-error", "bg-success", "w-full", "bg-sage", "bg-terracotta",
].forEach((c) => candidates.add(c));

const inputCss = await readFile(path.join(ROOT, "static", "css", "tailwind.input.css"), "utf8");
const compiler = await compile(inputCss, {
  base: COMMERCE_BASE,
  onDependency: () => {},
  shouldRewriteUrls: false,
});

const banner = "/*! Tailwind CSS v4.0.14 | MIT License | https://tailwindcss.com */\n";
const output = banner + compiler.build([...candidates].sort()) + "\n";
const target = path.join(ROOT, "static", "css", "style.css");
await writeFile(target, output, "utf8");
console.log(`style.css généré : ${output.length} octets (${candidates.size} candidats)`);
