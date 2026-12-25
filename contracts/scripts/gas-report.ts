/** Газ усіх функцій, що змінюють стан, і порівняння трьох версій журналу. Результат: reports/gas.json */
import { time } from "@nomicfoundation/hardhat-network-helpers";
import { mkdirSync, writeFileSync } from "node:fs";
import type { ContractTransactionResponse } from "ethers";
import { ethers } from "hardhat";

const DAY = 86_400;
const VERSIONS = ["JournalUnpacked", "JournalWithHolder", "VerificationJournal"] as const;
const hash = (text: string) => ethers.id(text);
const [ORIGINAL, FORGED, REPORT] = [hash("original"), hash("forged"), hash("report")];

async function measure(version: (typeof VERSIONS)[number]): Promise<Record<string, number>> {
  const gas: Record<string, number> = {};
  const record = async (name: string, tx: Promise<ContractTransactionResponse>) => {
    gas[name] = Number((await (await tx).wait())!.gasUsed);
  };
  const [admin, institution, holder, employer, oracle, other] = await ethers.getSigners();
  const registry = await ethers.deployContract("InstitutionRegistry", [admin]);
  const certificates = await ethers.deployContract("CertificateToken", [registry, admin]);
  // Усі версії мають однаковий набір функцій, тому викликаємо їх через ABI основного контракту
  const deployed = await ethers.deployContract(version, [certificates, admin, oracle] as never);
  const journal = await ethers.getContractAt("VerificationJournal", deployed);
  for (const [name, contract] of Object.entries({ InstitutionRegistry: registry, CertificateToken: certificates, VerificationJournal: deployed })) {
    gas[`deploy ${name}`] = Number((await contract.deploymentTransaction()!.wait())!.gasUsed);
  }

  const until = (await time.latest()) + 3_650 * DAY;
  await record("accredit", registry.accredit(institution, until, hash("profile")));
  await registry.accredit(other, until, hash("profile"));
  await record("suspend", registry.suspend(other));
  await record("resume", registry.resume(other));
  await record("revokeAccreditation", registry.revokeAccreditation(other));

  const issuer = certificates.connect(institution);
  await issuer.issue(holder, ORIGINAL);
  await record("issue", issuer.issue(holder, hash("second"))); // лічильник і баланс уже ненульові
  await record("revoke", issuer.revoke(2, hash("reason")));
  await record("pause (CertificateToken)", certificates.pause());
  await record("unpause (CertificateToken)", certificates.unpause());

  await journal.registerModel(hash("v1"), "models/v1");
  await record("registerModel", journal.registerModel(hash("v2"), "models/v2"));
  await record("deactivateModel", journal.deactivateModel(2));

  const [asHolder, asEmployer, asOracle] = [journal.connect(holder), journal.connect(employer), journal.connect(oracle)];
  /** Новий запит: 0 – створено, 1 – є згода, 2 – чекає на модель. */
  const prepare = async (steps: number) => {
    await asEmployer.createRequest(1, hash("purpose"));
    const id = await journal.requestCount();
    if (steps > 0) await asHolder.giveConsent(id);
    if (steps > 1) await asEmployer.submitScan(id, FORGED);
    return id;
  };
  await prepare(0);
  await record("createRequest", asEmployer.createRequest(1, hash("purpose")));
  await record("giveConsent", asHolder.giveConsent(await prepare(0)));
  await record("decline", asHolder.decline(await prepare(0)));
  await record("withdrawConsent", asHolder.withdrawConsent(await prepare(1)));
  await record("submitScan (хеш збігся)", asEmployer.submitScan(await prepare(1), ORIGINAL));
  await record("submitScan (хеш інший)", asEmployer.submitScan(await prepare(1), FORGED));
  await record("submitVerdict", asOracle.submitVerdict(await prepare(2), true, 9_100, 1, FORGED, REPORT));
  const stale = await prepare(0);
  await time.increase(8 * DAY);
  await record("expire", journal.expire(stale));
  await record("replaceOracle", journal.replaceOracle(oracle, other));
  await record("pause (VerificationJournal)", journal.pause());
  await record("unpause (VerificationJournal)", journal.unpause());
  return gas;
}

const SCENARIO = ["createRequest", "giveConsent", "submitScan (хеш інший)", "submitVerdict"];

async function main() {
  const results: Record<string, Record<string, number>> = {};
  for (const version of VERSIONS) results[version] = await measure(version);
  const [first, second, final] = VERSIONS.map((version) => results[version]!);

  console.log("Газ функцій (остаточна версія)");
  for (const [name, gas] of Object.entries(final!).sort((a, b) => b[1] - a[1])) {
    console.log(`  ${name.padEnd(30)} ${String(gas).padStart(9)}`);
  }
  console.log("\nОптимізації                  без пакування   за проєктом   остаточна    економія");
  const row = (name: string, x: number, y: number, z: number) =>
    console.log(`  ${name.padEnd(27)} ${String(x).padStart(12)} ${String(y).padStart(13)} ${String(z).padStart(11)} ${(100 * (1 - z / x)).toFixed(1).padStart(9)} %`);
  for (const name of [...SCENARIO, "decline", "deploy VerificationJournal"]) row(name, first![name]!, second![name]!, final![name]!);
  const sum = (gas: Record<string, number>) => SCENARIO.reduce((total, name) => total + gas[name]!, 0);
  row("перевірка разом", sum(first!), sum(second!), sum(final!));
  mkdirSync("reports", { recursive: true });
  writeFileSync("reports/gas.json", `${JSON.stringify(results, null, 2)}\n`);
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
