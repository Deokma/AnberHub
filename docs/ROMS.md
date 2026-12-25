# AnberHub — библиотека ROM (локальный Preview)

AnberHub is a launcher and library manager; content acquisition is user-driven. Sources are added by the user via sources.json. AnberHub does not ship source configurations. Users are responsible for complying with source terms and using only files they are authorized to use.

## На консоли

1. Установи существующим способом папку приложения AnberHub и `AnberHub.sh` в Ports на muOS/Knulli. Запусти AnberHub, переключись на отдельную вкладку **ROMs**.
2. Выбери платформу. Отобразится обнаруженная папка ROM, список установленных файлов и доступные источники. Если показано предупреждение fallback, файлы лежат внутри `anberhub/roms/`, а прошивка может не сканировать их автоматически.
3. Подготовь JSON с конфигом своего разрешённого источника. Сохрани в `anberhub/sources.import.json` либо на собственном HTTPS-сервере. В ROMs выбери импорт JSON; введи `local` или HTTPS-адрес. Существующие конфиги не заменяются автоматически.
4. Выбери источник, введи HTTPS-адрес страницы или разрешённого файла, подтверди загрузку. Прогресс виден в обычном окне. При успехе ROM появляется в списке. АнберХаб не запускает эмулятор: для игры открой список ROM в самой прошивке.
5. Чтобы убрать ROM, выбери его в списке, нажми Y и отдельно подтверди. Удаляется только выбранный файл из проверенной папки; сохранения и другие файлы не затрагиваются.

## Реестр и папки

Реестр по умолчанию находится в `device/systems.json` (встроен во внутренний Python-пакет). В нём перечислены форматы, размер файлов, псевдонимы папок и информационные подсказки об эмуляторах. Системы: NES, SNES, GB, GBC, GBA, Mega Drive, Sega CD, 32X, PS1, NDS, PSP, N64, Dreamcast, MAME, FBNeo, PICO-8, ScummVM, Doom, PC Engine, Neo Geo Pocket, WonderSwan, Virtual Boy.

Приоритет: заданный переменной `ANBERHUB_ROMS` существующий корень, затем существующие домашняя папка roms, `/roms`, `/mnt/mmc/roms` (и варианты регистра), `/mnt/sdcard/roms`, `/userdata/roms`. Если существующего корня нет, выбирается собственный fallback `anberhub/roms`. В выбранном корне используется первый существующий безопасный псевдоним из реестра либо при установке создаётся первый допустимый. Просмотр не создаёт папки. Листинг ограничен 4096 файлами, чтобы не перегружать память устройства.

На muOS проверь в разделе ROMs, совпадает ли обнаруженный корень с папкой ROM на SD; на Knulli ожидаемый каталог обычно `/userdata/roms`, но проверять нужно именно отображаемый путь. Поддержка конкретной версии файлового менеджера/сканера прошивки пока не подтверждена на устройстве. Для нестандартной разметки используй локальную настройку `systems.json` в каталоге приложения и безопасные относительные имена папок из реестра; произвольные абсолютные пути в конфиге платформ не принимаются.

## Форматы по реестру

Форматы относятся к имени файла; работоспособность конкретного эмулятора не гарантируется. ZIP/7z/RAR обозначены отдельно как распаковываемые контейнеры.

| ID | Папки (по приоритету) | Прямые файлы | Распаковка | Макс. размер одного файла |
|---|---|---|---|---:|
| nes | nes, famicom | .nes, .fds, .unf, .unif | .zip, .7z, .rar | 64 MiB |
| snes | snes, sfc, superfamicom | .sfc, .smc, .fig, .swc | .zip, .7z, .rar | 64 MiB |
| gb | gb | .gb | .zip, .7z, .rar | 32 MiB |
| gbc | gbc | .gbc | .zip, .7z, .rar | 32 MiB |
| gba | gba | .gba | .zip, .7z, .rar | 64 MiB |
| megadrive | megadrive, genesis | .md, .gen, .smd, .bin | .zip, .7z, .rar | 128 MiB |
| segacd | segacd, megacd | .chd, .cue, .bin, .iso, .img | .zip, .7z, .rar | 1024 MiB |
| sega32x | sega32x, 32x | .32x, .bin, .md | .zip, .7z, .rar | 128 MiB |
| psx | psx, ps1, playstation | .chd, .cue, .bin, .iso, .img, .pbp, .m3u | .zip, .7z, .rar | 1024 MiB |
| nds | nds, nintendods | .nds | .zip, .7z, .rar | 512 MiB |
| psp | psp | .iso, .cso, .pbp | .zip, .7z, .rar | 2048 MiB |
| n64 | n64 | .n64, .z64, .v64 | .zip, .7z, .rar | 256 MiB |
| dreamcast | dreamcast, dc | .chd, .gdi, .cdi, .cue, .bin, .raw, .iso | .zip, .7z, .rar | 2048 MiB |
| mame | mame | .zip, .7z | нет | 1024 MiB |
| fbneo | fbneo, fba | .zip, .7z | нет | 1024 MiB |
| pico8 | pico-8, pico8 | .p8, .p8.png | .zip, .7z, .rar | 16 MiB |
| scummvm | scummvm | .scummvm | .zip, .7z, .rar | 16 MiB |
| doom | doom | .wad, .iwad, .pwad, .pk3 | .zip, .7z, .rar | 512 MiB |
| pcengine | pcengine, tg16 | .pce, .sgx, .chd, .cue, .bin, .iso | .zip, .7z, .rar | 1024 MiB |
| ngpc | ngpc, ngp | .ngp, .ngc | .zip, .7z, .rar | 64 MiB |
| wonderswan | wonderswan, ws, wsc | .ws, .wsc | .zip, .7z, .rar | 64 MiB |
| vb | vb, virtualboy | .vb, .vboy | .zip, .7z, .rar | 64 MiB |

## Источники

Схема та же, что в [PROVIDERS](PROVIDERS.md). Минимальная структура для собственного сервера (домен `example.test` условный, не работающий источник):

```json
{
  "sources": [
    {
      "id": "my-psx-library",
      "name": "My authorized PS1 backups",
      "license_note": "Only files I am authorized to download",
      "base_url": "https://example.test",
      "allowed_hosts": ["example.test"],
      "system": "psx",
      "max_hops": 4,
      "timeout": 20
    }
  ]
}
```

URL вводится явно в интерфейсе; при необходимости добавь правила HTML либо документированного POST API своего сервера по существующей схеме. Без `system` можно выбирать любой поддерживаемый system ID. Конфиг с `system: "psx"` виден для PS1; источник универсальный, если поле отсутствует. Поле не влияет на существующие пути портов. Не добавляй логины, пароли, закрытые токены в URL или в публикуемые конфиги.

## Безопасность и ограничения

- HTTPS 443, точный allowlist, проверка всех DNS-ответов на публичность и TLS с исходным hostname остаются обязательными. POST до четырёх запросов, ожидание не более 60 секунд и только разрешённые 307/308 редиректы в пределах того же хоста. Нет JavaScript, CAPTCHA, DRM bypass или произвольного выполнения кода.
- Прямые расширения и архивы определяются реестром; ZIP проверяется до загрузки central directory, для 7z/RAR используется опциональный libarchive, RLIMIT_AS 384 МиБ и тайм-аут 600 секунд. Максимум 8 ГиБ сжатых и распакованных данных, индивидуальный лимит системы и до восьми ROM-файлов. Большие диски или игры с большим количеством файлов могут потребовать ручного импорта.
- MAME/FBNeo: архивы ROM-сетов сохраняются целиком после проверки, не переименовываются отдельные составляющие. Doom PK3 также сохраняется как проверенный контейнер при прямой загрузке. Вложенные архивы не распаковываются рекурсивно. CUE/GDI/M3U разрешены лишь с безопасными ссылками на файлы в той же папке. ScummVM поддерживает только безопасные файлы-дескрипторы, данные игры нужно подготовить отдельно. Для многодисковых игр, ScummVM и других сложных layouts требуется проверка совместимости эмулятора; AnberHub не проверяет работоспособность ROM или лицензии по хешу. Копирование проверяет целостность данных, а не оригинальность образа.
- Защита от Zip Slip, ссылок, обхода путей и перезаписи остаётся обязательной. Сохранения и порты не затрагиваются. Никакого запуска ROM или эмулятора.
- Это preview: внешние источники и физический RG40XX H в этом цикле не тестируются, только синтетические данные.

## CLI (через прежний manage.sh)

```sh
manage.sh store rom-list APP PORTS all
manage.sh store rom-list APP PORTS psx
manage.sh store rom-config APP PORTS psx local
manage.sh store rom APP PORTS psx 'parser:my-psx-library|https://example.test/path/to/own-file.chd'
```

`APP` — папка данных AnberHub; `PORTS` — обычный аргумент совместимости, ROM-подсистема не использует его как целевой каталог. Результат листинга записывается атомарно в `.rom-list.tsv`, прогресс в `.store-status`. Удаление выполняй только через явно подтверждённое действие в UI.

Формат обновления остался прежним: `anberhub`, `manage.sh`, `catalog.tsv`; Python-код и реестр встраиваются в `manage.sh`.
