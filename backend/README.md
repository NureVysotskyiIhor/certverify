# Сервер: REST API та оракул

| Файл | Що робить |
|---|---|
| `app/api.py` | API: завантаження скана, звіт, стан обробки, картка моделі |
| `app/auth.py` | доступ за підписом гаманця |
| `app/oracle.py` | черга подій, повторні спроби, запис рішення |
| `app/detector.py` | модель: ймовірність, ділянки, пояснення |
| `app/chain.py`, `app/storage.py` | контракти та PostgreSQL |

Документація API: http://localhost:8000/docs

## Запуск без Docker

Потрібні Python 3.13 і PostgreSQL. У каталозі `contracts` мають бути виконані `npm run node`, `deploy:local`, `model:local`, `oracle:setup:local`.

```
pip install -r requirements.txt
set NETWORK=localhost
set DATABASE_URL=postgresql://postgres:пароль@127.0.0.1:5432/certverify
set ORACLE_PRIVATE_KEY=значення з файлу .env
uvicorn app.main:app --port 8000
```

Інтерфейс: `npm install` і `npm run dev` у каталозі `web`, адреса http://localhost:5173.

## Тести

```
pip install -r requirements-dev.txt
set TEST_DATABASE_URL=postgresql://postgres:пароль@127.0.0.1:5432/certverify_test
pytest
```
