import { loadFixture, time } from "@nomicfoundation/hardhat-network-helpers";
import { expect } from "chai";
import { ethers } from "hardhat";
import { DAY, deploySystem, hash, ORIGINAL } from "./fixtures";

describe("CertificateToken", () => {
  it("не приймає нульових адрес у конструкторі", async () => {
    const { certificates, registry, admin } = await loadFixture(deploySystem);
    for (const args of [[ethers.ZeroAddress, admin], [registry, ethers.ZeroAddress]] as const) {
      await expect(ethers.deployContract("CertificateToken", [...args])).to.be.revertedWithCustomError(certificates, "ZeroAddress");
    }
  });

  it("видає сертифікат: власник, хеш, події", async () => {
    const { certificates, institution, holder } = await loadFixture(deploySystem);
    const tx = certificates.connect(institution).issue(holder, hash("second"));
    await expect(tx).to.emit(certificates, "CertificateIssued").withArgs(2, institution, holder, hash("second"));
    await expect(tx).to.emit(certificates, "Locked").withArgs(2);
    expect(await certificates.ownerOf(2)).to.equal(holder.address);
    expect(await certificates.tokenByScan(hash("second"))).to.equal(2);
    expect(await certificates.certificateOf(2)).to.deep.equal([institution.address, await time.latest(), false, hash("second")]);
  });

  it("не дає видати сертифікат без акредитації, після зупинки та після строку", async () => {
    const { certificates, registry, institution, holder, stranger } = await loadFixture(deploySystem);
    await expect(certificates.connect(stranger).issue(holder, hash("x")))
      .to.be.revertedWithCustomError(certificates, "InstitutionNotAccredited").withArgs(stranger);
    await registry.suspend(institution);
    await expect(certificates.connect(institution).issue(holder, hash("x"))).to.be.revertedWithCustomError(certificates, "InstitutionNotAccredited");
    await registry.resume(institution);
    await time.increase(366 * DAY);
    await expect(certificates.connect(institution).issue(holder, hash("x"))).to.be.revertedWithCustomError(certificates, "InstitutionNotAccredited");
  });

  it("не дає видати той самий файл двічі і порожній хеш", async () => {
    const { certificates, institution, holder } = await loadFixture(deploySystem);
    const issuer = certificates.connect(institution);
    await expect(issuer.issue(holder, ORIGINAL)).to.be.revertedWithCustomError(certificates, "DuplicateScan").withArgs(ORIGINAL, 1);
    await expect(issuer.issue(holder, ethers.ZeroHash)).to.be.revertedWithCustomError(certificates, "EmptyHash");
    await expect(issuer.issue(ethers.ZeroAddress, hash("x"))).to.be.revertedWithCustomError(certificates, "ERC721InvalidReceiver");
  });

  it("сертифікат не можна передати жодним способом", async () => {
    const { certificates, holder, stranger } = await loadFixture(deploySystem);
    const owner = certificates.connect(holder);
    await expect(owner.transferFrom(holder, stranger, 1)).to.be.revertedWithCustomError(certificates, "NonTransferable");
    await expect(owner["safeTransferFrom(address,address,uint256)"](holder, stranger, 1)).to.be.revertedWithCustomError(certificates, "NonTransferable");
    await owner.approve(stranger, 1);
    await expect(certificates.connect(stranger).transferFrom(holder, stranger, 1)).to.be.revertedWithCustomError(certificates, "NonTransferable");
    expect(await certificates.ownerOf(1)).to.equal(holder.address);
  });

  it("відкликати може лише заклад-видавець і лише один раз", async () => {
    const { certificates, institution, holder } = await loadFixture(deploySystem);
    await expect(certificates.connect(holder).revoke(1, hash("r"))).to.be.revertedWithCustomError(certificates, "NotIssuer").withArgs(holder);
    await expect(certificates.connect(institution).revoke(1, hash("r"))).to.emit(certificates, "CertificateRevoked").withArgs(1, hash("r"));
    expect((await certificates.certificateOf(1)).revoked).to.equal(true);
    await expect(certificates.connect(institution).revoke(1, hash("r"))).to.be.revertedWithCustomError(certificates, "AlreadyRevoked").withArgs(1);
  });

  it("пауза зупиняє видачу, але не відкликання", async () => {
    const { certificates, institution, holder, stranger } = await loadFixture(deploySystem);
    await expect(certificates.connect(stranger).pause()).to.be.revertedWithCustomError(certificates, "AccessControlUnauthorizedAccount");
    await expect(certificates.connect(stranger).unpause()).to.be.revertedWithCustomError(certificates, "AccessControlUnauthorizedAccount");
    await expect(certificates.pause()).to.emit(certificates, "Paused");
    await expect(certificates.connect(institution).issue(holder, hash("x"))).to.be.revertedWithCustomError(certificates, "EnforcedPause");
    await certificates.connect(institution).revoke(1, hash("r"));
    await certificates.unpause();
    await certificates.connect(institution).issue(holder, hash("x"));
  });

  it("підтримує ERC-721 та ERC-5192, для неіснуючого номера повертає помилку", async () => {
    const { certificates } = await loadFixture(deploySystem);
    for (const id of ["0x01ffc9a7", "0x80ac58cd", "0xb45a3c0e"]) expect(await certificates.supportsInterface(id)).to.equal(true);
    expect(await certificates.supportsInterface("0xffffffff")).to.equal(false);
    expect(await certificates.locked(1)).to.equal(true);
    await expect(certificates.locked(9)).to.be.revertedWithCustomError(certificates, "ERC721NonexistentToken");
    await expect(certificates.certificateOf(9)).to.be.revertedWithCustomError(certificates, "ERC721NonexistentToken");
  });
});
