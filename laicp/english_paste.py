"""English captions for creating a plugin from pasted Python."""
EN = {
    "Задание для ИИ": "Copy AI prompt",
    "Копировать только описание контракта и синтетический пример.":
        "Copy only the contract and a synthetic example.",
    "Напиши одну функцию Python calculate(data, parameters) для Ablate. "
    "Верни только блок Python. Используй стандартную библиотеку. "
    "Функция получает словари и возвращает результат как значение Python. "
    "Чтение файлов, сеть и вывод в консоль не нужны. Сохрани форму результата.":
        "Write one Python function calculate(data, parameters) for Ablate. Return just a Python block. "
        "Use the standard library. The function takes dictionaries and returns a Python value. "
        "Do not use files, network access or console output. Preserve the result shape.",
    "Задание и синтетический пример скопированы. Данные проекта не включены.":
        "Prompt and synthetic example copied. No project data included.",
    "Из кода Python…": "From Python code…",
    "Научный плагин из кода Python": "Scientific plugin from Python code",
    "Метод и пример": "Method and example",
    "Загрузить пример": "Load example",
    "Проверить без запуска": "Check without running",
    "Подписать и сохранить…": "Sign and save…",
    "Готовый модуль с JSON через stdin и stdout": "Standalone module using JSON on stdin and stdout",
    "Вставить Python": "Paste Python",
    "Можно вставить ответ с одним блоком Python. При сборке код не запускается. "
    "Синтаксическая проверка не гарантирует безопасность или научную корректность.":
        "You can paste a reply with one Python block. Building does not run code. "
        "A syntax check cannot establish safety or scientific validity.",
    "Код Python": "Python code",
    "Проверьте входные данные и ожидаемый результат expected. Значения parameters по умолчанию "
    "берутся из настроек слева. Для нескольких примеров используйте массив JSON.":
        "Check the inputs and expected result. The parameters default to the settings on the left. "
        "Use a JSON array for multiple examples.",
    "Параметры и контроль": "Parameters and tests",
    "Необязательно": "Optional",
    "Текст лицензии будет включён в пакет.": "The package will include this license text.",
    "Условия лицензии": "License terms",
    "Файл ключа не зашифрован. Храните его отдельно. Код Python будет доступен получателю пакета.":
        "The key file is unencrypted. Store it separately. The recipient can read the Python code.",
    "Паспорт и лицензия": "Method and license",
    "Функция calculate(data, parameters) получает входные данные и настройки. "
    "Верните результат без оформления JSON. Доступен и вариант calculate(request).":
        "Use calculate(data, parameters) for inputs and settings, or calculate(request) for the full request. "
        "Return the result without encoding it as JSON.",
    "Можно указать только calculate(cps).": "You can also use calculate(cps).",
    "Введённый код сохранён в редакторе. Сверьте его и контроль с выбранным методом.":
        "Your edits are still in the editor. Check the code and tests against the selected method.",
    "Заменить код, параметры, контроль, ID и название выбранным примером?":
        "Replace the code, parameters, tests, ID and name with the selected example?",
    "Синтаксис и структура пакета проверены. Примеры не запускались.":
        "Checked syntax and package structure. Tests have not been run.",
    "Выберите новое имя пакета.": "Choose a new package filename.",
    "Ключ и пакет должны быть разными файлами.": "Choose separate files for the key and package.",
    "Подписать этот код своим ключом?": "Sign this code with your key?",
    "Пакет не будет установлен или запущен. Для проверки примеров после установки откройте паспорт метода.":
        "This will not install or run the package. After installation, open the method card to run the tests.",
    "Средний фон": "Mean background",
    "Медиана фона": "Median background",
    "Линейный фон по краям интервала": "Linear background from interval endpoints",
    "Фильтр одиночных всплесков": "Single spike filter",
    "Превышение, CPS": "Excess, CPS",
    "Размер кода ограничен 128 КиБ.": "The code limit is 128 KiB.",
    "Вставьте один блок Python или чистый код.": "Paste one Python block or plain Python code.",
    "Вставьте код Python.": "Paste Python code.",
    "Используйте кодировку UTF-8.": "Use UTF-8 encoding.",
    "Слишком сложное выражение Python.": "The Python expression is too complex.",
    "Оставьте одну функцию calculate.": "Keep one calculate function.",
    "Добавьте функцию calculate или выберите готовый модуль с JSON.":
        "Add a calculate function or select the standalone JSON module option.",
    "Вне функции оставьте импорты и определения. Для сценария выберите режим JSON.":
        "Keep only imports and definitions outside the function. For a script, select JSON mode.",
    "Для функции нужны обычные позиционные аргументы.": "Use positional parameters in the function.",
    "Допустимые аргументы функции": "Supported function parameters",
    "ID должен начинаться с латинской буквы. Допустимы a–z, цифры и дефис.":
        "Start the ID with a letter. Use lowercase a–z, digits and hyphens.",
    "Укажите условия лицензии.": "Provide the license terms.",
    "Укажите автора, назначение и ограничения метода.": "Enter the author, purpose and limitations.",
    "В параметрах нужен объект JSON.": "Use a JSON object for parameters.",
    "Для контроля укажите input и expected.": "Tests require input and expected.",
    "Проверьте входные данные контрольного примера.": "Check the test inputs.",
}
