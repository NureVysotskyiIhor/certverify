import { useState } from "react";
import { DecisionView } from "./Decision";
import { networkName } from "./contracts";
import { short } from "./format";
import { TxLink } from "./parts";
import { useSystem, type Snapshot, type TxStatus } from "./useSystem";
import { useWallet } from "./useWallet";
import { AdminView, AuditView, EmployerView, HolderView, InstitutionView, type ViewProps } from "./views";

const TABS = {
  employer: ["Перевірити сертифікат", EmployerView], holder: ["Мої сертифікати", HolderView], institution: ["Заклад", InstitutionView],
  audit: ["Аудит", AuditView], admin: ["Адміністрування", AdminView],
} as const;
type Tab = keyof typeof TABS;

const STATUS_TEXT = { wallet: "підтвердьте в гаманці", pending: "очікує підтвердження мережі", done: "підтверджено", error: "помилка" };

function TxBanner({ tx, chainId, onClose }: { tx: TxStatus; chainId: number; onClose(): void }) {
  return (
    <div className={`tx ${tx.status}`} role="status">
      <p><strong>{tx.label}:</strong> {STATUS_TEXT[tx.status]}. {tx.message} {tx.hash && <TxLink chainId={chainId} hash={tx.hash} />}</p>
      {(tx.status === "done" || tx.status === "error") && <button className="secondary" onClick={onClose}>Закрити</button>}
    </div>
  );
}

/** Стартова вкладка залежить від ролі акаунта, але відкрити можна будь-яку: права перевіряє контракт. */
function startTab({ roles, certificates }: Snapshot, address: string): Tab {
  if (roles.accreditor) return "admin";
  if (roles.accredited) return "institution";
  return certificates.some((c) => c.holder.toLowerCase() === address.toLowerCase()) ? "holder" : "employer";
}

export function App() {
  const { wallet, connect, switchToSepolia } = useWallet();
  const { deployment, snapshot, tx, loadError, send, setTx, reload } = useSystem(wallet);
  const [chosen, setChosen] = useState<Record<string, Tab>>({});
  const [opened, setOpened] = useState<number | null>(null);
  const [hidden, setHidden] = useState<TxStatus | null>(null);

  const gate = (title: string, text: string, action: React.ReactNode) => <main className="gate"><h1>{title}</h1><p>{text}</p>{action}</main>;
  if (!window.ethereum) return gate("CertVerify", "Потрібен гаманець MetaMask. Встановіть розширення й оновіть сторінку.",
    <a className="button" href="https://metamask.io/download/" target="_blank" rel="noreferrer">Встановити MetaMask</a>);
  if (!wallet) return gate("CertVerify", "Перевірка сертифікатів за згодою власника. Якщо скан редагували, система покаже, де саме.",
    <button onClick={() => void connect().catch(() => {})}>Під'єднати MetaMask</button>);
  if (!deployment) return gate("Неправильна мережа", `Гаманець під'єднано до мережі «${networkName(wallet.chainId)}», а контракти розгорнуто в Sepolia.`,
    <button onClick={() => void switchToSepolia().catch(() => {})}>Перейти в Sepolia</button>);

  const busy = tx?.status === "wallet" || tx?.status === "pending";
  const tab = chosen[wallet.address] ?? (snapshot ? startTab(snapshot, wallet.address) : "employer");
  const request = snapshot?.requests.find((r) => r.id === opened);
  const View = TABS[tab][1];
  const props = { wallet, deployment, snapshot, busy, send, setTx, open: (r) => setOpened(r.id) } as ViewProps;
  return (
    <>
      <header className="top">
        <h1>CertVerify</h1>
        <nav aria-label="Розділи">{(Object.keys(TABS) as Tab[]).map((key) => (
          <button key={key} className="tab" aria-current={key === tab && !request ? "page" : undefined}
            onClick={() => { setChosen({ ...chosen, [wallet.address]: key }); setOpened(null); }}>{TABS[key][0]}</button>))}</nav>
        <p><span className="network">{networkName(wallet.chainId)}</span> <code title={wallet.address}>{short(wallet.address)}</code></p>
      </header>
      {tx && tx !== hidden && <TxBanner tx={tx} chainId={wallet.chainId} onClose={() => setHidden(tx)} />}
      {loadError && <div className="tx error" role="alert"><p>Не вдалося прочитати контракти. {loadError}</p><button className="secondary" onClick={reload}>Повторити</button></div>}
      {snapshot?.paused && <div className="tx error"><p>Систему призупинено адміністратором. Відмовити в перевірці можна й зараз.</p></div>}
      {!snapshot ? <main className="page"><p className="muted">Читаємо контракти…</p></main>
        : request ? <DecisionView key={`${request.id}${wallet.address}`} {...{ request, wallet, deployment }} close={() => setOpened(null)}
            model={snapshot.models.find((m) => m.version === request.modelVersion)} />
        : <main className="page"><View key={wallet.address} {...props} /></main>}
    </>
  );
}
