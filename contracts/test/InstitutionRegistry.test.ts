import { loadFixture, time } from "@nomicfoundation/hardhat-network-helpers";
import { expect } from "chai";
import { ethers } from "hardhat";
import { DAY, deploySystem, hash } from "./fixtures";

const ACTIVE = 1n, SUSPENDED = 2n, REVOKED = 3n;

describe("InstitutionRegistry", () => {
  it("не приймає нульового адміністратора", async () => {
    const { registry } = await loadFixture(deploySystem);
    await expect(ethers.deployContract("InstitutionRegistry", [ethers.ZeroAddress])).to.be.revertedWithCustomError(registry, "ZeroAddress");
  });

  it("акредитує заклад, генерує подію і зберігає дані", async () => {
    const { registry, stranger } = await loadFixture(deploySystem);
    const until = (await time.latest()) + 30 * DAY;
    await expect(registry.accredit(stranger, until, hash("p"))).to.emit(registry, "InstitutionAccredited").withArgs(stranger, until, hash("p"));
    expect(await registry.institutionOf(stranger)).to.deep.equal([ACTIVE, until, hash("p")]);
  });

  it("акредитація діє в останню секунду строку і не діє в наступну", async () => {
    const { registry, stranger } = await loadFixture(deploySystem);
    const until = (await time.latest()) + DAY;
    await registry.accredit(stranger, until, hash("p"));
    await time.increaseTo(until);
    expect(await registry.isAccredited(stranger)).to.equal(true);
    await time.increaseTo(until + 1);
    expect(await registry.isAccredited(stranger)).to.equal(false);
  });

  it("відхиляє нульову адресу і строк, який уже минув", async () => {
    const { registry, stranger } = await loadFixture(deploySystem);
    const now = await time.latest();
    await expect(registry.accredit(ethers.ZeroAddress, now + DAY, hash("p"))).to.be.revertedWithCustomError(registry, "ZeroAddress");
    await expect(registry.accredit(stranger, now, hash("p"))).to.be.revertedWithCustomError(registry, "InvalidPeriod").withArgs(now);
  });

  it("продовжує діючу акредитацію", async () => {
    const { registry, institution } = await loadFixture(deploySystem);
    const until = (await time.latest()) + 900 * DAY;
    await registry.accredit(institution, until, hash("new"));
    expect((await registry.institutionOf(institution)).accreditedUntil).to.equal(until);
  });

  it("зупиняє і відновлює право видачі", async () => {
    const { registry, institution } = await loadFixture(deploySystem);
    await expect(registry.suspend(institution)).to.emit(registry, "InstitutionStatusChanged").withArgs(institution, SUSPENDED);
    expect(await registry.isAccredited(institution)).to.equal(false);
    await expect(registry.resume(institution)).to.emit(registry, "InstitutionStatusChanged").withArgs(institution, ACTIVE);
    expect(await registry.isAccredited(institution)).to.equal(true);
  });

  it("відкликана акредитація остаточна", async () => {
    const { registry, institution } = await loadFixture(deploySystem);
    await expect(registry.revokeAccreditation(institution)).to.emit(registry, "InstitutionStatusChanged").withArgs(institution, REVOKED);
    const again = registry.accredit(institution, (await time.latest()) + DAY, hash("p"));
    await expect(again).to.be.revertedWithCustomError(registry, "InvalidStatus").withArgs(institution, REVOKED);
    await expect(registry.revokeAccreditation(institution)).to.be.revertedWithCustomError(registry, "InvalidStatus");
  });

  it("відхиляє зміну статусу з невідповідного стану", async () => {
    const { registry, institution, stranger } = await loadFixture(deploySystem);
    await expect(registry.resume(institution)).to.be.revertedWithCustomError(registry, "InvalidStatus").withArgs(institution, ACTIVE);
    await expect(registry.suspend(stranger)).to.be.revertedWithCustomError(registry, "InvalidStatus").withArgs(stranger, 0n);
    await registry.suspend(institution);
    await registry.revokeAccreditation(institution); // відкликати можна і зупинений заклад
  });

  it("усі дії доступні лише акредитатору", async () => {
    const { registry, institution, stranger } = await loadFixture(deploySystem);
    const outsider = registry.connect(stranger);
    for (const call of [() => outsider.accredit(stranger, 1, hash("p")), () => outsider.suspend(institution),
      () => outsider.resume(institution), () => outsider.revokeAccreditation(institution)]) {
      await expect(call()).to.be.revertedWithCustomError(registry, "AccessControlUnauthorizedAccount").withArgs(stranger, await registry.ACCREDITOR_ROLE());
    }
  });
});
