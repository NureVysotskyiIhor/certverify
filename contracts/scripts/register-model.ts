/** Реєструє в контракті модель із каталогу MODEL_DIR (типово ml/models). Попередні версії вимикає, історія лишається. */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { loadContracts, send, type Step } from "./common";

async function main() {
  const manifest = JSON.parse(readFileSync(resolve(__dirname, "../..", process.env.MODEL_DIR || "ml/models", "manifest.json"), "utf8"));
  const { journal } = await loadContracts();
  const count = await journal.modelCount();
  const steps: Step[] = [];
  for (let version = 1n; version <= count; version++) {
    const model = await journal.getModel(version);
    if (!model.active) continue;
    if (model.modelHash === manifest.hash) return console.log(`Цю модель уже зареєстровано, версія ${version}`);
    await send(steps, `deactivateModel: версія ${version}`, journal.deactivateModel(version));
  }
  await send(steps, "registerModel: нова версія", journal.registerModel(manifest.hash, manifest.uri));
  console.log(`Версія ${await journal.modelCount()}, хеш ${manifest.hash}`);
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
