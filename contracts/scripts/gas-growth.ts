/** Експеримент 2: як газ залежить від кількості записів і від розміру даних. Результат: experiments/results/gas-growth.json */
import { mkdirSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { ethers, network } from "hardhat";

const RECORDS = [1, 10, 50, 100, 200, 500, 1000, 2000, 5000];
const NAIVE_LIMIT = 1000;
const REPEATS = 5;
const TEXT_BYTES = [32, 64, 128, 256, 512, 1024, 2048];
const PAGES = [1, 5, 10, 20, 30, 40, 50];

async function main() {
  await network.provider.send("evm_setBlockGasLimit", ["0x3b9aca00"]);
  const [admin, institution, holder, employer, oracle] = await ethers.getSigners();
  const registry = await ethers.deployContract("InstitutionRegistry", [admin]);
  const certificates = await ethers.deployContract("CertificateToken", [registry, admin]);
  const journal = await ethers.deployContract("VerificationJournal", [certificates, admin, oracle]);
  const naive = await ethers.deployContract("NaiveRegistry");
  await registry.accredit(institution!, 4_000_000_000, ethers.id("profile"));
  const gas = async (tx: Promise<{ wait(): Promise<{ gasUsed: bigint } | null> }>) => Number((await (await tx).wait())!.gasUsed);
  const issue = (key: string) => certificates.connect(institution!).issue(holder!, ethers.id(key));
  const request = () => journal.connect(employer!).createRequest(1, ethers.id("purpose"));
  await issue("first");
  await request();

  const records: { records: number; issue: number[]; createRequest: number[]; naive: number[] }[] = [];
  let made = 1, naiveMade = 0;
  for (const target of RECORDS) {
    for (; made < target; made++) await Promise.all([issue(`c${made}`), request()]);
    for (; naiveMade < Math.min(target, NAIVE_LIMIT); naiveMade++) await naive.issue(ethers.id(`n${naiveMade}`));
    const row = { records: target, issue: [] as number[], createRequest: [] as number[], naive: [] as number[] };
    for (let repeat = 0; repeat < REPEATS; repeat++) {
      row.issue.push(await gas(issue(`m${target}-${repeat}`)));
      row.createRequest.push(await gas(request()));
      if (target <= NAIVE_LIMIT) row.naive.push(Number(await naive.issue.estimateGas(ethers.id(`x${target}-${repeat}`))));
    }
    records.push(row);
    console.log(`записів ${String(target).padStart(5)}: issue ${row.issue}, createRequest ${row.createRequest[0]}, перебір ${row.naive[0] ?? "–"}`);
  }

  const text = [];
  for (const bytes of TEXT_BYTES) {
    const values = [];
    for (let repeat = 0; repeat < REPEATS; repeat++) values.push(await gas(journal.registerModel(ethers.id(`m${bytes}-${repeat}`), "x".repeat(bytes))));
    text.push({ bytes, gas: values });
    console.log(`адреса картки ${bytes} байтів: registerModel ${values}`);
  }
  const pages = [];
  for (const size of PAGES) {
    pages.push({ size, gas: Number(await journal.getRequests.estimateGas(1, size)) });
    console.log(`сторінка ${size}: getRequests ${pages.at(-1)!.gas}`);
  }
  const file = resolve(__dirname, "../../experiments/results/gas-growth.json");
  mkdirSync(resolve(file, ".."), { recursive: true });
  writeFileSync(file, `${JSON.stringify({ repeats: REPEATS, records, text, pages }, null, 1)}\n`);
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
