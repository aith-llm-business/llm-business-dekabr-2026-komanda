# Чекпоинт 3. Экономика LLM-пайплайна «Сверка»

Сотрудник задаёт вопрос об условии договора № 24-У и получает короткую записку с дословными выдержками, редакциями и номерами пунктов. Когда оснований недостаточно, сервис просит уточнить запрос. Сотрудник самостоятельно сверяет документы и принимает решение.

[Результаты и вывод](report/results.md) · [График расходов](report/cost.svg) · [Данные графика](report/cost.csv) · [Условия эксперимента](method.md)

## Как повторить

Нужен Python 3.10 или новее. Используется стандартная библиотека. Из каталога этого чекпоинта сначала запустите тесты и пересчёт сохранённого журнала.

```powershell
python -X utf8 -m unittest discover -s tests -v
python -X utf8 report.py --cloud runs/json-micro.jsonl runs/json-oss.jsonl --local runs/local-1.7b.jsonl runs/local-9b.jsonl --out reproduced
```

Для новых вызовов нужен отдельный ключ моделей курса. Используйте [инструкцию Disputa](https://disputa.ru/docs/student/models). Ключ вводится в скрытом поле терминала или читается из переменной окружения `CP3_DISPUTA_KEY`. Новый прогон создаёт файлы с новыми именами. На платформу уходят учебные вымышленные тексты из `data/`.

```powershell
python -X utf8 benchmark.py --model amazon/nova-micro-v1 --json-mode --out new-runs/micro.jsonl --secret-stdin
python -X utf8 benchmark.py --model openai/gpt-oss-20b --json-mode --out new-runs/oss.jsonl --secret-stdin
python -X utf8 report.py --cloud new-runs/micro.jsonl new-runs/oss.jsonl --out new-report
```

Локальные журналы Qwen служат дополнительным сравнением. Для их воспроизведения нужны Node.js, установленный `node-llama-cpp@3.22.4` и файлы Q4_K_M с контрольными суммами из `benchmark.py` в папке `models` выбранной среды. Именно такую структуру имеет каталог локальной «Сверки».

```powershell
python -X utf8 benchmark.py --model qwen3-1.7b-q4km --runtime ../../contract-review --out new-runs/local-1.7b.jsonl
```

Сохранённые журналы, таблицы и диаграмму можно проверять без модели и сети. При локальном запуске API доступен только на случайном порту `127.0.0.1`.

## Что проверять

| Критерий | Материалы |
| --- | --- |
| Один сценарий, одинаковые входы, несколько API, включая модель с открытыми весами | [Код](benchmark.py), [основные запросы](data/cases.json), [отложенные запросы](data/holdout.json), [настройки и веса](method.md) |
| Полный журнал времени и токенов | [Nova Micro](runs/json-micro.jsonl), [gpt-oss-20b](runs/json-oss.jsonl), [квантили](report/results.md) |
| Полная цена за решённую задачу и месячный бюджет | [Расчёт и пример начислений](report/results.md), [параметры](assumptions.json) |
| Обоснование стоимости, производительности и мощности сервера | [Источники и модель нагрузки](method.md), [расчёт](report/results.md) |
| График, пересечения и решение | [График](report/cost.svg), [вывод](report/results.md) |
