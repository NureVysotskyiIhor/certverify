import { id, isAddress } from "ethers";
import { useState, type FormEvent } from "react";
import { uploadScan } from "./api";
import { State, type Deployment, type Request } from "./contracts";
import { explainError } from "./errors";
import { formatDate, percent, same } from "./format";
import { Address, FilePicker, StateBadge, TxLink } from "./parts";
import type { Send, Snapshot, TxStatus } from "./useSystem";
import type { Wallet } from "./useWallet";

export interface ViewProps {
  wallet: Wallet; deployment: Deployment; snapshot: Snapshot; busy: boolean; send: Send;
  setTx(status: TxStatus): void; open(request: Request): void;
}
const DECIDED = [State.Clean, State.Suspicious];

export function InstitutionView({ wallet, snapshot, busy, send, setTx }: ViewProps) {
  const [holder, setHolder] = useState("");
  const [hash, setHash] = useState("");
  const issued = snapshot.certificates.filter((c) => same(c.issuer, wallet.address));
  async function issue(event: FormEvent) {
    event.preventDefault();
    if (!isAddress(holder)) return setTx({ label: "Видача сертифіката", status: "error", message: "Вкажіть правильну адресу власника (0x…)." });
    await send("Видача сертифіката", "certificates", "issue", holder, hash);
  }
  return (
    <div className="split">
      <section>
        <h2>Видати сертифікат</h2>
        {!snapshot.roles.accredited && <p className="note">Цей акаунт не є акредитованим закладом, тому контракт відхилить видачу.</p>}
        <form className="column" onSubmit={(e) => void issue(e)}>
          <label>Адреса власника<input value={holder} onChange={(e) => setHolder(e.target.value.trim())} placeholder="0x…" required /></label>
          <FilePicker label="Файл сертифіката, JPEG" onPick={(_, value) => setHash(value)} />
          <p className="muted">Файл лишається у вас. У ланцюг потрапить лише його хеш.</p>
          <button disabled={busy || !hash}>Видати</button>
        </form>
      </section>
      <section>
        <h2>Видані сертифікати</h2>
        {issued.length === 0 && <p className="muted">Ви ще не видавали сертифікатів.</p>}
        {issued.map((c) => (
          <article key={c.id}>
            <header><h3>№{c.id}</h3><span className={`badge ${c.revoked ? "bad" : "good"}`}>{c.revoked ? "Відкликано" : "Дійсний"}</span></header>
            <p>Власник <Address value={c.holder} />, <TxLink chainId={wallet.chainId} hash={c.tx}>транзакція видачі</TxLink></p>
            {!c.revoked && <div className="actions"><button className="danger" disabled={busy}
              onClick={() => void send(`Відкликання №${c.id}`, "certificates", "revoke", c.id, id("помилка в документі"))}>Відкликати</button></div>}
          </article>
        ))}
      </section>
    </div>
  );
}

export function HolderView(props: ViewProps) {
  const { wallet, snapshot, busy, send, open } = props;
  const own = snapshot.certificates.filter((c) => same(c.holder, wallet.address));
  const requests = snapshot.requests.filter((r) => same(r.holder, wallet.address));
  return (
    <>
      <section>
        <h2>Мої сертифікати</h2>
        {own.length === 0 && <p className="muted">На цю адресу сертифікатів ще не видано.</p>}
        <ul className="plain">{own.map((c) => (
          <li key={c.id}>№{c.id}, видав <Address value={c.issuer} /> {c.revoked && <span className="badge bad">Відкликано</span>}</li>))}</ul>
      </section>
      <section>
        <h2>Хто хоче перевірити</h2>
        {requests.length === 0 && <p className="muted">Запитів ще немає. Без вашої згоди перевірити сертифікат не можна.</p>}
        {requests.map((r) => (
          <article key={r.id}>
            <header><h3>Запит №{r.id}, сертифікат №{r.tokenId}</h3><StateBadge request={r} /></header>
            <p>Роботодавець <Address value={r.employer} />{r.state === State.Requested && <>, відповісти до {formatDate(r.deadline)}</>}</p>
            <div className="actions">
              {r.state === State.Requested && <>
                <button disabled={busy} onClick={() => void send(`Згода на запит №${r.id}`, "journal", "giveConsent", r.id)}>Дозволити перевірку</button>
                <button className="secondary" disabled={busy} onClick={() => void send(`Відмова на запит №${r.id}`, "journal", "decline", r.id)}>Відмовити</button></>}
              {r.state === State.Consented && <button className="secondary" disabled={busy}
                onClick={() => void send(`Скасування згоди №${r.id}`, "journal", "withdrawConsent", r.id)}>Скасувати згоду</button>}
              {DECIDED.includes(r.state) && <button className="secondary" onClick={() => open(r)}>Рішення моделі</button>}
            </div>
          </article>
        ))}
      </section>
    </>
  );
}

function SubmitScan({ request, wallet, deployment, busy, send, setTx }: ViewProps & { request: Request }) {
  const [file, setFile] = useState<File | null>(null);
  async function submit(event: FormEvent) {
    event.preventDefault();
    const label = `Скан для запиту №${request.id}`;
    try {
      setTx({ label, status: "wallet", message: "Підпис відкриває доступ до сервера, газ не потрібен." });
      const hash = await uploadScan(wallet, deployment.journal, request.id, file!);
      await send(label, "journal", "submitScan", request.id, hash);
    } catch (error) {
      setTx({ label, status: "error", message: explainError(error) });
    }
  }
  return (
    <form className="column narrow" onSubmit={(e) => void submit(e)}>
      <FilePicker label="Скан, який надіслав кандидат, JPEG" onPick={(value) => setFile(value)} />
      <button disabled={busy || !file}>Перевірити скан</button>
    </form>
  );
}

export function EmployerView(props: ViewProps) {
  const { wallet, snapshot, busy, send, open } = props;
  const [tokenId, setTokenId] = useState("");
  const [purpose, setPurpose] = useState("прийом на роботу");
  const requests = snapshot.requests.filter((r) => same(r.employer, wallet.address));
  const create = (event: FormEvent) => {
    event.preventDefault();
    void send("Новий запит", "journal", "createRequest", BigInt(tokenId), id(purpose));
  };
  return (
    <div className="split">
      <section>
        <h2>Новий запит</h2>
        <form className="column" onSubmit={create}>
          <label>Номер сертифіката<input value={tokenId} onChange={(e) => setTokenId(e.target.value.replace(/\D/g, ""))} inputMode="numeric" required /></label>
          <label>Мета перевірки<input value={purpose} onChange={(e) => setPurpose(e.target.value)} required /></label>
          <p className="muted">Номер повідомляє кандидат. Перевірка почнеться після його згоди.</p>
          <button disabled={busy}>Попросити дозвіл</button>
        </form>
      </section>
      <section>
        <h2>Мої перевірки</h2>
        {requests.length === 0 && <p className="muted">Ви ще не надсилали запитів.</p>}
        {requests.map((r) => (
          <article key={r.id}>
            <header><h3>Запит №{r.id}, сертифікат №{r.tokenId}</h3><StateBadge request={r} /></header>
            {r.state === State.Consented && <SubmitScan key={r.id} {...props} request={r} />}
            {r.state === State.Verified && <p>Файл повністю збігається з тим, що видав заклад.</p>}
            {r.state === State.Analyzing && <p className="muted">Файл відрізняється від виданого. Оракул надішле рішення до {formatDate(r.deadline)}.</p>}
            {DECIDED.includes(r.state) && <div className="actions"><button onClick={() => open(r)}>Рішення моделі</button></div>}
          </article>
        ))}
      </section>
    </div>
  );
}

export function AuditView({ wallet, snapshot, open }: ViewProps) {
  const finished = snapshot.requests.filter((r) => r.resultTx);
  return (
    <>
      <section>
        <h2>Історія рішень</h2>
        <p className="muted">Таблицю прочитано безпосередньо з блокчейну, сервер участі не бере.</p>
        {finished.length === 0 ? <p>Рішень ще немає.</p> : (
          <div className="scroll"><table>
            <thead><tr><th>Запит</th><th>Сертифікат</th><th>Результат</th><th>Ймовірність правки</th><th>Модель</th><th>Хеш скана</th><th>Транзакція</th></tr></thead>
            <tbody>{finished.map((r) => (
              <tr key={r.id}>
                <td>№{r.id}</td><td>№{r.tokenId}</td><td><StateBadge request={r} /></td>
                <td>{r.modelVersion ? percent(r.scoreBps / 100) : "–"}</td><td>{r.modelVersion ? `версія ${r.modelVersion}` : "не потрібна"}</td>
                <td><Address value={r.scanHash} /></td>
                <td><TxLink chainId={wallet.chainId} hash={r.resultTx!} />
                  {r.modelVersion > 0 && (same(r.employer, wallet.address) || same(r.holder, wallet.address)) && <> <button className="link" onClick={() => open(r)}>деталі</button></>}</td>
              </tr>))}</tbody>
          </table></div>)}
      </section>
      <section>
        <h2>Версії моделі</h2>
        {snapshot.models.length === 0 ? <p className="muted">Жодної версії не зареєстровано.</p> : (
          <div className="scroll"><table>
            <thead><tr><th>Версія</th><th>Стан</th><th>Хеш файлу</th><th>Картка моделі</th></tr></thead>
            <tbody>{[...snapshot.models].reverse().map((m) => (
              <tr key={m.version}><td>{m.version}</td><td>{m.active ? "діє" : "вимкнено"}</td><td><Address value={m.hash} /></td><td>{m.uri}</td></tr>))}</tbody>
          </table></div>)}
      </section>
    </>
  );
}

export function AdminView({ snapshot, busy, send, setTx }: ViewProps) {
  const [address, setAddress] = useState("");
  const [name, setName] = useState("");
  const act = (label: string, method: string, ...args: unknown[]) => {
    if (!isAddress(address)) return setTx({ label, status: "error", message: "Вкажіть правильну адресу закладу (0x…)." });
    void send(label, "registry", method, address, ...args);
  };
  return (
    <div className="split">
      <section>
        <h2>Акредитація закладу</h2>
        <form className="column" onSubmit={(e) => { e.preventDefault(); act("Акредитація", "accredit", snapshot.now + 365 * 86_400, id(name)); }}>
          <label>Адреса закладу<input value={address} onChange={(e) => setAddress(e.target.value.trim())} placeholder="0x…" required /></label>
          <label>Назва<input value={name} onChange={(e) => setName(e.target.value)} required /></label>
          <p className="muted">Акредитація діє один рік. У ланцюг потрапить хеш назви.</p>
          <div className="actions">
            <button disabled={busy || !snapshot.roles.accreditor}>Акредитувати</button>
            <button type="button" className="secondary" disabled={busy} onClick={() => act("Зупинка закладу", "suspend")}>Зупинити</button>
            <button type="button" className="secondary" disabled={busy} onClick={() => act("Відновлення закладу", "resume")}>Відновити</button>
          </div>
        </form>
      </section>
      <section>
        <h2>Аварійна зупинка</h2>
        <p>{snapshot.paused ? "Перевірки та рішення оракула зупинено." : "Система працює."}</p>
        <div className="actions"><button className="danger" disabled={busy || !snapshot.roles.pauser}
          onClick={() => void send(snapshot.paused ? "Відновлення роботи" : "Аварійна зупинка", "journal", snapshot.paused ? "unpause" : "pause")}>
          {snapshot.paused ? "Відновити роботу" : "Зупинити перевірки"}</button></div>
      </section>
    </div>
  );
}
