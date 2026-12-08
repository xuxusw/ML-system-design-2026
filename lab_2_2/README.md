# Лабораторная работа №2: Batch и Streaming агрегации

## Цель

Реализовать подсчет просмотров товара за последние 10 минут двумя способами:
1. offline batch reference на pandas;
2. stateful streaming-агрегатор с event-time watermark.

Сравнение выполняется для одного товара, одного `as_of` и одинаковых правил окна и дедупликации.

## Быстрый запуск

Требуется Python 3.10+.

```bash
python -m venv .venv
# Linux/macOS:
source .venv/bin/activate
# Windows PowerShell:
.venv\Scripts\Activate.ps1

pip install -r requirements.txt
pip install -e .
pytest -q
ruff check .
ruff format --check .
python -m src.demo
python -m src.experiment
```

Последняя команда перезаписывает `reports/metrics.json` фактическими измерениями текущей машины.  
Для создания архива из корня проекта: `zip -r lab2.zip README.md src tests configs reports pyproject.toml requirements.txt .github`.

## Контракт события

```json
{
  "event_id": "evt-001",
  "product_id": "product-42",
  "event_time": "2026-01-01T10:08:50+00:00"
}
```

`event_time` - время возникновения события, а не время получения сервером. Timestamp обязан содержать timezone. `event_id` уникален в пределах сохраненного горизонта дедупликации.

## Семантика окна и watermark

- Окно - `(as_of - 600 секунд, as_of]`: левая граница исключается, правая включается.
- Watermark вычисляется как `max_event_time_seen - allowed_lateness`.
- `allowed_lateness=60` (значение по умолчанию) означает, что поток допускает события не старше watermark. Событие с `event_time < watermark` отклоняется, равное watermark принимается.
- Watermark не является системными часами сервера и не равен времени получения события.
- Batch reference считает уникальные `event_id` среди переданного набора, попавшего в окно. `counter.accepted_events()` - события, принятые потоковой policy.
- Streaming хранит события и идентификаторы, пока они могут влиять на окно. События с `event_time <= watermark - window_seconds` удаляются вместе с ключами дедупликации.
- Дедупликация ограничена горизонтом хранения состояния. Повтор, пришедший после eviction, уже не гарантированно распознается; production-система должна согласовать retention с максимальным retry horizon и бизнес-требованиями.

В демонстрации `src.demo` установлен `allowed_lateness=600`, поэтому три события из примера принимаются даже при заданном порядке доставки с повтором. Это демонстрационная настройка; отдельный тест проверяет drop-policy при стандартном допуске 60 секунд.

Поздние события отбрасываются. Альтернативный production-вариант - корректировать ранее выданные результаты (retractions/updates), но он усложняет downstream-контракт.

## Архитектура и границы реализации

```mermaid
flowchart LR
  A[Upstream 1: event log / DB] --> B[Batch input]
  C[Upstream 2: event broker] --> D[Streaming input]
  B --> E[Batch reference: pandas]
  D --> F[WindowCounter + watermark]
  F <--> S[(Persistent state: event ids + events)]
  E --> G[Offline aggregate]
  F --> H[Online aggregate]
  G --> I[Parity tests / metrics]
  H --> I
  I --> J[Model features / downstream consumer 1]
  I --> K[Analytics / downstream consumer 2]
  K -. monitoring feedback .-> D
```

**Изменяемый компонент:** логика feature aggregation - batch reference и streaming `WindowCounter`.

**Два upstream-входа:** исторический набор событий (batch) и непрерывный event stream (online). В учебном проекте это локальные Python-списки, внешние БД и брокер имитируются.

**Два downstream-потребителя:** агрегаты для feature/model serving и аналитический отчёт. В проекте они представлены результатами функций и проверками parity; реальные сервисы не разворачиваются.

**Critical path:** при online-вызове - валидация - проверка duplicate/late - обновление состояния - вычисление агрегата. Batch-путь выполняется отдельно и не входит в синхронный online critical path.

**Persistent state:** в учебной версии - память процесса; checkpoint/restore сериализует его в JSON. В production нужен транзакционный state store.

**Feedback loop:** метрики accepted/duplicates/late_dropped/evicted и latency возвращаются в мониторинг; здесь метрики сохраняются в отчет и доступны через `counter.metrics`.

## Что реализовано и что имитируется

| Блок | Реализация |
|---|---|
| Batch aggregation | Реализован pandas |
| Streaming state + watermark | Реализован локально |
| Deduplication / eviction | Реализованы |
| Checkpoint / restore | Реализованы через JSON |
| Event broker / database | Имитируются списками событий |
| Feature store / serving | Имитируются словарем агрегатов |
| Monitoring / alerting | Счетчики метрик и JSON-отчет |
| Model registry / training | Вне объема лабораторной |

## Эксперимент и фактические метрики

Команда `python -m src.experiment` выполняет warm-up, затем 7 повторов batch и streaming на одном детерминированном наборе из 5 000 событий. Event time в benchmark упорядочен по возрастанию, чтобы измерить обработку всего набора без искусственного отбрасывания событий watermark. Out-of-order, duplicate, boundary и late-event сценарии проверяются отдельно в pytest.

Последний фактический запуск в среде Python 3.13.5 / pandas 3.1.2:

| Метрика | Batch | Streaming |
|---|---:|---:|
| p50 latency, ms | 24.064 | 1,930.496 |
| p95 latency, ms | 26.570 | 2,098.062 |
| p99 latency, ms | 26.570 | 2,098.062 |

| Параметр эксперимента | Значение |
|---|---:|
| Входных событий | 5 000 |
| Принято streaming | 5 000 |
| Отклонено как late | 0 |
| Повторов измерения | 7 |
| Parity batch/streaming | `true` |
| Primary metric | batch runtime, p50 = 24.064 ms |
| Решение | `investigate` |
| Code version | `sha256:4a1e0ae18ff6f118fb27407ec401b528da922e690eb28780636f494ce2acc456` |

Значения p95/p99 при семи повторах соответствуют максимальному наблюдению в выборке, а не устойчивой оценке хвоста распределения. Streaming существенно медленнее batch: p50 составляет 1,930.496 ms против 24.064 ms (примерно в 80 раз). Текущая реализация выполняет линейный проход по сохраненным событиям при вычислении счетчика, что является вероятным узким местом. Parity соблюден, но результат `investigate`, а не `accept`: оптимизированный вариант, memory budget и нагрузка ×10 в этом benchmark не сравнивались. По сравнению с предыдущим запуском изменена версия pandas (2.2.3 -> 3.1.2), поэтому изменение latency нельзя приписывать только коду; для строгого сравнения нужно фиксировать одинаковое окружение и конфигурацию. Эти числа - baseline конкретной среды, а не production capacity claim. Полные машиночитаемые результаты находятся в `reports/metrics.json`.

Гипотеза для следующей итерации: индексирование состояния по `product_id` и временная структура вместо полного прохода уменьшат streaming p95. Менять следует только структуру индекса, сохраняя dataset/config/seed; принимать оптимизацию стоит при улучшении p95 не менее чем на 10%, сохранении parity и росте памяти не более чем на 5%.

## Acceptance tests

Обязательные acceptance-проверки находятся в `tests/test_acceptance.py` и запускаются
обычной командой `pytest -q`:

| Требование | Проверка |
|---|---|
| Порядок событий не влияет на финальный результат | Все 6 перестановок трех событий дают одинаковый batch/streaming результат |
| Повторы не удваивают счетчик | Повторный `event_id` не увеличивает число просмотров и увеличивает `duplicates` |
| Поздние события обрабатываются по policy | Событие раньше watermark отклоняется и учитывается в `late_dropped`; событие ровно на watermark принимается |
| State очищается | После продвижения watermark истекшее событие удаляется из state и учитывается в `evicted` |

Дополнительно property-тест проверяет эквивалентность batch/streaming на наборах событий, включая случай одного события на левой границе; `snapshot()` не включает товары с нулевым числом событий. Также проверяются happy-path, границы 10-минутного окна
`(as_of - 600s, as_of]` и failure-path: некорректное событие вызывает
`EventValidationError`, увеличивает `invalid_events` и не меняет ранее принятое состояние. Также есть regression-тест для единичного события на левой границе: `snapshot()` возвращает пустой словарь, а не товар с нулевым счетчиком.

CI выполняет `pytest -q`, `ruff check .` и `ruff format --check .`.

## Failure scenarios

В `tests/test_failures.py` воспроизводятся:
1. пустой/поврежденный вход - `EventValidationError`, метрика `invalid_events`, состояние не меняется;
2. повтор события - идемпотентность и `duplicates`;
3. timeout внешней зависимости - ошибка не проглатывается;
4. превышение latency budget - проверяется условие budget breach;
5. устаревшая версия модели - явный отказ;
6. частично выполненная операция и retry - повторный event_id не увеличивает агрегат.

Внешняя зависимость заменена fake-функцией, время передается явно через event timestamps и `as_of`, поэтому тесты не требуют сети и системных часов.

## Ограничения и production next steps

- Один процесс и один поток исполнения; нет распределенного согласования watermark между partitions.
- Нет транзакционной атомарности checkpoint и offset брокера.
- Late events отбрасываются, нет пересчета окон и retractions.
- Нет TTL-хранилища с гарантированной долговечностью.
- Benchmark синтетический и не заменяет нагрузочное тестирование.
- При росте нагрузки в 10 раз линейный проход по всем событиям на `count` станет узким местом. Следующий шаг - индекс по продукту и временной структуре (deque/ordered index), затем нагрузочный тест и оценка памяти.
- Для rollback в production нужно версионировать схему состояния и checkpoint; в этой работе восстановление выполняется из совместимого JSON checkpoint.
