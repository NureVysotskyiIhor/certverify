import { loadFixture } from "@nomicfoundation/hardhat-network-helpers";
import { expect } from "chai";
import { sample } from "../scripts/common";
import { processPending, processRequest, STUB_CLEAN, STUB_TAMPERED } from "../scripts/oracle";
import { IntegrityError, sha256, Storage } from "../scripts/storage";
import { deploySystem, hash, state } from "./fixtures";

const [original, forged] = [sample("00000_original"), sample("00000_name_replace")];

/** Система зі справжніми файлами: сертифікат видано на оригінал зі зразків. */
async function deployWithFiles() {
  const system = await deploySystem();
  const { certificates, journal, institution, holder, employer } = system;
  await certificates.connect(institution).issue(holder, sha256(original));
  const tokenId = await certificates.tokenByScan(sha256(original));
  const submit = async (storage: Storage, scan: Uint8Array) => {
    await journal.connect(employer).createRequest(tokenId, hash("purpose"));
    const id = await journal.requestCount();
    await journal.connect(holder).giveConsent(id);
    await journal.connect(employer).submitScan(id, await storage.putScan(id, scan));
    return id;
  };
  return { ...system, submit };
}

describe("Взаємодія контрактів, сховища та оракула", () => {
  let storage: Storage;
  beforeEach(async () => { storage = await Storage.open(); });
  afterEach(() => storage.close());

  it("справжній скан: від видачі до Verified", async () => {
    const { journal, submit } = await loadFixture(deployWithFiles);
    expect((await journal.getRequest(await submit(storage, original))).state).to.equal(state("Verified"));
  });

  it("відредагований скан: сховище, оракул, рішення і звіт, який збігається з хешем у ланцюгу", async () => {
    const { journal, oracle, submit } = await loadFixture(deployWithFiles);
    const id = await submit(storage, forged);
    await processRequest(journal, oracle, storage, id, 1n, STUB_TAMPERED);
    const request = await journal.getRequest(id);
    expect(request.state).to.equal(state("Suspicious"));
    expect(JSON.parse(await storage.getReport(id, request.reportHash))).to.include({ inputHash: sha256(forged), tampered: true, score: 0.91 });
  });

  it("справжній файл проходить перевірку цілісності, підмінений – ні", async () => {
    const { journal, submit } = await loadFixture(deployWithFiles);
    const id = await submit(storage, forged);
    const { scanHash } = await journal.getRequest(id);
    expect(sha256(await storage.getScan(id, scanHash))).to.equal(scanHash);
    await storage.db.query("UPDATE scans SET content = $1 WHERE request_id = $2", [original, id]);
    await expect(storage.getScan(id, scanHash)).to.be.rejectedWith(IntegrityError, "Скан підмінено");
  });

  it("оракул не надсилає рішення, якщо файл підмінено або його немає", async () => {
    const { journal, oracle, submit } = await loadFixture(deployWithFiles);
    const [changed, missing] = [await submit(storage, forged), await submit(storage, forged)];
    await storage.db.query("UPDATE scans SET content = $1 WHERE request_id = $2", [original, changed]);
    await storage.db.query("DELETE FROM scans WHERE request_id = $1", [missing]);
    const lines: string[] = [];
    expect(await processPending(journal, oracle, storage, STUB_TAMPERED, (line) => lines.push(line))).to.equal(0);
    expect(lines).to.have.length(2);
    for (const id of [changed, missing]) expect((await journal.getRequest(id)).state).to.equal(state("Analyzing"));
  });

  it("повторний запуск оракула не дублює рішень", async () => {
    const { journal, oracle, submit } = await loadFixture(deployWithFiles);
    const id = await submit(storage, forged);
    expect(await processPending(journal, oracle, storage, STUB_CLEAN)).to.equal(1);
    expect(await processPending(journal, oracle, storage, STUB_TAMPERED)).to.equal(0);
    expect((await journal.getRequest(id)).state).to.equal(state("Clean"));
  });

  it("змінений звіт виявляється, прострочений скан видаляється", async () => {
    const hashOnChain = await storage.putReport(1n, "{\"tampered\":true}");
    await storage.db.query("UPDATE reports SET content = $1 WHERE request_id = 1", ["{\"tampered\":false}"]);
    await expect(storage.getReport(1n, hashOnChain)).to.be.rejectedWith(IntegrityError, "змінено");
    await expect(storage.getReport(2n, hashOnChain)).to.be.rejectedWith(IntegrityError, "немає");
    const scanHash = await storage.putScan(1n, forged);
    expect(await storage.deleteExpired()).to.equal(0);
    await storage.db.query("UPDATE scans SET delete_after = now() - interval '1 second'");
    expect(await storage.deleteExpired()).to.equal(1);
    await expect(storage.getScan(1n, scanHash)).to.be.rejectedWith(IntegrityError, "немає");
  });
});
