/** Розгортає три контракти, видає роль оракула і зберігає адреси. */
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";
import { ethers, network } from "hardhat";
import { checkGasPrice, CONFIRMATIONS, deploymentPath, roleAccount } from "./common";
import { exportAbi, exportDeployment } from "./export";

async function main() {
  const [deployer] = await ethers.getSigners();
  if (!deployer) throw new Error("Не задано DEPLOYER_PRIVATE_KEY у файлі .env");
  const oracle = ethers.getAddress(process.env.ORACLE_ADDRESS || roleAccount("oracle").address);
  const balance = await ethers.provider.getBalance(deployer);
  console.log(`Мережа ${network.name}, акаунт ${deployer.address}, баланс ${ethers.formatEther(balance)} ETH`);

  await checkGasPrice();

  const registry = await ethers.deployContract("InstitutionRegistry", [deployer.address]);
  const block = (await registry.deploymentTransaction()!.wait(CONFIRMATIONS))!.blockNumber;
  console.log(`InstitutionRegistry  ${await registry.getAddress()}`);
  const certificates = await ethers.deployContract("CertificateToken", [await registry.getAddress(), deployer.address]);
  await certificates.deploymentTransaction()!.wait(CONFIRMATIONS);
  console.log(`CertificateToken     ${await certificates.getAddress()}`);
  const journal = await ethers.deployContract("VerificationJournal", [await certificates.getAddress(), deployer.address, oracle]);
  await journal.deploymentTransaction()!.wait(CONFIRMATIONS);
  console.log(`VerificationJournal  ${await journal.getAddress()}`);
  console.log(`Оракул               ${oracle}`);

  const file = deploymentPath();
  mkdirSync(dirname(file), { recursive: true });
  const deployment = {
    registry: await registry.getAddress(), certificates: await certificates.getAddress(), journal: await journal.getAddress(), block,
  };
  writeFileSync(file, `${JSON.stringify({ ...deployment, admin: deployer.address, oracle }, null, 2)}\n`);
  await exportAbi();
  exportDeployment(network.config.chainId ?? 31337, deployment);
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
