import { time } from "@nomicfoundation/hardhat-network-helpers";
import { ethers } from "hardhat";

export const DAY = 86_400;
export const hash = (text: string) => ethers.id(text);
export const ORIGINAL = hash("original");
export const FORGED = hash("forged");
export const REPORT = hash("report");
export const STATES = ["None", "Requested", "Consented", "Declined", "Verified", "Revoked", "Analyzing", "Clean", "Suspicious", "Expired"] as const;
export type State = (typeof STATES)[number];
export const state = (name: State) => STATES.indexOf(name);

export async function deploySystem() {
  const [admin, institution, holder, employer, oracle, stranger] = await ethers.getSigners();
  const registry = await ethers.deployContract("InstitutionRegistry", [admin]);
  const certificates = await ethers.deployContract("CertificateToken", [registry, admin]);
  const journal = await ethers.deployContract("VerificationJournal", [certificates, admin, oracle]);
  await registry.accredit(institution, (await time.latest()) + 365 * DAY, hash("profile"));
  await certificates.connect(institution).issue(holder, ORIGINAL);
  await journal.registerModel(hash("model"), "models/v1");

  /** Створює запит і доводить його до потрібного стану лише дозволеними діями. */
  const requestIn = async (target: State): Promise<bigint> => {
    if (target === "None") return 999n;
    let tokenId = 1n;
    if (target === "Revoked") {
      await certificates.connect(institution).issue(holder, hash("to revoke"));
      tokenId = await certificates.certificateCount();
      await certificates.connect(institution).revoke(tokenId, hash("помилка"));
    }
    await journal.connect(employer).createRequest(tokenId, hash("purpose"));
    const id = await journal.requestCount();
    if (target === "Requested") return id;
    if (target === "Declined") await journal.connect(holder).decline(id);
    if (target === "Expired") {
      await time.increase(8 * DAY);
      await journal.expire(id);
    }
    if (target === "Declined" || target === "Expired") return id;
    await journal.connect(holder).giveConsent(id);
    if (target === "Consented") return id;
    await journal.connect(employer).submitScan(id, target === "Verified" ? ORIGINAL : FORGED);
    if (target === "Clean" || target === "Suspicious") {
      await journal.connect(oracle).submitVerdict(id, target === "Suspicious", 5_000, 1, FORGED, REPORT);
    }
    return id;
  };
  return { registry, certificates, journal, admin, institution, holder, employer, oracle, stranger, requestIn };
}
