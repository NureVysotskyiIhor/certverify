-- Позаланцюгове сховище. У контракт потрапляють лише SHA-256 скана та звіту
CREATE TABLE IF NOT EXISTS scans (
    request_id   BIGINT PRIMARY KEY,
    sha256       CHAR(66)    NOT NULL,          -- той самий хеш, що й у контракті, з префіксом 0x
    content      BYTEA       NOT NULL,
    received_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    delete_after TIMESTAMPTZ NOT NULL           -- скан містить персональні дані, зберігаємо не довше 30 днів
);

CREATE TABLE IF NOT EXISTS reports (
    request_id BIGINT PRIMARY KEY,
    sha256     CHAR(66)    NOT NULL,
    content    TEXT        NOT NULL,            -- JSON рівно в тому вигляді, з якого пораховано хеш
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Черга сервісу-оракула: одна подія ScanSubmitted – один рядок, тому двічі її не обробити
CREATE TABLE IF NOT EXISTS oracle_jobs (
    request_id   BIGINT PRIMARY KEY,
    scan_hash    CHAR(66)    NOT NULL,
    event_tx     CHAR(66)    NOT NULL,
    status       TEXT        NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'done', 'skipped', 'failed')),
    attempts     INTEGER     NOT NULL DEFAULT 0,
    next_attempt TIMESTAMPTZ NOT NULL DEFAULT now(),
    verdict_tx   CHAR(66),
    error        TEXT,
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Останній переглянутий блок: після перезапуску оракул продовжує з нього
CREATE TABLE IF NOT EXISTS oracle_cursor (
    journal CHAR(42) PRIMARY KEY,
    block   BIGINT NOT NULL
);

-- Журнал операцій сервера та оракула
CREATE TABLE IF NOT EXISTS operations (
    id         BIGSERIAL PRIMARY KEY,
    at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    source     TEXT        NOT NULL,
    action     TEXT        NOT NULL,
    request_id BIGINT,
    detail     TEXT
);
