"""Compare complete load runs and verify the analytical output."""
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1] / 'docs' / 'load'


def read(name):
    with (root / f'{name}.jsonl').open() as stream:
        return {(r['n'], r['c'], r['stage']): r for r in map(json.loads, stream)}


before, after = (read('cpu-' + v) for v in ('base', 'unlimited'))
old_ui, new_ui = (read('gui-' + v) for v in ('base', 'final'))
new_ui.update(read("gui-unlimited"))
print("""# Ablate 0.8.5 · Scientific Core 0.2.1b8 · macOS arm64

Время в мс до и после оптимизации. Память в МиБ показывает пик RSS процесса расчёта за весь прогон. Qt запускался отдельно в режиме offscreen. Для переключения измерений указана медиана восьми обновлений. Остальные замеры однократные, зависят от нагрузки компьютера.

| Интервалы | Каналы | Первый расчёт | Повторный | После правки | Память | Переключение Qt |
|---:|---:|---:|---:|---:|---:|---:|""")
for n in (100, 1000, 2000, 10000):
    for c in (2, 6):
        cells = [str(n), str(c)]
        for stage, count in [('cold', n), ('warm', 0), ('recalc', 1)]:
            a, b = before[n,c,stage], after[n,c,stage]
            assert a['digest'] == b['digest'] and a['executed'] == b['executed'] == count
            cells.append(f"{a['ms']:.1f} → {b['ms']:.1f}")
        cells.append(f"{a['peakMiB']} → {b['peakMiB']}")
        cells.append(' → '.join(str(d[n,c,'refresh']['ms']) for d in (old_ui, new_ui)))
        print('| ' + ' | '.join(cells) + ' |')
print("""
Каждый проект содержит по одной записи из 48 отсчётов на интервал, без калибровки. Проект сохраняется в ACF и открывается заново. Замер после правки исключает саму операцию редактирования. SHA-256 выдачи совпал в 24 сравнениях. После изменения границы сигнала пересчиталась одна строка в каждом проекте.

В исходном прогоне на 10 000 интервалов предел изменялся только в тестовом процессе. После снятия ограничения расчёты и Qt с шестью каналами на 10 000 проверены без подмены. Для Qt с двумя каналами на 10 000 приведён замер до снятия ограничения с временной подменой. Проверка протокола и входных данных плагина quality выполнена отдельно на 2 001 интервале. Для длинных записей расход памяти может быть значительно выше.

Из корня проекта запустите `bash tests/load.sh trial` и `bash tests/load.sh trial-ui gui` с новыми именами файлов. Скрипт дописывает результаты в JSONL. Для сравнения сохранённых прогонов выполните `python3 tests/load_report.py`.""")
