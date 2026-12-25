import { useState, type ReactNode } from "react";
import { STATE_TEXT, STATE_TONE, txUrl, type Request } from "./contracts";
import { sha256, short } from "./format";

export function TxLink({ chainId, hash, children }: { chainId: number; hash: string; children?: ReactNode }) {
  const href = txUrl(chainId, hash);
  const text = children ?? short(hash);
  return href ? <a href={href} target="_blank" rel="noreferrer" title={hash}>{text}</a> : <code title={hash}>{text}</code>;
}

export const StateBadge = ({ request }: { request: Request }) => (
  <span className={`badge ${STATE_TONE[request.state]}`}>{STATE_TEXT[request.state]}</span>
);

export const Address = ({ value, own }: { value: string; own?: boolean }) => <code title={value}>{own ? "ви" : short(value)}</code>;

/** Вибір файлу: хеш рахується в браузері, сам файл нікуди не надсилається. */
export function FilePicker({ label, onPick }: { label: string; onPick(file: File | null, hash: string): void }) {
  const [hash, setHash] = useState("");
  async function pick(file: File | null) {
    const value = file ? await sha256(await file.arrayBuffer()) : "";
    setHash(value);
    onPick(file, value);
  }
  return (
    <label>{label}
      <input type="file" accept="image/jpeg" onChange={(event) => void pick(event.target.files?.[0] ?? null)} required />
      {hash && <span className="hash" title={hash}>SHA-256: {hash.slice(0, 18)}…</span>}
    </label>
  );
}

export const Check = ({ ok, children }: { ok: boolean; children: ReactNode }) => (
  <li className={ok ? "ok" : "fail"}><span aria-hidden="true">{ok ? "✓" : "✕"}</span> {children}</li>
);
