import type { Wallet } from "./useWallet";
import { sha256 } from "./format";

export interface Region { x: number; y: number; width: number; height: number; score: number }
export interface Factor { name: string; share: number; text: string }
export interface Report {
  requestId: number; modelVersion: number; model: string; inputHash: string; tampered: boolean; score: number; threshold: number;
  regions: Region[]; factors: Factor[]; firstQuality: number | null; lastQuality: number; width: number; height: number;
}
export interface Decision { report: Report; reportHash: string; image: string; scanHash: string }
type Action = "завантажити скан" | "переглянути";

async function check(response: Response): Promise<Response> {
  if (response.ok) return response;
  const body = await response.json().catch(() => null);
  throw new Error(typeof body?.detail === "string" ? body.detail : `Сервер відповів помилкою ${response.status}.`);
}

/** Замість пароля – підпис гаманця. Текст має збігатися з backend/app/auth.py. */
async function sign(wallet: Wallet, journal: string, action: Action, requestId: number): Promise<HeadersInit> {
  const time = Math.floor(Date.now() / 1000);
  const text = `CertVerify\nДія: ${action}\nЗапит: ${requestId}\nЧас: ${time}\nМережа: ${wallet.chainId}\nКонтракт: ${journal.toLowerCase()}`;
  return { "X-Timestamp": String(time), "X-Signature": await wallet.signer.signMessage(text) };
}

export async function uploadScan(wallet: Wallet, journal: string, requestId: number, file: File): Promise<string> {
  const headers = await sign(wallet, journal, "завантажити скан", requestId);
  const body = new FormData();
  body.append("file", file);
  return (await (await check(await fetch(`/api/requests/${requestId}/scan`, { method: "POST", headers, body }))).json()).sha256;
}

/** Завантажує звіт і скан та сам рахує їхні хеші: серверу на слово не віримо. */
export async function loadDecision(wallet: Wallet, journal: string, requestId: number): Promise<Decision> {
  const headers = await sign(wallet, journal, "переглянути", requestId);
  const [report, scan] = await Promise.all(["report", "scan"].map(async (part) =>
    (await check(await fetch(`/api/requests/${requestId}/${part}`, { headers }))).arrayBuffer()));
  return {
    report: JSON.parse(new TextDecoder().decode(report)), reportHash: await sha256(report!),
    image: URL.createObjectURL(new Blob([scan!], { type: "image/jpeg" })), scanHash: await sha256(scan!),
  };
}
