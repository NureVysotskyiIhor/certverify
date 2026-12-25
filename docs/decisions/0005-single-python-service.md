---
status: accepted
date: 2026-12-24
decision-makers: Висоцький І. О.
---

# Об’єднати API, оракул і модель в одному сервісі на Python

## Context and Problem Statement

Системі потрібні REST API, сервіс-оракул і запуск моделі. Проєкт виконує одна людина. Скільки серверних застосунків робити?

## Considered Options

* Один сервіс на FastAPI
* API на NestJS і окремий сервіс моделі на Python

## Decision Outcome

Chosen option: "Один сервіс на FastAPI", because модель у будь-якому разі потребує Python, а другий сервер додав би міжсервісний обмін без користі для сценарію.

### Consequences

* Good, because один контейнер, один журнал, менше точок відмови.
* Bad, because тривалий аналіз може сповільнити API, тому його винесено в окремий робочий процес.

## Pros and Cons of the Options

### Один сервіс на FastAPI

* Good, because простий запуск і тестування.
* Bad, because частини масштабуються лише разом.

### API на NestJS і окремий сервіс моделі на Python

* Good, because частини масштабуються окремо.
* Bad, because дві мови, два набори залежностей і контракт між ними.

## More Information

Подальші кроки: виміряти вузьке місце під навантаженням у лабораторній роботі № 4.
