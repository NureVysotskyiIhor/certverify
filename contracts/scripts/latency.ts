/** Експеримент 1: час від надсилання транзакції до її появи в блоці. Результат: experiments/results/latency-<мережа>.json
 *
 * Локальна мережа: npm run latency:local. Та сама мережа з блоком раз на 12 секунд, як у Sepolia: npm run latency:blocks.
 * Sepolia: npm run latency:sepolia (5 повторів, близько 2 млн газу). Оракул на цей час зупиніть: він має той самий акаунт.
 */
import { mkdirSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import type { ContractTransactionResponse } from "ethers";
import { ethers, network } from "hardhat";
import { CONFIRMATIONS, ensureFunds, isLive, loadContracts, roleAccount } from "./common";

const BLOCK_TIME = Number(process.env.BLOCK_TIME ?? 0);
const REPEATS = Number(process.env.REPEATS ?? (isLive ? 5 : BLOCK_TIME ? 10 : 30));
const wait = (ms: number) => new Promise((done) => setTimeout(done, ms));

interface Sample { action: string; repeat: number; sent: number; seconds: number; gas: number; hash: string }

async function main() {
  const name = BLOCK_TIME ? `${network.name}-${BLOCK_TIME}s` : network.name;
  const { registry, certificates, journal } = await loadContracts();
  const [deployer] = await ethers.getSigners();
  const [institution, holder, employer, oracle] = (["institution", "holder", "employer", "oracle"] as const).map(roleAccount);
  for (const [account, gas] of [[institution, 150_000n], [holder, 45_000n], [employer, 160_000n], [oracle, 70_000n]] as const) {
    await ensureFunds(account!, gas * BigInt(REPEATS));
  }
  if (!(await registry.isAccredited(institution!))) {
    const until = (await ethers.provider.getBlock("latest"))!.timestamp + 365 * 86_400;
    await (await registry.connect(deployer!).accredit(institution!, until, ethers.id("profile"))).wait();
  }
  const model = await journal.modelCount();
  if (model === 0n) throw new Error("Спершу зареєструйте модель: npm run model:local або model:sepolia");
  if (BLOCK_TIME) {
    await ethers.provider.send("evm_setAutomine", [false]);
    await ethers.provider.send("evm_setIntervalMining", [BLOCK_TIME * 1000]);
  }

  const samples: Sample[] = [], reads: number[] = [];
  const measure = async (action: string, repeat: number, send: () => Promise<ContractTransactionResponse>) => {
    if (BLOCK_TIME) await wait(Math.random() * BLOCK_TIME * 1000); // людина натискає кнопку у випадковий момент
    const start = Date.now();
    const response = await send();
    const receipt = (await response.wait())!;
    samples.push({ action, repeat, sent: start, seconds: (Date.now() - start) / 1000, gas: Number(receipt.gasUsed), hash: receipt.hash });
    console.log(`${String(repeat).padStart(3)}  ${action.padEnd(14)} ${samples.at(-1)!.seconds.toFixed(2).padStart(7)} с  ${receipt.hash}`);
    if (isLive) await response.wait(CONFIRMATIONS); // час уже записано; чекаємо, доки дані побачать усі сервери публічного вузла
    return receipt;
  };
  try {
    for (let repeat = 1; repeat <= REPEATS; repeat++) {
      const [original, forged] = ["o", "f"].map((kind) => ethers.id(`${kind}-${Date.now()}-${repeat}`));
      await measure("issue", repeat, () => certificates.connect(institution!).issue(holder!, original!));
      const start = performance.now();
      const token = await certificates.tokenByScan(original!);
      reads.push((performance.now() - start) / 1000);
      const receipt = await measure("createRequest", repeat, () => journal.connect(employer!).createRequest(token, ethers.id("purpose")));
      const id = receipt.logs.map((log) => journal.interface.parseLog(log)).find((log) => log?.name === "RequestCreated")!.args.requestId;
      await measure("giveConsent", repeat, () => journal.connect(holder!).giveConsent(id));
      await measure("submitScan", repeat, () => journal.connect(employer!).submitScan(id, forged!));
      await measure("submitVerdict", repeat, () => journal.connect(oracle!).submitVerdict(id, true, 9_100, model, forged!, ethers.id("report")));
    }
  } finally {
    if (BLOCK_TIME) {
      await ethers.provider.send("evm_setIntervalMining", [0]);
      await ethers.provider.send("evm_setAutomine", [true]);
    }
  }
  const file = resolve(__dirname, `../../experiments/results/latency-${name}.json`);
  mkdirSync(resolve(file, ".."), { recursive: true });
  writeFileSync(file, `${JSON.stringify({ network: name, repeats: REPEATS, samples, reads }, null, 1)}\n`);
  const sorted = samples.map((s) => s.seconds).sort((a, b) => a - b);
  console.log(`Медіана ${sorted[sorted.length >> 1]!.toFixed(2)} с, найбільше ${sorted.at(-1)!.toFixed(2)} с. Збережено у ${file}`);
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
