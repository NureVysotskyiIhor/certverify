import { Contract, type ContractRunner, type Eip1193Provider } from "ethers";
import abi from "./generated/abi.json";
import deployments from "./generated/deployments.json";

declare global {
  interface Window {
    ethereum?: Eip1193Provider & {
      on(event: string, listener: (...args: never[]) => void): void;
      removeListener(event: string, listener: (...args: never[]) => void): void;
    };
  }
}

export interface Deployment { registry: string; certificates: string; journal: string; block: number }

export const SEPOLIA = 11155111;
const NETWORKS: Record<number, string> = { [SEPOLIA]: "Sepolia", 31337: "Локальна мережа" };
export const networkName = (chainId: number) => NETWORKS[chainId] ?? `мережа ${chainId}`;
export const deploymentFor = (chainId: number) => (deployments as Record<string, Deployment>)[chainId];
export const txUrl = (chainId: number, hash: string) => (chainId === SEPOLIA ? `https://sepolia.etherscan.io/tx/${hash}` : undefined);

export type ContractName = "registry" | "certificates" | "journal";
export type Contracts = Record<ContractName, Contract>;

export const contractsFor = (deployment: Deployment, runner: ContractRunner): Contracts => ({
  registry: new Contract(deployment.registry, abi.InstitutionRegistry, runner),
  certificates: new Contract(deployment.certificates, abi.CertificateToken, runner),
  journal: new Contract(deployment.journal, abi.VerificationJournal, runner),
});

export enum State { None, Requested, Consented, Declined, Verified, Revoked, Analyzing, Clean, Suspicious, Expired }

export const STATE_TEXT: Record<State, string> = {
  [State.None]: "Не існує", [State.Requested]: "Очікує згоди власника", [State.Consented]: "Згоду надано, потрібен скан",
  [State.Declined]: "Власник відмовив", [State.Verified]: "Справжній: файл збігся", [State.Revoked]: "Сертифікат відкликано",
  [State.Analyzing]: "Модель аналізує скан", [State.Clean]: "Слідів правки не знайдено", [State.Suspicious]: "Знайдено сліди правки",
  [State.Expired]: "Строк минув",
};
export const STATE_TONE: Record<State, "good" | "bad" | "wait" | "none"> = {
  [State.None]: "none", [State.Requested]: "wait", [State.Consented]: "wait", [State.Declined]: "none", [State.Verified]: "good",
  [State.Revoked]: "bad", [State.Analyzing]: "wait", [State.Clean]: "wait", [State.Suspicious]: "bad", [State.Expired]: "none",
};

export interface Certificate { id: number; issuer: string; holder: string; scanHash: string; revoked: boolean; tx: string }
export interface Request {
  id: number; tokenId: number; employer: string; holder: string; deadline: number; state: State; scoreBps: number;
  modelVersion: number; scanHash: string; reportHash: string; resultTx?: string; resultBlock?: number;
}
export interface Model { version: number; hash: string; uri: string; active: boolean }
