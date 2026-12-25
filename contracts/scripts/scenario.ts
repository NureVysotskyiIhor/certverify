/** Головний сценарій теми: справжній скан підтверджує хеш, відредагований потрапляє до моделі. Спершу deploy і seed. */
import { mkdirSync, writeFileSync } from "node:fs";
import { ethers, network } from "hardhat";
import { ensureFunds, loadContracts, roleAccount, sample, send, STORAGE_PATH, type Step } from "./common";
import { processRequest, STUB_TAMPERED } from "./oracle";
import { sha256, Storage } from "./storage";

const STATES = ["None", "Requested", "Consented", "Declined", "Verified", "Revoked", "Analyzing", "Clean", "Suspicious", "Expired"];

async function main() {
  const { certificates, journal } = await loadContracts();
  const [holder, employer, oracle] = [roleAccount("holder"), roleAccount("employer"), roleAccount("oracle")];
  const storage = await Storage.open(STORAGE_PATH);
  const steps: Step[] = [];
  await ensureFunds(holder, 200_000n);
  await ensureFunds(employer, 700_000n);
  await ensureFunds(oracle, 200_000n);

  const original = sample("00000_original");
  const tokenId = await certificates.tokenByScan(sha256(original));
  if (tokenId === 0n) throw new Error("Сертифіката немає в контракті. Спершу запустіть seed");

  /** Запит, згода власника, збереження скана поза ланцюгом і подання його хешу. */
  const check = async (scan: Uint8Array) => {
    const receipt = await send(steps, "createRequest: запит роботодавця",
      journal.connect(employer).createRequest(tokenId, ethers.id("прийом на роботу")));
    const event = receipt.logs.map((log) => journal.interface.parseLog(log)).find((log) => log?.name === "RequestCreated")!;
    const id = event.args.requestId as bigint;
    await send(steps, "giveConsent: згода власника", journal.connect(holder).giveConsent(id));
    const hash = await storage.putScan(id, scan);
    await send(steps, "submitScan: хеш скана", journal.connect(employer).submitScan(id, hash));
    return id;
  };
  const show = async (id: bigint) => {
    const request = await journal.getRequest(id);
    console.log(`  Запит №${id}: стан ${STATES[Number(request.state)]}`
      + (request.reportHash === ethers.ZeroHash ? "" : `, ймовірність правки ${Number(request.scoreBps) / 100} %, модель №${request.modelVersion}`));
    return request;
  };

  console.log("Скан, який справді видав заклад");
  await show(await check(original));

  console.log("Скан, у якому змінено прізвище");
  const id = await check(sample("00000_name_replace"));
  await show(id);
  await send(steps, "submitVerdict: рішення оракула",
    processRequest(journal, oracle, storage, id, await journal.modelCount(), STUB_TAMPERED));
  const { reportHash } = await show(id);
  console.log(`  Звіт зі сховища збігається з хешем у ланцюгу: ${await storage.getReport(id, reportHash)}`);

  const total = steps.reduce((sum, step) => sum + step.gas, 0n);
  console.log(`Разом ${steps.length} транзакцій, ${total} газу`);
  await storage.close();
  mkdirSync("reports", { recursive: true });
  writeFileSync(`reports/scenario-${network.name}.json`,
    `${JSON.stringify(steps.map((step) => ({ ...step, gas: Number(step.gas) })), null, 2)}\n`);
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
