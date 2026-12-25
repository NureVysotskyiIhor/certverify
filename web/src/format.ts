export const short = (value: string) => `${value.slice(0, 6)}…${value.slice(-4)}`;
export const formatDate = (seconds: number) =>
  new Date(seconds * 1000).toLocaleString("uk-UA", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });
export const percent = (value: number) => `${value.toLocaleString("uk-UA", { maximumFractionDigits: 1 })} %`;
export const same = (a?: string, b?: string) => a !== undefined && a.toLowerCase() === b?.toLowerCase();

/** SHA-256 рахується в браузері: файл сертифіката на сервер не потрапляє. */
export async function sha256(data: ArrayBuffer): Promise<string> {
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", data));
  return `0x${Array.from(digest, (byte) => byte.toString(16).padStart(2, "0")).join("")}`;
}
