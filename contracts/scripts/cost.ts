/** Вартість головного сценарію в основній мережі та в Arbitrum One. Ціни зафіксовано у reports/prices.json із джерелами. */
import { readFileSync, writeFileSync } from "node:fs";
import { ethers } from "hardhat";

const prices = JSON.parse(readFileSync("reports/prices.json", "utf8"));
const gas = JSON.parse(readFileSync("reports/gas.json", "utf8")).VerificationJournal as Record<string, number>;
const H = ethers.id("x"), A = ethers.Wallet.createRandom().address;

async function main() {
  const wallet = ethers.Wallet.createRandom();
  const certificate = (await ethers.getContractFactory("CertificateToken")).interface;
  const journal = (await ethers.getContractFactory("VerificationJournal")).interface;
  /** Розмір підписаної транзакції: саме її байти мережа другого рівня публікує в Ethereum. */
  const size = async (data: string, gasLimit: number) => ethers.dataLength(await wallet.signTransaction({
    type: 2, chainId: 42161, nonce: 100, to: A, data, gasLimit, maxFeePerGas: ethers.parseUnits("0.04", "gwei"), maxPriorityFeePerGas: 0 }));
  const calls: [string, string][] = [
    ["issue", certificate.encodeFunctionData("issue", [A, H])],
    ["createRequest", journal.encodeFunctionData("createRequest", [1000, H])],
    ["giveConsent", journal.encodeFunctionData("giveConsent", [1000])],
    ["submitScan (хеш інший)", journal.encodeFunctionData("submitScan", [1000, H])],
    ["submitVerdict", journal.encodeFunctionData("submitVerdict", [1000, true, 9100, 1, H, H])],
  ];
  const { ethUsd, l1Normal, l1High, arbitrum } = prices;
  const rows: { name: string; gas: number; bytes: number; normal: number; high: number; l2Execution: number; l2DataMax: number }[] = [];
  for (const [name, data] of calls) {
    const bytes = await size(data, gas[name]!);
    const usd = (units: number, gwei: number) => units * gwei * 1e-9 * ethUsd;
    // Верхня межа: 16 газу Ethereum за кожен байт без стиснення і без дешевших blob-даних
    rows.push({ name, gas: gas[name]!, bytes, normal: usd(gas[name]!, l1Normal.gwei), high: usd(gas[name]!, l1High.gwei),
      l2Execution: usd(gas[name]!, arbitrum.gwei), l2DataMax: usd(bytes * 16, l1Normal.gwei) });
  }
  const sum = (key: "gas" | "bytes" | "normal" | "high" | "l2Execution" | "l2DataMax") => rows.reduce((total, row) => total + row[key], 0);
  const total = { name: "разом", gas: sum("gas"), bytes: sum("bytes"), normal: sum("normal"), high: sum("high"),
    l2Execution: sum("l2Execution"), l2DataMax: sum("l2DataMax") };
  console.log("Функція                      газ  байтів  $ (1,053 gwei)  $ (8,321 gwei)  $ Arbitrum, виконання + дані");
  for (const r of [...rows, total]) {
    console.log(`${r.name.padEnd(24)} ${String(r.gas).padStart(7)} ${String(r.bytes).padStart(7)} ${r.normal.toFixed(4).padStart(15)} `
      + `${r.high.toFixed(4).padStart(15)}  ${r.l2Execution.toFixed(4)} + до ${r.l2DataMax.toFixed(4)}`);
  }
  writeFileSync("reports/cost.json", `${JSON.stringify({ prices, rows, total }, null, 2)}\n`);
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
