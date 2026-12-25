/** Заглушка оракула: замість моделі повертає наперед заданий тестовий результат. У ЛР 3 її замінить справжній сервіс. */
import type { Signer } from "ethers";
import type { VerificationJournal } from "../typechain-types";
import { IntegrityError, type Storage } from "./storage";

const ANALYZING = 6n;
const PAGE = 50n;

export interface StubResult { tampered: boolean; scoreBps: number }
export const STUB_TAMPERED: StubResult = { tampered: true, scoreBps: 9_100 };
export const STUB_CLEAN: StubResult = { tampered: false, scoreBps: 700 };

/** Надсилає рішення для одного запиту. Скан спершу звіряється з хешем у ланцюгу. */
export async function processRequest(
  journal: VerificationJournal, oracle: Signer, storage: Storage, requestId: bigint, modelVersion: bigint, result: StubResult,
) {
  const { scanHash } = await journal.getRequest(requestId);
  const scan = await storage.getScan(requestId, scanHash);
  const report = JSON.stringify({
    requestId: requestId.toString(), model: "stub", modelVersion: Number(modelVersion), inputHash: scanHash,
    inputBytes: scan.length, tampered: result.tampered, score: result.scoreBps / 10_000, regions: [],
  });
  const reportHash = await storage.putReport(requestId, report);
  return journal.connect(oracle)
    .submitVerdict(requestId, result.tampered, result.scoreBps, modelVersion, scanHash, reportHash);
}

/** Обробляє всі запити, що чекають на рішення. Повторний запуск нічого не дублює: стан запиту вже інший. */
export async function processPending(
  journal: VerificationJournal, oracle: Signer, storage: Storage, result: StubResult, log: (line: string) => void = () => {},
): Promise<number> {
  const modelVersion = await journal.modelCount();
  const total = await journal.requestCount();
  let done = 0;
  for (let first = 1n; first <= total; first += PAGE) {
    const page = await journal.getRequests(first, PAGE);
    for (const [index, request] of page.entries()) {
      if (request.state !== ANALYZING) continue;
      const id = first + BigInt(index);
      try {
        const tx = await processRequest(journal, oracle, storage, id, modelVersion, result);
        await tx.wait();
        log(`Запит №${id}: ${result.tampered ? "знайдено правку" : "слідів правки немає"}, ${result.scoreBps / 100} %, ${tx.hash}`);
        done += 1;
      } catch (error) {
        if (!(error instanceof IntegrityError)) throw error;
        log(`Запит №${id} пропущено. ${error.message}`);
      }
    }
  }
  return done;
}
