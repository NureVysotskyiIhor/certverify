import { Interface } from "ethers";
import { STATE_TEXT, type State } from "./contracts";
import { formatDate, short } from "./format";
import abi from "./generated/abi.json";

const INTERFACES = [abi.VerificationJournal, abi.CertificateToken, abi.InstitutionRegistry].map((item) => new Interface(item));
const STATUS = ["заклад не акредитовано", "акредитація діє", "акредитацію зупинено", "акредитацію відкликано"];

const MESSAGES: Record<string, (args: any) => string> = {
  InstitutionNotAccredited: () => "Видавати сертифікати може лише акредитований заклад.",
  DuplicateScan: (a) => `Цей файл уже видано як сертифікат №${a[1]}.`,
  EmptyHash: () => "Не вдалося обчислити хеш файлу.",
  NotIssuer: () => "Відкликати сертифікат може лише заклад, який його видав.",
  AlreadyRevoked: () => "Сертифікат уже відкликано.",
  NonTransferable: () => "Сертифікат не можна передати іншій людині.",
  ERC721NonexistentToken: (a) => `Сертифіката №${a[0]} не існує.`,
  InvalidState: (a) => `Ця дія недоступна: запит №${a[0]} у стані «${STATE_TEXT[Number(a[1]) as State]}».`,
  NotHolder: () => "Цю дію може виконати лише власник сертифіката.",
  NotEmployer: () => "Скан може подати лише роботодавець, який створив запит.",
  DeadlinePassed: (a) => `Строк минув ${formatDate(Number(a[0]))}.`,
  DeadlineNotReached: (a) => `Строк ще триває, до ${formatDate(Number(a[0]))}.`,
  InvalidPeriod: () => "Строк акредитації має бути в майбутньому.",
  InvalidStatus: (a) => `Дія недоступна: ${STATUS[Number(a[1])]}.`,
  ZeroAddress: () => "Адреса не може бути нульовою.",
  EnforcedPause: () => "Систему призупинено адміністратором.",
  AccessControlUnauthorizedAccount: (a) => `Акаунт ${short(a[0])} не має потрібної ролі.`,
};

/** Дані помилки лежать на різній глибині залежно від гаманця, тому шукаємо їх у всьому об'єкті. */
function findRevertData(error: any, depth = 0): string | undefined {
  if (!error || typeof error !== "object" || depth > 6) return undefined;
  if (typeof error.data === "string" && /^0x[0-9a-f]{8,}$/i.test(error.data)) return error.data;
  for (const key of ["data", "error", "info", "cause", "originalError"]) {
    const found = findRevertData(error[key], depth + 1);
    if (found) return found;
  }
  return undefined;
}

export function explainError(error: any): string {
  if (error?.code === "ACTION_REJECTED" || error?.code === 4001) return "Ви відхилили запит у гаманці.";
  const data = findRevertData(error);
  if (data) {
    for (const item of INTERFACES) {
      const parsed = item.parseError(data);
      if (parsed) return MESSAGES[parsed.name]?.(parsed.args) ?? `Контракт відхилив транзакцію: ${parsed.name}.`;
    }
  }
  if (error?.code === "INSUFFICIENT_FUNDS") return "Не вистачає ETH, щоб заплатити за газ.";
  if (error?.code === "NETWORK_ERROR" || error?.code === "TIMEOUT") return "Мережа не відповідає. Спробуйте ще раз.";
  if (error instanceof TypeError) return "Сервер не відповідає. Перевірте, чи його запущено.";
  return error?.shortMessage ?? error?.message ?? "Невідома помилка.";
}
