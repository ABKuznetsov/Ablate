# Ablate · Scientific Plugin SDK v1

[English guide](#english-guide)

Один пакет `.sciplugin` реализует один метод. В этом руководстве описан одноканальный контракт `ablate.signal/1` для модели фона (`background`) и фильтрации выбросов (`despike`). Автор может передать исходный код Python, готовый исполняемый файл или адрес вычислительного сервиса. В каждом случае оболочка проверяет один и тот же научный контракт и воспроизводит контрольные примеры.

Для многоканальных методов и работы с сериями используйте локальный контракт [ablate.analysis/1](analysis-plugins.md). Он включает одиннадцать вариантов запроса. Для [поиска изотопных наложений](isotope-overlap.md) достаточно названий каналов. Если у вас только текст функции или перевод интерфейса, откройте [сборщик из текста](plugin-builder.md).

## Собрать первый пакет

В полном SDK откройте каталог `Scientific`. В нём должны лежать `sci_builder.py`, `sci_package.py`, `sci_trust.py`, `sci_contracts.py` и папка `example`. В рабочей копии Ablate скрипты находятся в `laicp`, пример в `examples/scientific`. Для сборки подойдёт Python 3.15 из Sci с OpenSSL 3. Qt, сервер и Scientific Core для сборки не требуются. Если в другой сборке Python символы OpenSSL недоступны, можно использовать установленный `cryptography`.

Выполните команды из каталога `Scientific`. Для теста создайте временный ключ. Для публикации создайте постоянный ключ в личном защищённом каталоге вне SDK и проекта. Файл содержит **незашифрованный закрытый ключ**. Избегайте общих и синхронизируемых папок. Никому не передавайте этот файл.

```console
python sci_builder.py keygen author.key
python sci_builder.py pack example --key author.key --out linear-demo.sciplugin
python sci_builder.py inspect linear-demo.sciplugin
```

Скрипт создаёт только новые выходные файлы. Если файл уже есть, выберите другое имя. Сохраните отпечаток `fingerprint` из первой команды. Это SHA-256 открытого ключа. Поля `package_sha256` и `runtime_sha256` обозначают хеш пакета и его исполняемой части. У удалённого метода последняя величина относится к конфигурации сервиса. Она не позволяет проверить реализацию на сервере.

Для независимой сверки попросите у автора отпечаток по известному каналу и подставьте его вместо `HEX`.

```console
python sci_builder.py inspect linear-demo.sciplugin --fingerprint HEX
```

Успешная проверка без `--fingerprint` подтверждает целостность данных относительно вложенного ключа. При этом `fingerprint_checked` остаётся `false`. Подлинность автора требует отдельной сверки. Команды `pack` и `inspect` не запускают метод, не обращаются к его серверу и не проверяют точность расчёта.

## Установить и проверить метод в Ablate

1. Откройте **Плагины → Центр плагинов**. У автора с готовым ключом есть и графический способ упаковки. В меню **Экспорт SDK → Собрать и подписать .sciplugin…** выберите `manifest.json`, закрытый ключ и имя нового файла.
2. Для установки откройте **Пакеты и обновления… → Установить научный метод (.sciplugin)…**. Выберите пакет, прочитайте паспорт, условия и README. Сверьте отпечаток и подтвердите доверие только знакомому ключу.
3. Новый метод выключен. Разрешите необходимые функции и включите его в таблице плагинов.
4. Выберите строку и откройте **Паспорт метода → Проверка метода → Проверить примеры**. Для `linear-demo` первый пример ожидает фон `[10, 11, 14, 16, 20]` CPS, второй — пять значений по 10 CPS. Сопоставьте поведение и на собственных материалах. Контрольные примеры автора не заменяют лабораторную валидацию.

## Что входит в пакет

В интерфейсе **Экспорт SDK → Собрать и подписать .sciplugin…** выберите готовый `manifest.json`. Укажите способ поставки, тип лицензии и ключ. Выбранные параметры заменят соответствующие поля только в итоговом архиве. Сборщик берёт из папки один готовый модуль. Если вы меняете способ поставки, сначала подготовьте соответствующий файл в `runtime`. При необходимости ключ можно создать в диалоге. Его копия в Ablate не сохраняется.

### Пример с ограниченным сроком действия

На Windows x64 в каталоге `Scientific` выполните следующую команду. Она использует локальный компилятор C# из .NET Framework 4 и передаёт сборщику готовый консольный EXE.

```console
python native_background/build.py trial
```

Сверьте отпечаток ключа из терминала при установке `trial/mean-trial.sciplugin`. Включите метод и выдайте права на чтение фонового интервала и оценку фона. Попробуйте выполнить контрольный расчёт до добавления лицензии. В паспорте на вкладке **Лицензия** добавьте `trial/mean-trial.license` и повторите проверку. Среднее для 0, 3 и 9 CPS равно 4 CPS. Тестовая лицензия действует 30 календарных дней, считая день выпуска по UTC. Каждый запуск сборщика примера создаёт временный ключ. Для выпуска собственных обновлений сохраняйте постоянный ключ автора.

Научные плагины устанавливаются для текущей учётной записи в `%LOCALAPPDATA%\Sci\apps\ablate\Plugins`. При смене версии проверьте разрешения заново. Проверка примеров передаёт методу только подписанные примеры из пакета. Для обращения к удалённому сервису требуется согласие на каждый запрос. В обработке серии удалённые методы отключены.

Для локальных методов Windows создаёт отдельный [AppContainer](https://learn.microsoft.com/en-us/windows/win32/secauthz/appcontainer-isolation) без дополнительных возможностей. Рабочему процессу доступны системные ресурсы Windows, разрешённые таким приложениям, и его временный профиль. Используйте доверенные пакеты. Лимит процесса составляет 512 МиБ памяти и от 1 до 120 с расчёта. Плагин получает JSON на стандартном входе и возвращает JSON через стандартный выход. Сохранённый проект хранит численные результаты, диагностические сообщения, версии, параметры, отпечаток автора и хеши входа и реализации. Удалённая реализация остаётся на сервере, поэтому в проект попадает хеш `service.json`.

Сборщик включает ровно шесть файлов контракта, один файл выбранного исполнителя и сформированную подпись `signature.sig`. Исходные данные эксперимента, лицензия получателя, ключ подписи и вспомогательные файлы сборки в комплект не входят. Не помещайте секреты и реальные персональные данные в содержимое перечисленных файлов.

| Файл | Содержимое |
| --- | --- |
| `manifest.json` | Обязательные поля, как в `example/manifest.json`. Формат `ablate.scientific/1` |
| `parameters.json` | До 32 числовых параметров, для каждого `min`, `max` и `default`. Допустим `{}` |
| `ui.json` | Понятная подпись до 90 знаков для каждого ключа параметров. При отсутствии параметров `{}` |
| `validation/examples.json` | От одного до восьми синтетических примеров с ожидаемыми результатами и допуском |
| `LICENSE` | Условия использования, заданные автором. Подписанная лицензия получателя хранится отдельно |
| `README.md` | Описание метода, предпосылки, применение и интерпретация |
| `runtime/…` | Один из исполнителей в таблице ниже |

Текстовые файлы сохраняйте в UTF-8. Максимальный размер каждого файла контракта — 512 КиБ. Пакет и суммарный распакованный объём ограничены 32 МиБ. Сборщик отклоняет ссылки вместо файлов контракта и ключ внутри каталога пакета.

Идентификатор `id` начинается с латинской буквы в нижнем регистре и состоит из строчных букв, цифр и одиночных дефисов между частями. Предел — 48 знаков. Выберите стабильный уникальный ID. `version` имеет три числовые части, например `1.0.0`. Отдельно указывайте версию алгоритма `passport.algorithm_version`. Она должна совпадать в запросе и ответе. Все обновления установленного ID должны подписываться исходным ключом автора.

Научный паспорт `passport` должен содержать `author`, `organization`, `purpose`, `inputs`, `outputs`, `units`, `applicability`, `limitations` и `algorithm_version`. По возможности добавьте `publication`. Все значения — непустые однострочные строки. Укажите, при каких интенсивностях и длительностях метод проверен, как обрабатывает выбросы и где его применять опасно.

| `execution` | `distribution` | `platform` | Исполнитель |
| --- | --- | --- | --- |
| `python` | `open` | `win-x64` | `runtime/main.py`, один файл |
| `native` | `compiled` | `win-x64` | `runtime/main.exe`, автономный консольный EXE |
| `native` | `protected` | `win-x64` | Такой же EXE с обязательной проверкой подписанной лицензии |
| `remote` | `remote` | `https` | `runtime/service.json` с единственным полем `url` |

Компилируйте нативный модуль у себя. Для C++, Rust, Fortran и других языков используйте тот же обмен JSON через стандартные потоки. Подготовьте самостоятельный x64 EXE без внешних файлов, пользовательских DLL и графического интерфейса. DLL и PYD как самостоятельные точки входа не поддерживаются. Для Python доступна сокращённая стандартная библиотека. Пример использует только `json` и `sys`. Не рассчитывайте на пакеты пользователя, доступ к проекту, запись в файловую систему или сеть. Локальный исполнитель требует поддерживаемую Windows x64 и изоляцию AppContainer. При недоступной изоляции расчёт останавливается.

Проверка лицензии не шифрует программу. При локальном исполнении нельзя гарантировать секретность алгоритма. Для удалённого метода реализация остаётся у владельца сервера. Пример конфигурации для иллюстрации содержит условный адрес.

```json
{"url":"https://service.example.org/calculate"}
```

Используйте публичное доменное имя в нижнем регистре и HTTPS на порту 443. Не добавляйте пароль, порт, строку запроса или фрагмент. Разрешение `network.send` и отдельное согласие пользователя нужны для каждого запроса, включая контрольные примеры. Сервис принимает POST с `Content-Type: application/json` и возвращает HTTP 200 и `application/json`. Перенаправления запрещены. Схема не предусматривает пересылку файла лицензии, исходного проекта, ключа или учётных данных сервису. Перед передачей лабораторных данных согласуйте условия их хранения с владельцем сервиса.

## Чтение данных и разрешения

| Этап `method` | `scope` | Обязательные разрешения | `result` |
| --- | --- | --- | --- |
| `background` | `background` | `method.background`, `data.background` | Постоянный уровень фона в CPS |
| `background` | `trace` | `method.background`, `data.background`, `data.trace` | Постоянный уровень или массив фона в CPS для всей записи |
| `despike` | `trace` | `method.despike`, `data.trace` | Весь отфильтрованный ряд в CPS |

Запрашивайте минимальный объём данных. Для расчёта среднего фона достаточно `scope=background`. В этом режиме `input` содержит только фоновые отсчёты и индексы `[0, N-1]`. Для восстановления дрейфа на каждом отсчёте нужен `trace`. Для кнопки на панели обработки запросите одновременно `ui.menu` и `ui.button`. Дополнительно допустимы `ui.menu`, `project.apply` и `export.csv` для команды меню, применения результата через оболочку и сохранения сравнения. Добавьте `network.send` только для `remote`. Разрешение в манифесте описывает запрос плагина. Решение принимает пользователь.

## Обмен данными

Один запуск получает один JSON в UTF-8 до конца стандартного ввода. В стандартный вывод запишите только объект ответа и завершите процесс с кодом 0. Отправляйте сообщения в `diagnostics`. Предел — 16 МиБ отдельно на запрос и ответ. Для удалённого вызова эти объекты передаются как тела HTTP-запроса и ответа.

```json
{"format":"ablate.signal/1","method":"background","algorithm_version":"1.0.0","parameters":{"slope_fraction":1},"input":{"time_s":[0,0.5,2,3,5],"cps":[10,11,14,116,120],"background":[0,2]}}
```

```json
{"status":"ok","algorithm_version":"1.0.0","result":[10,11,14,16,20],"corrected_cps":[0,0,0,100,100],"diagnostics":["Applied slope 2 CPS/s"]}
```

Массивы `time_s` и `cps` одинаковой длины, от 2 до 1 000 000 отсчётов. Время строго возрастает, интервалы могут различаться. `background` задаётся парой целочисленных индексов с нуля, обе границы включены. В режиме `despike` этого поля нет. Все числа конечные, абсолютное значение меньше 10³⁰. `parameters` содержит полный набор значений в заявленных границах. Ключи параметров начинаются с латинской буквы, далее допустимы латинские буквы, цифры и подчёркивания. Максимум 40 знаков.

Ответ должен содержать `status` со значением `ok`, `algorithm_version`, `result` и `diagnostics`. Диагностика — список до 32 однострочных сообщений по 512 знаков, допустим пустой список. Только для фона допускается `corrected_cps`. Оболочка сверяет его с разностью `cps − result` по каждому отсчёту. Сохраняйте порядок и длину ряда. Отрицательный чистый сигнал допустим.

Каждый контрольный пример включает `name`, `input`, `parameters`, `expected` и `atol`. Передавайте максимум 4096 отсчётов. Для фонового метода укажите в `expected` саму модель фона. Для фильтрации укажите обработанный ряд. Пример проходит, когда максимальное абсолютное отклонение от ожидаемого результата не превышает `atol` в CPS.

## Как проверить подпись независимо

Файл `.sciplugin` представляет собой ZIP из восьми записей. Отложите `signature.sig`, а для каждой из семи остальных записей вычислите SHA-256 исходных распакованных байтов. Составьте объект JSON вида `{"путь":"хеш"}` с путями через `/` и хешами из 64 строчных шестнадцатеричных цифр. Отсортируйте ключи по возрастанию кодовых точек Unicode, используйте UTF-8 без BOM, пробелов между полями и конечного перевода строки. Перед этими байтами поставьте ASCII-строку `SCI/1/package` и один нулевой байт.

Проверьте подпись Ed25519 этого сообщения. В `signature.sig` поле `algorithm` равно `Ed25519`, поля `public` и `signature` содержат соответственно открытый ключ длиной 32 байта и подпись длиной 64 байта в стандартном Base64. Сверьте SHA-256 декодированного открытого ключа с отпечатком издателя. Перечень путей, типы записей и допустимые размеры сверяйте по `sci_package.parse`. Изменение метаданных самого ZIP может повлиять на хеш пакета при сохранении его подписанных файлов.

## Автономные лицензии

Поле `license` обозначает условия использования, а `requires_license` управляет обязательной проверкой файла. Поддерживаются `free`, `academic`, `commercial`, `laboratory`, `node-locked`, `trial`, `perpetual` и `subscription`. Для `protected`, `node-locked`, `trial` и `subscription` задайте `requires_license: true`. Пакет-пример свободно запускается без файла лицензии.

Для пробной лицензии создайте копию `example` под именем `trial-example`. Измените `id` на `linear-trial`, `license` на `trial` и `requires_license` на `true`. Соберите пакет и выпустите лицензию тем же ключом. Укажите фактические данные получателя и дату.

```console
python sci_builder.py pack trial-example --key author.key --out linear-trial.sciplugin
python sci_builder.py license linear-trial.sciplugin --key author.key --holder "Lab" --expires 2030-12-31 --out lab.license
```

Для `trial` и `subscription` обязательна конечная дата включительно по UTC. Для `perpetual` дату не указывают. Для привязки `node-locked` получатель выполняет `python sci_builder.py machine` на целевом компьютере и передаёт автору полученную строку. Автор добавляет к команде `license` аргумент `--machine HEX`. Установка ОС заново может изменить этот идентификатор.

Передайте заказчику `.sciplugin` и `.license`. Получатель добавляет файл через **Паспорт метода → Лицензия → Добавить лицензию…**. На этой же вкладке кнопка **Код компьютера** показывает идентификатор для привязки. Проверяются подпись, ID плагина, тип лицензии, срок и заданная привязка. Лицензия сохраняется для совместимых обновлений с тем же ID, типом лицензии и ключом. Автономная проверка зависит от часов компьютера и не ведёт учёт одновременных рабочих мест.

## English guide

The two single-channel stages below use `ablate.signal/1`. The eleven local analysis methods use `ablate.analysis/1`. Start with [the input and result contracts](analysis-plugins.md), the `contracts/<method>/` examples or [the isotope overlap plugin](isotope-overlap.md). Enable `ui.menu` for a menu command, then add `ui.button` to request a processing panel button. Only interval detection can propose a project edit through this analysis contract. The user must confirm the new boundaries.

On Windows x64, run `python native_background/build.py trial` from the Scientific directory to build the sample using .NET Framework 4. Install `mean-trial.sciplugin`, compare the signing key fingerprint with the build output and grant access to background samples and background estimation. Enable the plugin, then import `mean-trial.license` on the License tab. The control case should return 4 CPS. This temporary key and 30-day license are for the demo only.

Run the following commands in `Scientific` with Python 3.15 from Sci. The builder uses CPython's OpenSSL 3, with an optional `cryptography` fallback. No Qt or Core installation is needed for packaging. Protect the unencrypted seed file in a private folder outside the package. Replace `HEX` with the fingerprint obtained independently from the publisher. Use a fresh output name for each build.

```console
python sci_builder.py keygen author.key
python sci_builder.py pack example --key author.key --out linear-demo.sciplugin
python sci_builder.py inspect linear-demo.sciplugin --fingerprint HEX
```

The builder validates data and signs an allowlist of files. It never runs the method or contacts its endpoint. The signature authenticates the package against the supplied key. Confirm the publisher separately before installation. In Ablate's Plugin Center, review the method passport, grant only the needed permissions, enable the plugin and run its controls. The included linear example estimates a baseline by least squares over the selected interval. Its two test cases are synthetic. Validate on independent reference materials before scientific use.

Use `example/manifest.json` as the complete schema for `ablate.scientific/1`. Supply a stable lowercase ID, package version, author, organization, purpose, input, output, units, applicability, limitations and algorithm version. A publication is optional. In `parameters.json` use numeric min/max/default values, a bool with a default, or a choice with choices and a default. In `ui.json` provide a label for each parameter. Include a README, license terms and one to eight controls in `validation/examples.json`. Each control has a name, input, parameters, expected result and absolute tolerance in CPS. At most 4096 samples per control. Each contract file is limited to 512 KiB. Total package and extracted sizes must each fit 32 MiB.

Choose one runtime. Local execution uses a single Python source (`python/open`) or standalone Windows x64 console EXE (`native/compiled` or `native/protected`). Compile on the author's machine. A restricted AppContainer process receives one UTF-8 JSON request on stdin until EOF. Write one JSON response to stdout and exit successfully. No project, third-party site packages or network access is required by the demo. `protected` enforces a signed license. Local binary distribution cannot guarantee confidentiality.

For `remote/remote` set platform to `https`, ship `runtime/service.json` with a public HTTPS URL and request `network.send`. Each POST requires explicit user approval. The service must return HTTP 200 JSON with no redirects. Its implementation stays on the server. A local package signature covers the endpoint configuration and cannot attest to server-side code.

The sample JSON above illustrates `ablate.signal/1`. Time in seconds strictly increases. Background indices are zero-based and inclusive. `background` with scope `background` takes only the selected baseline samples and returns a scalar in CPS. Scope `trace` allows a scalar or one modeled value per input sample. A `despike` method requires `trace`, receives no background indices and returns a complete filtered CPS array. Request the rights listed in the method table. The response includes status `ok`, the same algorithm version, result and diagnostics. Only a background method may include `corrected_cps`. Each corrected value must agree with the input minus its modeled baseline. The maximum message size is 16 MiB per direction.

For a signed offline license, set `requires_license` to `true` in the package and use the same author key. Run `python sci_builder.py license method.sciplugin --key author.key --holder Lab --out lab.license`. Include `--expires YYYY-MM-DD` for trial and subscription licenses. The date is inclusive in UTC. A perpetual license cannot have an expiry. A node-locked license needs `--machine HEX` from `python sci_builder.py machine` on the recipient's computer. Give the recipient only the signed package and entitlement. Local time checks cannot enforce concurrent seat counts.
