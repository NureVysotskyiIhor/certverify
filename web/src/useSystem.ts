import type { ContractTransactionResponse, EventLog } from "ethers";
import { useCallback, useEffect, useMemo, useState } from "react";
import { contractsFor, deploymentFor, type Certificate, type ContractName, type Contracts, type Model, type Request } from "./contracts";
import { explainError } from "./errors";
import type { Wallet } from "./useWallet";

export interface Roles { accredited: boolean; accreditor: boolean; modelAdmin: boolean; pauser: boolean }
export interface Snapshot { certificates: Certificate[]; requests: Request[]; models: Model[]; roles: Roles; paused: boolean; now: number }
export interface TxStatus { label: string; status: "wallet" | "pending" | "done" | "error"; hash?: string; message?: string }
export type Send = (label: string, contract: ContractName, method: string, ...args: unknown[]) => Promise<boolean>;

const LOG_RANGE = 9_000; // публічні вузли обмежують кількість блоків в одному запиті
const PAGE = 50;

interface Logs { certificates: EventLog[]; revoked: EventLog[]; results: EventLog[]; next: number }

async function readRequests(contracts: Contracts, logs: Logs): Promise<Request[]> {
  const total = Number(await contracts.journal.requestCount!());
  const holders = new Map(logs.certificates.map((log) => [Number(log.args.tokenId), log.args.holder as string]));
  const results = new Map(logs.results.map((log) => [Number(log.args.requestId), log]));
  const requests: Request[] = [];
  for (let first = 1; first <= total; first += PAGE) {
    const page = await contracts.journal.getRequests!(first, PAGE);
    page.forEach((r: any, index: number) => {
      const id = first + index, tokenId = Number(r.tokenId), result = results.get(id);
      requests.push({
        id, tokenId, employer: r.employer, holder: holders.get(tokenId) ?? "", deadline: Number(r.deadline), state: Number(r.state),
        scoreBps: Number(r.scoreBps), modelVersion: Number(r.modelVersion), scanHash: r.scanHash, reportHash: r.reportHash,
        resultTx: result?.transactionHash, resultBlock: result?.blockNumber,
      });
    });
  }
  return requests.reverse();
}

async function readModels(contracts: Contracts): Promise<Model[]> {
  const count = Number(await contracts.journal.modelCount!());
  const versions = Array.from({ length: count }, (_, index) => index + 1);
  return Promise.all(versions.map(async (version) => {
    const model = await contracts.journal.getModel!(version);
    return { version, hash: model.modelHash, uri: model.uri, active: model.active };
  }));
}

/** Увесь стан читається з ланцюга. Подія будь-якого контракту оновлює сторінку. */
export function useSystem(wallet: Wallet | null) {
  const deployment = wallet ? deploymentFor(wallet.chainId) : undefined;
  const contracts = useMemo(() => (wallet && deployment ? contractsFor(deployment, wallet.signer) : null), [wallet, deployment]);
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [tx, setTx] = useState<TxStatus | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    setSnapshot(null);
    if (!contracts || !wallet || !deployment) return;
    const { registry, certificates, journal } = contracts;
    const logs: Logs = { certificates: [], revoked: [], results: [], next: deployment.block };
    let active = true;

    const load = async () => {
      const latest = await wallet.provider.getBlockNumber();
      while (logs.next <= latest) {
        const to = Math.min(logs.next + LOG_RANGE, latest);
        const [issued, revoked, completed, verdicts] = await Promise.all([
          certificates.queryFilter("CertificateIssued", logs.next, to), certificates.queryFilter("CertificateRevoked", logs.next, to),
          journal.queryFilter("RequestCompleted", logs.next, to), journal.queryFilter("VerdictSubmitted", logs.next, to)]) as EventLog[][];
        if (!active) return;
        logs.certificates.push(...issued!);
        logs.revoked.push(...revoked!);
        logs.results.push(...completed!, ...verdicts!);
        logs.next = to + 1;
      }
      const role = async (contract: typeof registry, name: string) => contract.hasRole!(await contract[name]!(), wallet.address) as Promise<boolean>;
      const [accredited, accreditor, modelAdmin, pauser, paused, requests, models, block] = await Promise.all([
        registry.isAccredited!(wallet.address), role(registry, "ACCREDITOR_ROLE"), role(journal, "MODEL_ADMIN_ROLE"),
        role(journal, "PAUSER_ROLE"), journal.paused!(), readRequests(contracts, logs), readModels(contracts), wallet.provider.getBlock("latest")]);
      if (!active) return;
      const gone = new Set(logs.revoked.map((log) => Number(log.args.tokenId)));
      setSnapshot({
        requests, models, paused, roles: { accredited, accreditor, modelAdmin, pauser },
        now: Math.max(block?.timestamp ?? 0, Math.floor(Date.now() / 1000)),
        certificates: logs.certificates.map((log) => ({
          id: Number(log.args.tokenId), issuer: log.args.issuer, holder: log.args.holder, scanHash: log.args.scanHash,
          revoked: gone.has(Number(log.args.tokenId)), tx: log.transactionHash,
        })).reverse(),
      });
      setLoadError(null);
    };

    let queue = Promise.resolve();
    const update = () => {
      queue = queue.then(() => (active ? load() : undefined)).catch((error) => { if (active) setLoadError(explainError(error)); });
    };
    update();
    const all = [registry, certificates, journal];
    for (const contract of all) void contract.on("*", update);
    return () => {
      active = false;
      for (const contract of all) void contract.removeAllListeners();
    };
  }, [contracts, wallet, deployment, refresh]);

  /** Спершу перевіряє виклик без транзакції: так відмова контракту видна до оплати газу. */
  const send: Send = useCallback(async (label, contract, method, ...args) => {
    if (!contracts) return false;
    let hash: string | undefined;
    try {
      setTx({ label, status: "wallet" });
      const call = contracts[contract].getFunction(method);
      await call.staticCall(...args);
      const response = (await call(...args)) as ContractTransactionResponse;
      hash = response.hash;
      setTx({ label, status: "pending", hash });
      await response.wait();
      setTx({ label, status: "done", hash });
      return true;
    } catch (error) {
      setTx({ label, status: "error", hash, message: explainError(error) });
      return false;
    }
  }, [contracts]);

  return { deployment, snapshot, tx, loadError, send, setTx, reload: () => setRefresh((n) => n + 1) };
}
