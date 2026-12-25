/** Спільне для скриптів: адреси контрактів, акаунти ролей, надсилання транзакцій. */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import type { ContractTransactionResponse, HDNodeWallet, Wallet } from "ethers";
import { config, ethers, network } from "hardhat";

export const DAY = 86_400;
export const isLive = network.name === "sepolia";
/**
 * З жовтня 2026 року запис нових даних у Sepolia коштує в кілька разів більше газу, ніж у локальній мережі
 * (оновлення Glamsterdam, EIP-8037). Тому ціна газу стала і низька, а поповнення акаунтів – із множником.
 */
const LIVE_GAS_FACTOR = isLive ? 5n : 1n;
const livePrice = BigInt(config.networks.sepolia!.gasPrice as number);
async function feePerGas(): Promise<bigint> {
  if (isLive) return livePrice;
  const { maxFeePerGas, gasPrice } = await ethers.provider.getFeeData();
  return maxFeePerGas ?? gasPrice ?? 0n;
}
/** Для Sepolia: зупиняє роботу до першої транзакції, якщо мережа зараз дорожча за задану ціну газу. */
export async function checkGasPrice(): Promise<void> {
  if (!isLive) return;
  const base = (await ethers.provider.getBlock("latest"))!.baseFeePerGas ?? 0n;
  if (base * 2n > livePrice) {
    throw new Error(`Базова ціна газу зараз ${ethers.formatUnits(base, "gwei")} gwei. Зачекайте або задайте більшу SEPOLIA_GAS_PRICE_GWEI у .env`);
  }
}

/** Публічний вузол Sepolia – це кілька серверів, які можуть відставати на блок, тому чекаємо два підтвердження. */
export const CONFIRMATIONS = isLive ? 2 : 1;
export const STORAGE_PATH = resolve(__dirname, `../../storage/${network.name}`);
export const deploymentPath = (name = network.name) => resolve(__dirname, `../deployments/${name}.json`);
export const sample = (name: string) => readFileSync(resolve(__dirname, `../samples/${name}.jpg`));

export type Role = "institution" | "holder" | "employer" | "oracle";

/**
 * Тестові акаунти ролей виводяться з ключа розгортання: у .env потрібен лише один ключ.
 * Для справжньої системи так робити не можна – кожен учасник має мати власний ключ.
 */
export function roleAccount(role: Role): Wallet {
  const secret = isLive ? process.env.DEPLOYER_PRIVATE_KEY : "local";
  if (!secret) throw new Error("Не задано DEPLOYER_PRIVATE_KEY у файлі .env");
  const wallet = new ethers.Wallet(ethers.id(`certverify:${role}:${secret}`), ethers.provider);
  if (isLive) {
    const populate = wallet.populateTransaction.bind(wallet);
    wallet.populateTransaction = (tx) => populate({ ...tx, gasPrice: livePrice });
  }
  return wallet;
}

/** Поповнює акаунт ролі, якщо його баланс менший за вартість вказаної кількості газу з подвійним запасом. */
export async function ensureFunds(account: Wallet | HDNodeWallet, gas: bigint): Promise<void> {
  const needed = gas * LIVE_GAS_FACTOR * await feePerGas();
  if ((await ethers.provider.getBalance(account)) >= needed) return;
  const [deployer] = await ethers.getSigners();
  await (await deployer!.sendTransaction({ to: account.address, value: needed * 2n })).wait(CONFIRMATIONS);
}

export interface Step { action: string; gas: bigint; hash: string }

/** Надсилає транзакцію, чекає на підтвердження і друкує результат. */
export async function send(steps: Step[], action: string, tx: Promise<ContractTransactionResponse>) {
  const receipt = (await (await tx).wait(CONFIRMATIONS))!;
  steps.push({ action, gas: receipt.gasUsed, hash: receipt.hash });
  console.log(`  ${action.padEnd(38)} ${String(receipt.gasUsed).padStart(7)} газу  ${isLive ? receipt.hash : `${receipt.hash.slice(0, 14)}…`}`);
  return receipt;
}

export async function loadContracts() {
  await checkGasPrice();
  const d = JSON.parse(readFileSync(deploymentPath(), "utf8"));
  return {
    registry: await ethers.getContractAt("InstitutionRegistry", d.registry),
    certificates: await ethers.getContractAt("CertificateToken", d.certificates),
    journal: await ethers.getContractAt("VerificationJournal", d.journal),
  };
}

/** Видає сертифікат або повертає номер уже виданого: скрипти можна запускати повторно. */
export async function issueOnce(
  steps: Step[], certificates: Awaited<ReturnType<typeof loadContracts>>["certificates"],
  institution: Wallet, holder: string, scanHash: string,
): Promise<bigint> {
  const existing = await certificates.tokenByScan(scanHash);
  if (existing > 0n) return existing;
  await send(steps, "issue: видача сертифіката", certificates.connect(institution).issue(holder, scanHash));
  return certificates.tokenByScan(scanHash);
}
