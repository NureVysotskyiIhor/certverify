/** Публікує вихідний код розгорнутих контрактів в Etherscan. */
import { readFileSync } from "node:fs";
import { run } from "hardhat";
import { deploymentPath } from "./common";

async function main() {
  const d = JSON.parse(readFileSync(deploymentPath(), "utf8"));
  const contracts: [string, unknown[]][] = [
    [d.registry, [d.admin]],
    [d.certificates, [d.registry, d.admin]],
    [d.journal, [d.certificates, d.admin, d.oracle]],
  ];
  for (const [address, constructorArguments] of contracts) {
    try {
      await run("verify:verify", { address, constructorArguments });
    } catch (error) {
      console.error(`${address}: ${(error as Error).message}`);
      process.exitCode = 1;
    }
  }
}

main();
