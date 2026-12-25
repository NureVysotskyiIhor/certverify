import { loadFixture, time } from "@nomicfoundation/hardhat-network-helpers";
import { expect } from "chai";
import type { ContractTransactionResponse } from "ethers";
import { ethers } from "hardhat";
import { DAY, deploySystem, FORGED, hash, ORIGINAL, REPORT, state, STATES, type State } from "./fixtures";

type System = Awaited<ReturnType<typeof deploySystem>>;

/** Дозволені переходи: усе, чого тут немає, контракт має відхилити. */
const ACTIONS: Record<string, { from: State[]; call: (s: System, id: bigint) => Promise<ContractTransactionResponse> }> = {
  giveConsent: { from: ["Requested"], call: (s, id) => s.journal.connect(s.holder).giveConsent(id) },
  decline: { from: ["Requested"], call: (s, id) => s.journal.connect(s.holder).decline(id) },
  withdrawConsent: { from: ["Consented"], call: (s, id) => s.journal.connect(s.holder).withdrawConsent(id) },
  submitScan: { from: ["Consented"], call: (s, id) => s.journal.connect(s.employer).submitScan(id, ORIGINAL) },
  submitVerdict: { from: ["Analyzing"], call: (s, id) => s.journal.connect(s.oracle).submitVerdict(id, true, 1, 1, FORGED, REPORT) },
  expire: { from: ["Requested", "Consented", "Analyzing"], call: (s, id) => s.journal.expire(id) },
};

describe("VerificationJournal", () => {
  describe("Скінченний автомат", () => {
    for (const current of STATES) {
      it(`стан ${current}: недозволені дії відхиляються`, async () => {
        const system = await loadFixture(deploySystem);
        const id = await system.requestIn(current);
        expect((await system.journal.getRequest(id)).state).to.equal(state(current));
        for (const { from, call } of Object.values(ACTIONS)) {
          if (from.includes(current)) continue;
          await expect(call(system, id)).to.be.revertedWithCustomError(system.journal, "InvalidState").withArgs(id, state(current));
        }
      });
    }
  });

  describe("Запит і згода", () => {
    it("не приймає нульових адрес у конструкторі", async () => {
      const { journal, certificates, admin, oracle } = await loadFixture(deploySystem);
      const zero = ethers.ZeroAddress;
      for (const args of [[zero, admin, oracle], [certificates, zero, oracle], [certificates, admin, zero]] as const) {
        await expect(ethers.deployContract("VerificationJournal", [...args])).to.be.revertedWithCustomError(journal, "ZeroAddress");
      }
    });

    it("створює запит на існуючий сертифікат", async () => {
      const { journal, certificates, employer } = await loadFixture(deploySystem);
      await expect(journal.connect(employer).createRequest(1, hash("purpose")))
        .to.emit(journal, "RequestCreated").withArgs(1, 1, employer, hash("purpose"));
      const request = await journal.getRequest(1);
      expect(request.employer).to.equal(employer.address);
      expect(request.deadline).to.equal((await time.latest()) + 7 * DAY);
      await expect(journal.createRequest(5, hash("purpose"))).to.be.revertedWithCustomError(certificates, "ERC721NonexistentToken").withArgs(5);
    });

    it("згоду дає, відхиляє і скасовує лише власник", async () => {
      const { journal, employer, holder, requestIn } = await loadFixture(deploySystem);
      const [asked, agreed] = [await requestIn("Requested"), await requestIn("Consented")];
      const other = journal.connect(employer);
      for (const call of [() => other.giveConsent(asked), () => other.decline(asked), () => other.withdrawConsent(agreed)]) {
        await expect(call()).to.be.revertedWithCustomError(journal, "NotHolder").withArgs(employer);
      }
      await expect(journal.connect(holder).giveConsent(asked)).to.emit(journal, "ConsentGiven").withArgs(asked);
      await expect(journal.connect(holder).withdrawConsent(agreed)).to.emit(journal, "RequestDeclined").withArgs(agreed);
    });

    it("після скасування згоди скан подати не можна", async () => {
      const { journal, holder, employer, requestIn } = await loadFixture(deploySystem);
      const id = await requestIn("Consented");
      await journal.connect(holder).withdrawConsent(id);
      await expect(journal.connect(employer).submitScan(id, ORIGINAL)).to.be.revertedWithCustomError(journal, "InvalidState").withArgs(id, state("Declined"));
    });

    it("згоду можна дати в останню секунду строку, а через секунду – ні", async () => {
      const { journal, holder, requestIn } = await loadFixture(deploySystem);
      const [first, second] = [await requestIn("Requested"), await requestIn("Requested")];
      await time.setNextBlockTimestamp((await journal.getRequest(first)).deadline);
      await journal.connect(holder).giveConsent(first);
      const { deadline } = await journal.getRequest(second);
      await time.setNextBlockTimestamp(deadline + 1n);
      await expect(journal.connect(holder).giveConsent(second)).to.be.revertedWithCustomError(journal, "DeadlinePassed").withArgs(deadline);
    });
  });

  describe("Подання скана", () => {
    it("однаковий хеш одразу дає Verified, модель не потрібна", async () => {
      const { journal, employer, requestIn } = await loadFixture(deploySystem);
      const id = await requestIn("Consented");
      const tx = journal.connect(employer).submitScan(id, ORIGINAL);
      await expect(tx).to.emit(journal, "RequestCompleted").withArgs(id, state("Verified"));
      await expect(tx).not.to.emit(journal, "ScanSubmitted");
    });

    it("інший хеш передає запит моделі", async () => {
      const { journal, employer, requestIn } = await loadFixture(deploySystem);
      const id = await requestIn("Consented");
      await expect(journal.connect(employer).submitScan(id, FORGED)).to.emit(journal, "ScanSubmitted").withArgs(id, FORGED);
      expect((await journal.getRequest(id)).deadline).to.equal((await time.latest()) + DAY);
    });

    it("відкликаний сертифікат дає Revoked, навіть якщо хеш збігся", async () => {
      const { journal, certificates, institution, employer, requestIn } = await loadFixture(deploySystem);
      const id = await requestIn("Consented");
      await certificates.connect(institution).revoke(1, hash("помилка"));
      await expect(journal.connect(employer).submitScan(id, ORIGINAL)).to.emit(journal, "RequestCompleted").withArgs(id, state("Revoked"));
    });

    it("скан подає лише роботодавець, вчасно і з непорожнім хешем", async () => {
      const { journal, employer, stranger, requestIn } = await loadFixture(deploySystem);
      const id = await requestIn("Consented");
      await expect(journal.connect(stranger).submitScan(id, ORIGINAL)).to.be.revertedWithCustomError(journal, "NotEmployer").withArgs(stranger);
      await expect(journal.connect(employer).submitScan(id, ethers.ZeroHash)).to.be.revertedWithCustomError(journal, "EmptyHash");
      await time.increase(8 * DAY);
      await expect(journal.connect(employer).submitScan(id, ORIGINAL)).to.be.revertedWithCustomError(journal, "DeadlinePassed");
    });
  });

  describe("Рішення оракула", () => {
    it("зберігає результат, версію моделі та хеш вхідних даних", async () => {
      const { journal, oracle, requestIn } = await loadFixture(deploySystem);
      const id = await requestIn("Analyzing");
      await expect(journal.connect(oracle).submitVerdict(id, true, 9_100, 1, FORGED, REPORT))
        .to.emit(journal, "VerdictSubmitted").withArgs(id, true, 9_100, 1, FORGED, REPORT);
      const request = await journal.getRequest(id);
      expect([request.state, request.scoreBps, request.modelVersion, request.scanHash, request.reportHash])
        .to.deep.equal([BigInt(state("Suspicious")), 9_100n, 1n, FORGED, REPORT]);
    });

    it("якщо правки не знайдено, стан Clean, а не Verified", async () => {
      const { journal, oracle, requestIn } = await loadFixture(deploySystem);
      const id = await requestIn("Analyzing");
      await journal.connect(oracle).submitVerdict(id, false, 700, 1, FORGED, REPORT);
      expect((await journal.getRequest(id)).state).to.equal(state("Clean"));
    });

    it("записує рішення лише оракул", async () => {
      const { journal, admin, requestIn } = await loadFixture(deploySystem);
      const id = await requestIn("Analyzing");
      await expect(journal.connect(admin).submitVerdict(id, true, 1, 1, FORGED, REPORT))
        .to.be.revertedWithCustomError(journal, "AccessControlUnauthorizedAccount").withArgs(admin, await journal.ORACLE_ROLE());
    });

    it("друге рішення для того самого запиту відхиляється", async () => {
      const { journal, oracle, requestIn } = await loadFixture(deploySystem);
      const id = await requestIn("Suspicious");
      await expect(journal.connect(oracle).submitVerdict(id, false, 1, 1, FORGED, REPORT))
        .to.be.revertedWithCustomError(journal, "InvalidState").withArgs(id, state("Suspicious"));
    });

    it("відхиляє чужий файл, невідому модель, порожній звіт і ймовірність понад 100 %", async () => {
      const { journal, oracle, requestIn } = await loadFixture(deploySystem);
      const id = await requestIn("Analyzing");
      const asOracle = journal.connect(oracle);
      await expect(asOracle.submitVerdict(id, true, 1, 1, ORIGINAL, REPORT)).to.be.revertedWithCustomError(journal, "InputHashMismatch").withArgs(FORGED, ORIGINAL);
      await expect(asOracle.submitVerdict(id, true, 1, 2, FORGED, REPORT)).to.be.revertedWithCustomError(journal, "UnknownModel").withArgs(2);
      await expect(asOracle.submitVerdict(id, true, 1, 1, FORGED, ethers.ZeroHash)).to.be.revertedWithCustomError(journal, "EmptyHash");
      await expect(asOracle.submitVerdict(id, true, 10_001, 1, FORGED, REPORT)).to.be.revertedWithCustomError(journal, "InvalidScore").withArgs(10_001);
      await asOracle.submitVerdict(id, true, 10_000, 1, FORGED, REPORT); // рівно 100 % – дозволено
    });

    it("рішення після строку відхиляється, запит можна закрити", async () => {
      const { journal, oracle, stranger, requestIn } = await loadFixture(deploySystem);
      const id = await requestIn("Analyzing");
      const { deadline } = await journal.getRequest(id);
      await time.setNextBlockTimestamp(deadline);
      await expect(journal.expire(id)).to.be.revertedWithCustomError(journal, "DeadlineNotReached").withArgs(deadline);
      await time.setNextBlockTimestamp(deadline + 1n);
      await expect(journal.connect(oracle).submitVerdict(id, true, 1, 1, FORGED, REPORT)).to.be.revertedWithCustomError(journal, "DeadlinePassed");
      await expect(journal.connect(stranger).expire(id)).to.emit(journal, "RequestExpired").withArgs(id);
    });
  });

  describe("Моделі, оракул і зупинка", () => {
    it("реєструє версії моделі й вимикає стару", async () => {
      const { journal, oracle, requestIn } = await loadFixture(deploySystem);
      const id = await requestIn("Analyzing");
      await expect(journal.registerModel(hash("v2"), "models/v2")).to.emit(journal, "ModelRegistered").withArgs(2, hash("v2"), "models/v2");
      await expect(journal.deactivateModel(1)).to.emit(journal, "ModelDeactivated").withArgs(1);
      const model = await journal.getModel(1);
      expect([model.active, model.modelHash, model.uri]).to.deep.equal([false, hash("model"), "models/v1"]);
      await expect(journal.connect(oracle).submitVerdict(id, true, 1, 1, FORGED, REPORT)).to.be.revertedWithCustomError(journal, "UnknownModel");
      await journal.connect(oracle).submitVerdict(id, true, 1, 2, FORGED, REPORT);
      await expect(journal.deactivateModel(1)).to.be.revertedWithCustomError(journal, "UnknownModel").withArgs(1);
      await expect(journal.registerModel(ethers.ZeroHash, "")).to.be.revertedWithCustomError(journal, "EmptyHash");
    });

    it("після заміни оракула старий ключ не працює, новий працює", async () => {
      const { journal, oracle, stranger, requestIn } = await loadFixture(deploySystem);
      const id = await requestIn("Analyzing");
      await expect(journal.replaceOracle(oracle, stranger)).to.emit(journal, "OracleReplaced").withArgs(oracle, stranger);
      await expect(journal.connect(oracle).submitVerdict(id, false, 1, 1, FORGED, REPORT)).to.be.revertedWithCustomError(journal, "AccessControlUnauthorizedAccount");
      await journal.connect(stranger).submitVerdict(id, true, 1, 1, FORGED, REPORT);
      await expect(journal.replaceOracle(oracle, stranger)).to.be.revertedWithCustomError(journal, "NotOracle").withArgs(oracle);
      await expect(journal.replaceOracle(stranger, ethers.ZeroAddress)).to.be.revertedWithCustomError(journal, "ZeroAddress");
    });

    it("адміністративні дії недоступні стороннім", async () => {
      const { journal, oracle, stranger } = await loadFixture(deploySystem);
      const outsider = journal.connect(stranger);
      for (const call of [() => outsider.registerModel(hash("x"), ""), () => outsider.deactivateModel(1),
        () => outsider.replaceOracle(oracle, stranger), () => outsider.pause(), () => outsider.unpause()]) {
        await expect(call()).to.be.revertedWithCustomError(journal, "AccessControlUnauthorizedAccount");
      }
    });

    it("пауза зупиняє перевірки та оракул, але власник може відмовити", async () => {
      const { journal, holder, employer, oracle, requestIn } = await loadFixture(deploySystem);
      const [asked, agreed, analyzed] = [await requestIn("Requested"), await requestIn("Consented"), await requestIn("Analyzing")];
      await journal.pause();
      for (const call of [() => journal.createRequest(1, hash("p")), () => journal.connect(holder).giveConsent(asked),
        () => journal.connect(employer).submitScan(agreed, ORIGINAL),
        () => journal.connect(oracle).submitVerdict(analyzed, true, 1, 1, FORGED, REPORT)]) {
        await expect(call()).to.be.revertedWithCustomError(journal, "EnforcedPause");
      }
      await journal.connect(holder).decline(asked);
      await journal.connect(holder).withdrawConsent(agreed);
      await journal.unpause();
      await journal.connect(oracle).submitVerdict(analyzed, true, 1, 1, FORGED, REPORT);
    });
  });

  it("запити читаються сторінками, не більше 50", async () => {
    const { journal, employer } = await loadFixture(deploySystem);
    expect(await journal.getRequests(0, 10)).to.have.length(0);
    for (let i = 0; i < 52; i++) await journal.connect(employer).createRequest(1, hash(`p${i}`));
    expect(await journal.getRequests(0, 1_000)).to.have.length(50);
    expect(await journal.getRequests(51, 50)).to.have.length(2);
    expect(await journal.getRequests(53, 50)).to.have.length(0);
    expect(await journal.getRequests(1, 3)).to.have.length(3);
  });
});
