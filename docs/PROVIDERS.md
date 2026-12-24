# AnberHub 0.2.2 Preview: пользовательские провайдеры

## Структура и стек

```text
src/main.cpp                 SDL2: выбор типа, ввод ID/URL, импорт, прогресс
src/custom_sources.hpp       сохранение до 5 ссылок на игру, старый TSV совместим
device/providers.py          валидатор JSON, CSS-подмножество, regex, TLS, резолвер
device/source_bridge.py      одноразовый HTTP-мост на 127.0.0.1:случайный порт
device/store_install.py      загрузка чанками, staging, проверка и установка
device/archive_reader.py     libarchive через ctypes (7z/RAR, только чтение)
examples/sources.json        3 opt-in шаблона, не включаются в активный каталог
tests/test_providers.py      offline-многошаговая загрузка, безопасность, 7z, bridge
tools/package.py             сборка прежнего трёхфайлового update-архива
```

Нативный проект использует C++17/SDL2 и Python 3, поэтому Node.js/Express/axios/cheerio/unzipper не требуются. Код backend целиком в четырёх Python-файлах; `urllib.parse`, `http.client`, `ssl`, `HTMLParser`, `re`, `zipfile` и встроенный HTTP-сервер — стандартная библиотека. Для 7z/RAR используется системный libarchive, опционально. Скрипты встраиваются в `manage.sh` как zipapp; обновлятор не меняет формат архива. Не устанавливаются браузеры и нет выполнения JS.

## Конфигурация

Файл `anberhub/sources.json` содержит `{ "sources": [...] }`, максимум 24 объекта и 128 КиБ. Каждый источник:

```json
{
  "id": "my-backups",
  "name": "My legal backups",
  "base_url": "https://example.test",
  "license_note": "Only my original game files",
  "allowed_hosts": ["example.test", "cdn.example.test"],
  "platform_map": {"PC":"windows","GBA":"gba"},
  "game_url_template": "{base_url}/{platform}/{game}",
  "selectors": [{"css":"a.download","attr":"href"}],
  "archive_selectors": [{"css":"a[href$=\".zip\"]","attr":"href"}],
  "archive_patterns": ["href=\"([^\"]+\\.zip)\""],
  "inline_patterns": ["fileUrl\\s*=\\s*\"([^\"]+\\.(?:zip|7z|rar))\""],
  "headers": {"User-Agent":"AnberHub/0.2.2"},
  "max_hops": 6,
  "follow_redirects": true,
  "timeout": 20
}
```

- `id`: lowercase ASCII, 1–40 символов; латинские буквы, цифры, `_`, `-`. `name` и `license_note` — подписи, не подтверждение права скачивать. `base_url` обязателен. `allowed_hosts`: до 16 точных хостов, включая базовый; без wildcard, только HTTPS/443. Все переходы и редиректы проходят одну проверку, в том числе CDN.
- `game_url_template`: допускаются `{base_url}`, `{platform}`, `{game}`, `{repo}`. UI принимает явный URL либо `auto`; `auto` подставляет PC и slug названия выбранного порта. `repo` задаётся при вызове `game_url` из API, а не угадывается. Не все порты имеют рецепт, пока доступно 7 существующих рецептов. Свободно распространяемые ROM из примеров не устанавливаются как порт автоматически.
- `selectors` для HTML-переходов, `archive_selectors` для ссылок на архив. CSS-подмножество: `tag`, `.class`, `#id`, `[attr]`, `[attr="value"]`, `^=`, `$=`, `*=`; комбинации одного элемента, без descendant/combinator/`:has`, XPath и JS. `attr`: `href`, `src`, `data-url`, `content`. Если найдено несколько подходящих URL, загрузка останавливается, конфиг нужно уточнить.
- `archive_patterns` ищет ссылки в HTML, `inline_patterns` — строки внутри `<script>`, без выполнения кода. Regex с 0–1 захватывающей группой; совпадение ограничено по времени и объёму. Поддерживаются пути `.zip`, `.7z`, `.rar`, с query у ссылки полученной от сайта; введённые в UI адреса без query/секретов. Формы логина, JavaScript-генерируемые URL и CAPTCHA не поддерживаются. Для документированных и разрешённых API доступен опциональный блок ajax_steps.
- `headers`: только `User-Agent`, `Referer`, `Cookie`. Cookie вводится владельцем только в локальный конфиг, передаётся только базовому хосту, не журналируется. Referer явно настроенного HTTPS-хоста из allowed_hosts, без query; автоматический Referer только для того же хоста. Удалённый JSON с Cookie отвергается. Не коммитить персональный `sources.json`; на FAT/exFAT права файла не являются надёжной защитой токенов.
- `max_hops`: 1–8 GET-шагов (включая архив и redirect); `timeout`: 2–60 секунд бездействия на соединении; `follow_redirects`: boolean. 403/404 не обходятся: отображается ошибка, повторной атаки на сайт нет. 2 МиБ лимит HTML; 8 ГиБ compressed/expanded с учётом свободного места. Загрузка 1 МиБ чанками, два часа общий предел загрузки.
- `required_license`: необязательное fail-closed правило `{ "css":"a[rel=\"license\"]", "attr":"href", "values":["https://creativecommons.org/publicdomain/zero/1.0/"] }`. Отсутствие точной метки останавливает загрузку. Метка не заменяет проверку правообладателя.

## Опциональный POST API (ajax_steps)

Только для документированных API источников, которые разрешают автоматизацию загрузки. Блок применяется после обычного HTML-разрешения, если ссылка не найдена; обязательная метка лицензии проверяется раньше. Старые JSON без блока работают как прежде. Максимум четыре POST-запроса (включая редиректы), независимо от GET-бюджета. Для POST разрешены только редиректы 307/308 на тот же хост; 301/302/303 и передача формы другому хосту отклоняются.

- `url` и `form`: шаблоны с `{base_url}`, `{current_url}`, ранее захваченными переменными. `method` должен быть `POST`; форма кодируется как application/x-www-form-urlencoded. Подстановки не могут изменять разрешённый хост или добавлять новые заголовки.
- `headers`: X-Requested-With, Origin, Referer. Origin и Referer ограничены точными разрешёнными HTTPS-хостами. Произвольные заголовки и cookie jar не поддерживаются.
- `response_json`: проверка JSON (максимум 2 МиБ). `capture_regex` и `capture_name`: одна захватывающая группа или весь match, только для последующих шагов. `delay_from_regex` и `delay_default`: ожидание в диапазоне 0–60 секунд, значение вне диапазона отклоняется. SIGTERM/SIGINT прерывают ожидание штатно.
- `extract_regex` извлекает ссылку на архив; `extract_unescape` разрешает нормализовать экранированные слэши. Финальный URL должен быть HTTPS на allowed_hosts и указывать на поддерживаемый архив. Запросы к реальным источникам не выполнялись.

### ROM-платформы

Опциональное поле `system` принимает идентификатор из реестра (например, `psx`); отсутствие поля означает универсальный источник. Для портов поле не меняет прежний механизм. Отдельный раздел ROMs использует те же правила HTTPS, DNS/TLS pinning, метки лицензии и ajax_steps, но выбирает допустимые расширения конкретной системы, включая прямые ROM-файлы. См. [инструкцию ROMs](ROMS.md).

## Импорт и UI

1. Подготовить JSON самостоятельно. Скопировать файл на SD как `anberhub/sources.import.json` рядом с `catalog.tsv` либо разместить JSON на своём HTTPS сервере. Готовые шаблоны находятся в `examples/sources.json`, но не активируются автоматически.
2. В AnberHub открыть поддерживаемую игру в PortMaster, нажать Y → My sources → Import JSON file. Оставить `local` или ввести HTTPS URL JSON, нажать Start. Импорт проверяет схему, не скачивает игры, не перезаписывает существующий конфиг с таким же ID и отличающимися параметрами.
3. Открыть My sources ещё раз, выбрать `+ JSON parser source`. Ввести ID из файла и Start; затем адрес страницы игры или `auto`, Start. Экранная клавиатура: D-pad выбирает символ, A вводит, Y удаляет, Start сохраняет, B отменяет. USB-клавиатура работает (F5 сохраняет).
4. Выбрать сохранённый источник и нажать A. Для передачи в backend используется `manage.sh store parser <app> <ports> <recipe-id> 'parser:my-backups|https://example.test/page'`. Старая прямая ссылка хранится как раньше; запись `parser:<id>|<url>` уходит в отдельный `custom-parsers.tsv`, поэтому старый `custom-sources.tsv` остаётся читаемым 0.2.1 при откате. Всего пять записей на игру. Удаление Y убирает только ссылку.
5. В Python одноразовый локальный мост принимает POST `/install` с телом `{ "sourceConfig":"my-backups", "gameUrl":"https://example.test/page", "targetDir":"sonicmania" }`. Порт выбирает ОС; случайный токен авторизации передаётся только локальному клиенту. `targetDir` — ID папки рецепта, а не произвольный путь. Принимается ровно тот запрос, который выбрал пользователь. После передачи сервер закрывается; основной поток разрешает URL и скачивает архив. Так как UI нативный, CORS браузера отсутствует; открытого CORS-прокси и постоянного сетевого сервиса нет. Прогресс передаётся штатным атомарным `.store-status` и опрашивается SDL. Если Content-Length отсутствует, отображаются МБ вместо процента.
6. ZIP проверяется перед распаковкой; 7z/RAR разрешены лишь если системный libarchive доступен и декомпрессор проходит ограничения памяти и времени. Пакет временный, проверяется совпадение рецепта (корень или одна верхняя папка), затем штатный `install_assets` проверяет хеши и записывает только нужные файлы. Существующие отличающиеся файлы и сохранения не перезаписываются. ZIP/7z/RAR не запускаются как программы.

## Примеры

`examples/sources.json` — три **шаблона для ручной проверки**, не автоматические каталоги и не испытанные загрузки. У itch.io разрешены только опубликованные автором прямые GET-архивы; если страница требует кнопки покупки, JS или авторизации, адаптер честно не работает. Пример лицензии: [DMG vs. Super Game Boy](https://drludos.itch.io/dmg-vs-super-game-boy). Для GitHub [официальная документация](https://docs.github.com/en/repositories/releasing-projects-on-github/linking-to-releases) описывает release assets; [Big2Small](https://github.com/mdsteele/big2small) — GPL-3 исходный код. У archive.org требуется явный public-domain/CC0 маркер и проверка права. Если сайт изменил разметку или требует зеркала, настраивать только проверенные разрешённые ссылки. Никаких коммерческих ROM, музыкальных файлов или готовых игровых данных в примерах и релизе нет. Никакие игровые архивы внешне не скачивались при реализации.

## Сборка и запуск ARM64

Из корня checkout в Linux/WSL, с ARM64 SDK, который уже используется AnberHub:

```bash
cmake -S . -B build/host -DCMAKE_BUILD_TYPE=Release
cmake --build build/host --target anberhub --parallel 3
bash tools/build-muos.sh
python3 tools/package.py --out build/local-release-0.2.2
python3 tests/test_providers.py
python3 tests/test_owned_store.py
python3 tests/check_link_native.py --ui
python3 tests/check_install_native.py
python3 tests/test_device.py
python3 -m unittest discover -s tests -p 'test_link*.py'
```

ARM64 `anberhub-0.2.2.tar.gz`, `release.tsv`, `AnberHub-muOS-preview.zip` находятся в указанном каталоге. Бинарник SDL ARM64 использует glibc не новее 2.34, Python и TLS нужны на самой консоли (muOS PortMaster `/opt/python` предпочтителен). Проверить `python3 --version`, `python3 -c 'import ssl; print(ssl.OPENSSL_VERSION)'`, `python3 -c 'import ctypes; ctypes.CDLL("libarchive.so.13")'`. Последняя проверка только для 7z/RAR. Не устанавливать неподдерживаемые пакеты на системный раздел; при отсутствии libarchive использовать ZIP.

## Ограничения и безопасность

- HTML и regex ограничены, TLS проверяется, DNS-адрес pinned к проверенному публичному IP до TLS; внутренние IP, credentials в URL и неразрешённые редиректы отвергаются. Никаких wildcard-хостов, remote code execution, headless browser, CAPTCHA/DRM bypass. Необходимо уважать лицензии и условия источника.
- Путь архива не используется напрямую как путь установки. Zip Slip, абсолютные пути, `..`, symlink/hardlink, дубли case-insensitive, зашифрованные ZIP, слишком длинные списки и превышение места отвергаются. Staging удаляется при отказе. Центральная директория ZIP ограничена 16 МиБ до загрузки в память. 7z/RAR через дочерний процесс с RLIMIT_AS 384 МиБ и тайм-аутом 600 секунд; большие словари могут быть отвергнуты. Не доверять незнакомым архивам: хеширование файлов проверяет целостность копирования, а не лицензию и не безопасность содержимого.
- Данные игры не включаются в приложение. Неизвестные порты/ROM без рецепта не устанавливаются. Steam/GOG/Link остаются отдельными источниками; эта подсистема не заменяет авторизацию/проверку лицензии магазина. GOG прямой вход ещё не реализован.
- Реальные сторонние сайты и физическая RG40XX H в этом цикле не испытаны. Тест 7z выполнен на локальной синтетической копии; RAR зависит от libarchive и требует отдельной проверки на реальном архиве.

## Multi-platform metadata catalogs

See [Source catalogs](SOURCE_CATALOG.md) for optional `catalog` configuration, scoped caches and ROM UI details.
