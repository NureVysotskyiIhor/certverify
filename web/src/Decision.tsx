import { useEffect, useState } from "react";
import { loadDecision, type Decision } from "./api";
import { State, type Deployment, type Model, type Request } from "./contracts";
import { explainError } from "./errors";
import { percent, same, short } from "./format";
import { Check, StateBadge, TxLink } from "./parts";
import type { Wallet } from "./useWallet";

interface Props { request: Request; model?: Model; wallet: Wallet; deployment: Deployment; close(): void }

/** Екран рішення: результат, упевненість, чинники, змінена ділянка і самостійна перевірка цілісності. */
export function DecisionView({ request, model, wallet, deployment, close }: Props) {
  const [decision, setDecision] = useState<Decision | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  useEffect(() => () => { if (decision) URL.revokeObjectURL(decision.image); }, [decision]);

  async function load() {
    setLoading(true);
    setError(null);
    try { setDecision(await loadDecision(wallet, deployment.journal, request.id)); }
    catch (problem) { setError(explainError(problem)); }
    setLoading(false);
  }

  const report = decision?.report;
  const suspicious = request.state === State.Suspicious;
  return (
    <main className="page">
      <button className="link back" onClick={close}>← Назад</button>
      <section>
        <header className="title"><h2>Рішення моделі для запиту №{request.id}</h2><StateBadge request={request} /></header>
        <p className="score"><strong>{percent(request.scoreBps / 100)}</strong> – ймовірність того, що скан редагували</p>
        <p>{suspicious ? "Модель знайшла ділянку, яка відрізняється від решти аркуша. Попросіть оригінал або зверніться до закладу."
          : "Файл не збігається з виданим, але слідів правки модель не знайшла. Це не підтверджує справжність: попросіть оригінальний файл."}</p>
        <dl>
          <div><dt>Версія моделі</dt><dd>{request.modelVersion}{model && <>, хеш <code title={model.hash}>{short(model.hash)}</code></>}</dd></div>
          <div><dt>Транзакція рішення</dt><dd>{request.resultTx && <TxLink chainId={wallet.chainId} hash={request.resultTx} />}</dd></div>
        </dl>
        {!decision && <div className="column narrow">
          <p className="muted">Скан містить персональні дані, тому сервер покаже його лише сторонам запиту. Підтвердьте адресу підписом, газ не потрібен.</p>
          <button disabled={loading} onClick={() => void load()}>{loading ? "Завантажуємо…" : "Показати звіт і скан"}</button>
          {error && <p className="problem" role="alert">{error}</p>}
        </div>}
      </section>
      {report && decision && <>
        <section>
          <h2>Де саме</h2>
          <div className="scan">
            <img src={decision.image} alt="Поданий скан сертифіката" />
            {report.regions.map((r, index) => <span key={index} className="region" title={percent(r.score * 100)} style={{
              left: `${100 * r.x / report.width}%`, top: `${100 * r.y / report.height}%`,
              width: `${100 * r.width / report.width}%`, height: `${100 * r.height / report.height}%` }} />)}
          </div>
          <p className="muted">{report.regions.length ? "Рамкою виділено ділянки, які модель вважає зміненими." : "Модель не виділила жодної ділянки."}</p>
        </section>
        <section>
          <h2>Чому таке рішення</h2>
          <ul className="factors">{report.factors.map((factor) => (
            <li key={factor.name}><span>{factor.name}</span><meter min={0} max={1} value={factor.share} /> <span>{percent(factor.share * 100)}</span><p className="muted">{factor.text}</p></li>))}</ul>
        </section>
        <section>
          <h2>Перевірка цілісності</h2>
          <ul className="checks">
            <Check ok={same(decision.scanHash, request.scanHash)}>Хеш скана із сервера {same(decision.scanHash, request.scanHash) ? "збігається" : "не збігається"} із записаним у ланцюгу</Check>
            <Check ok={same(decision.reportHash, request.reportHash)}>Хеш звіту {same(decision.reportHash, request.reportHash) ? "збігається" : "не збігається"} із записаним у ланцюгу</Check>
            <Check ok={same(report.model, model?.hash)}>Звіт створено {same(report.model, model?.hash) ? "зареєстрованою" : "іншою"} версією моделі</Check>
          </ul>
        </section>
      </>}
    </main>
  );
}
