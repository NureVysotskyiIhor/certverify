/** Готує акаунт оракула: поповнює його і записує ключ у ../.env. Сам ключ на екран не виводиться. */
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { ethers } from "hardhat";
import { ensureFunds, isLive, loadContracts, roleAccount } from "./common";

async function main() {
  const oracle = roleAccount("oracle");
  const { journal } = await loadContracts();
  if (!(await journal.hasRole(await journal.ORACLE_ROLE(), oracle))) {
    throw new Error(`Адреса ${oracle.address} не має ролі оракула. Якщо ви задавали ORACLE_ADDRESS, впишіть його ключ у .env самостійно`);
  }
  await ensureFunds(oracle, 1_500_000n);
  const file = resolve(__dirname, "../../.env");
  const text = existsSync(file) ? readFileSync(file, "utf8") : "";
  const values: Record<string, string> = { ORACLE_PRIVATE_KEY: oracle.privateKey, NETWORK: isLive ? "sepolia" : "localhost" };
  let next = text;
  for (const [name, value] of Object.entries(values)) {
    const line = new RegExp(`^${name}=.*$`, "m");
    next = line.test(next) ? next.replace(line, `${name}=${value}`) : `${next.trimEnd()}\n${name}=${value}\n`;
  }
  writeFileSync(file, next);
  const balance = await ethers.provider.getBalance(oracle);
  console.log(`Оракул ${oracle.address}, баланс ${ethers.formatEther(balance)} ETH. Ключ записано у файл .env`);
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
