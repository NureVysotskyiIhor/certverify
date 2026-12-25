# Смарт-контракти CertVerify

| Контракт | Призначення |
|---|---|
| `InstitutionRegistry` | акредитація закладів |
| `CertificateToken` | сертифікати: непередавані токени ERC-721 з хешем файлу |
| `VerificationJournal` | запити, згоди, звірка хешу, рішення моделі, версії моделей |

Команди виконуються в каталозі `contracts`. Потрібен Node.js 22.

```
npm install
npm test
npm run coverage
npm run fuzz
npm run gas
npm run integrity
```

## Локальна мережа

В одному терміналі `npm run node`, в іншому:

```
npm run deploy:local
npm run seed:local
npm run scenario:local
```

`seed` наповнює систему демонстраційними даними, `scenario` проходить головний сценарій із заглушкою оракула.
`npm run oracle:local` окремо обробляє всі запити, що чекають на рішення.

## Sepolia

Скопіюйте `.env.example` з кореня репозиторію у `.env`, заповніть `DEPLOYER_PRIVATE_KEY` та `ETHERSCAN_API_KEY`, потім:

```
npm run deploy:sepolia
npm run verify:sepolia
npm run seed:sepolia
npm run scenario:sepolia
```

Щоб під'єднати справжню модель і сервер:

```
npm run model:sepolia
npm run oracle:setup:sepolia
```

Тестові акаунти ролей виводяться з ключа розгортання і самі поповнюються з нього. Для справжньої системи так робити не можна.

Адреси зберігаються у `deployments/sepolia.json`.

Скани і звіти зберігає PGlite – PostgreSQL усередині Node.js, окремий сервер не потрібен. Схема бази: `db/schema.sql`.
