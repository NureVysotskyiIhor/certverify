/** Перевірка цілісності: справжній файл проходить, підмінений у базі – ні. */
import { sample } from "./common";
import { IntegrityError, sha256, Storage } from "./storage";

async function main() {
  const storage = await Storage.open();
  const hashOnChain = await storage.putScan(1n, sample("00000_original"));
  console.log(`Хеш у контракті:      ${hashOnChain}`);

  const file = await storage.getScan(1n, hashOnChain);
  console.log(`Справжній файл:       ${sha256(file)}\n  ${file.length} байтів, хеші збігаються – файл прийнято\n`);

  console.log("Хтось замінює файл прямо в базі даних");
  await storage.db.query("UPDATE scans SET content = $1 WHERE request_id = 1", [sample("00000_name_replace")]);
  try {
    await storage.getScan(1n, hashOnChain);
    throw new Error("Підміну не помічено");
  } catch (error) {
    if (!(error instanceof IntegrityError)) throw error;
    console.log(`Підмінений файл:      ${sha256(sample("00000_name_replace"))}\n  хеші різні – файл відхилено`);
  }
  await storage.close();
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
