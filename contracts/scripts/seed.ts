/** Демонстраційні дані: заклад, версія моделі, два сертифікати і запит, на який власник ще не відповів. */
import { ethers } from "hardhat";
import { DAY, ensureFunds, issueOnce, loadContracts, roleAccount, sample, send, type Step } from "./common";
import { sha256 } from "./storage";

async function main() {
  const { registry, certificates, journal } = await loadContracts();
  const [institution, holder, employer] = [roleAccount("institution"), roleAccount("holder"), roleAccount("employer")];
  const steps: Step[] = [];
  await ensureFunds(institution, 400_000n);
  await ensureFunds(employer, 200_000n);

  console.log("Наповнення демонстраційними даними");
  if (!(await registry.isAccredited(institution))) {
    const { timestamp } = (await ethers.provider.getBlock("latest"))!;
    await send(steps, "accredit: акредитація закладу",
      registry.accredit(institution, timestamp + 365 * DAY, ethers.id("Навчальний центр, вигаданий заклад")));
  }
  if ((await journal.modelCount()) === 0n) {
    await send(steps, "registerModel: заглушка моделі", journal.registerModel(sha256("stub-model"), "stub"));
  }
  for (const name of ["00000_original", "00001_original"]) {
    await issueOnce(steps, certificates, institution, holder.address, sha256(sample(name)));
  }
  const tokenId = await certificates.tokenByScan(sha256(sample("00001_original")));
  await send(steps, "createRequest: запит без відповіді", journal.connect(employer).createRequest(tokenId, ethers.id("прийом на роботу")));
  console.log(`Сертифікатів: ${await certificates.certificateCount()}, запитів: ${await journal.requestCount()}`);
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
