/** Окремий запуск заглушки оракула: обробляє всі запити, що чекають. STUB_RESULT=clean – відповідь «слідів правки немає». */
import { ensureFunds, loadContracts, roleAccount, STORAGE_PATH } from "./common";
import { processPending, STUB_CLEAN, STUB_TAMPERED } from "./oracle";
import { Storage } from "./storage";

async function main() {
  const { journal } = await loadContracts();
  const oracle = roleAccount("oracle");
  await ensureFunds(oracle, 200_000n);
  const storage = await Storage.open(STORAGE_PATH);
  const result = process.env.STUB_RESULT === "clean" ? STUB_CLEAN : STUB_TAMPERED;
  console.log(`Оброблено запитів: ${await processPending(journal, oracle, storage, result, console.log)}`);
  await storage.close();
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
