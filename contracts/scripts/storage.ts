/** Позаланцюгове сховище сканів і звітів. PGlite – це PostgreSQL, який працює всередині Node.js без окремого сервера. */
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { PGlite } from "@electric-sql/pglite";

export const RETENTION_DAYS = 30;
const SCHEMA = resolve(__dirname, "../../db/schema.sql");

export class IntegrityError extends Error {}

export function sha256(data: Uint8Array | string): string {
  return `0x${createHash("sha256").update(data).digest("hex")}`;
}

export class Storage {
  private constructor(readonly db: PGlite) {}

  /** Без шляху база живе лише в пам'яті: так зручно тестувати. */
  static async open(path?: string): Promise<Storage> {
    if (path) mkdirSync(path, { recursive: true });
    const db = await PGlite.create(path);
    await db.exec(readFileSync(SCHEMA, "utf8"));
    return new Storage(db);
  }

  /** Зберігає скан і повертає хеш, який потрібно записати в контракт. */
  async putScan(requestId: bigint, content: Uint8Array): Promise<string> {
    const hash = sha256(content);
    await this.db.query(
      `INSERT INTO scans (request_id, sha256, content, delete_after)
       VALUES ($1, $2, $3, now() + make_interval(days => $4))
       ON CONFLICT (request_id) DO UPDATE
       SET sha256 = EXCLUDED.sha256, content = EXCLUDED.content, delete_after = EXCLUDED.delete_after`,
      [requestId, hash, content, RETENTION_DAYS]);
    return hash;
  }

  /** Віддає скан лише тоді, коли його хеш збігається із записаним у ланцюгу. */
  async getScan(requestId: bigint, hashOnChain: string): Promise<Uint8Array> {
    const { rows } = await this.db.query<{ content: Uint8Array }>("SELECT content FROM scans WHERE request_id = $1", [requestId]);
    if (!rows[0]) throw new IntegrityError(`Скана для запиту №${requestId} немає у сховищі`);
    const actual = sha256(rows[0].content);
    if (actual !== hashOnChain) throw new IntegrityError(`Скан підмінено: у ланцюгу ${hashOnChain}, файл має ${actual}`);
    return rows[0].content;
  }

  async putReport(requestId: bigint, content: string): Promise<string> {
    const hash = sha256(content);
    await this.db.query(
      `INSERT INTO reports (request_id, sha256, content) VALUES ($1, $2, $3)
       ON CONFLICT (request_id) DO UPDATE SET sha256 = EXCLUDED.sha256, content = EXCLUDED.content`,
      [requestId, hash, content]);
    return hash;
  }

  async getReport(requestId: bigint, hashOnChain: string): Promise<string> {
    const { rows } = await this.db.query<{ content: string }>("SELECT content FROM reports WHERE request_id = $1", [requestId]);
    if (!rows[0]) throw new IntegrityError(`Звіту для запиту №${requestId} немає у сховищі`);
    if (sha256(rows[0].content) !== hashOnChain) throw new IntegrityError(`Звіт для запиту №${requestId} змінено`);
    return rows[0].content;
  }

  /** Видаляє скани, строк зберігання яких минув. Повертає їхню кількість. */
  async deleteExpired(): Promise<number> {
    const result = await this.db.query("DELETE FROM scans WHERE delete_after < now()");
    return result.affectedRows ?? 0;
  }

  close(): Promise<void> {
    return this.db.close();
  }
}
