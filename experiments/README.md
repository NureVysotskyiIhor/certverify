# Експерименти (ЛР 4)

Сирі результати лежать у `results/`, графіки будує `charts.py` у `docs/figures`.

| № | Скрипт | Гіпотеза | Вимірюємо | Повторів | Успіх |
|---|---|---|---|---|---|
| Е1 | `contracts/scripts/latency.ts` | Затримку визначає час блоку, а не контракт | час від надсилання до блоку | 30 локально, 10 з блоком 12 с, 5 у Sepolia | медіана в межах одного-двох блоків |
| Е2 | `contracts/scripts/gas-growth.ts` | Газ видачі не залежить від кількості записів | газ за 1–5000 записів і за 32–2048 байтів тексту | 5 на точку | видача ≤ 200 000 газу за будь-якої кількості (N6) |
| Е3 | `scenario.py` | Найдовше триває очікування блоків та оракула, а не модель | час кожного кроку | 30 локально, 10 з блоком 12 с | від скана до рішення ≤ 60 с (N4), аналіз ≤ 5 с (N5) |
| Е4 | `load.py` | Вузьке місце – черга оракула | час відповіді, запити за секунду, рішення за хвилину | 5 на рівень | p95 ≤ 500 мс за 50 користувачів (N7) |
| Е5 | `model_significance.py` | Обидві моделі кращі за базовий метод, поєднання краще за кожну | критерій Мак-Немара, бутстреп різниці | 2000 вибірок | p < 0,05/6 |
| Е6 | `model_robustness.py` | Якість падає зі зростанням спотворення | F1, ROC-AUC, хибні тривоги | 16 умов, 300 сертифікатів | падіння виміряне за трьох і більше рівнів |
| Е7 | `model_data_size.py` | Більше даних підвищить якість | F1 і ROC-AUC за 160–2550 сертифікатів | 5 підвибірок | видно, чи крива вийшла на рівень |
| Е8 | `scenario.py`, `load.py central` | Без блокчейну швидше і дешевше, але зміни в базі непомітні | час, вартість, спроба змінити дані | 30 | різницю показано числами |
| Е9 | `attacks.py` | Атаки на контракти, оракул, API і сховище не вдаються | чи досяг зловмисник мети | 5 на атаку | 0 успішних або пояснений ризик |
| Е10 | `failures.py` | Відмова вузла, бази чи сервера не губить і не подвоює рішення | кількість рішень, час відновлення | 5 на відмову | рівно одне рішення |
| Е11 | `ml/src/robust.py`, `model_robustness.py` | Донавчання на спотворених копіях захищає від приховування правок | частка знайдених підробок після атаки | 300 сертифікатів | версія 2 краща за версію 1 |
| Е12 | `costs.py` | Мережа другого рівня робить систему доступною | вартість операції та місяця | розрахунок | вартість за чотирьох навантажень |

## Як повторити

Потрібні PostgreSQL, Node.js 22, Python 3.13 і пакети `backend/requirements-dev.txt`, для моделей – `ml/requirements.txt`.
Стенди працюють лише з локальною мережею та окремою базою, назва якої закінчується на `_lab`.

```
cd contracts
npm run node                      # в окремому терміналі
npm run deploy:local
npm run model:local
npm run oracle:setup:local
npm run latency:local
npm run latency:blocks
npm run gas:growth
cd ..
set DATABASE_URL=postgresql://postgres:пароль@127.0.0.1:5432/certverify_lab
python experiments/scenario.py
python experiments/scenario.py 10 --blocks 12
python experiments/load.py api
python experiments/load.py central
python experiments/load.py queue
python experiments/load.py queue-blocks
python experiments/silent_change.py
python experiments/attacks.py
python experiments/failures.py
python experiments/costs.py
```

Моделі (потрібен набір даних, див. головний README):

```
python ml/src/robust.py
python experiments/model_significance.py
python experiments/model_robustness.py
python experiments/model_data_size.py
```

Sepolia: зупиніть сервер з оракулом і виконайте `npm run latency:sepolia` у каталозі `contracts`.

Графіки: `python experiments/charts.py`.

## Умови

Усі числа отримано на віртуальній машині з 2 ядрами, 8 ГБ пам'яті, без відеокарти, Linux. Сервер, база, вузол Hardhat і генератор
навантаження працювали на ній одночасно, тому пропускна здатність окремих частин занижена.
