/** Передає ABI та адреси серверу й інтерфейсу. */
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { artifacts } from "hardhat";

const NAMES = ["InstitutionRegistry", "CertificateToken", "VerificationJournal"];
const ABI = resolve(__dirname, "../abi");
const WEB = resolve(__dirname, "../../web/src/generated");

export async function exportAbi(): Promise<void> {
  mkdirSync(ABI, { recursive: true });
  mkdirSync(WEB, { recursive: true });
  const all: Record<string, unknown> = {};
  for (const name of NAMES) {
    all[name] = (await artifacts.readArtifact(name)).abi;
    writeFileSync(resolve(ABI, `${name}.json`), `${JSON.stringify(all[name])}\n`);
  }
  writeFileSync(resolve(WEB, "abi.json"), `${JSON.stringify(all)}\n`);
}

export function exportDeployment(chainId: number, deployment: object): void {
  mkdirSync(WEB, { recursive: true });
  const file = resolve(WEB, "deployments.json");
  const known = existsSync(file) ? JSON.parse(readFileSync(file, "utf8")) : {};
  writeFileSync(file, `${JSON.stringify({ ...known, [chainId]: deployment }, null, 2)}\n`);
}
