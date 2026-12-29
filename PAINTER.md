# MCP Socket для Substance 3D Painter — архитектура и грабли

> Пятая ветка семейства mcp-socket (Blender :9876, Maya :7777, Houdini :9897, Nuke :9897+офсет, **Substance 3D Painter :9890**).
> Протокол — общий mcp-socket / blender-mcp 1.6.x: JSON без framing-байта, линейный сканер границ документа, лимит запроса 5 МБ.

## Статус

- **v0.8.0** (29.12.2026) — 125 тулов (все 90 прежних сохранены): геометрические
  области (по мешам и тайлам) и маски областей; граф зависимостей материалов и
  защищённое обновление компонентов; декали из PNG с альфой; генератор трафаретов;
  20 процедурных генераторов текстур; обработка Height/Normal; 25 пресетов
  повреждений; инспекция и параметры SBSAR; каталог ресурсов; оценка ракурсов;
  упаковка каналов (ORM, RMA, MaskMap); пакетный экспорт и экспорт изолированной
  группы (.spsm); очередь операций и кэш; панель Painter (Bridge / Materials /
  Review / Operations / Checkpoints, Qt — лениво, без импорта на уровне модулей).
  Библиотеки: 25 материалов, 88 рецептов, 39 пресетов масок, 20 генераторов,
  14 профилей экспорта. Проверено в Painter 12.1 (английский интерфейс, один
  сет); границы проверки — `QA_v0.8.0.md`. Релизный zip — 60 файлов.

- **v0.7.0** (29.12.2026) — 90 тулов (все 60 прежних — с теми же именами и аргументами).
  Процедурные маски: пресеты и JSON-цепочки эффектов, проверка циклов и зависимостей,
  инспекция, реконструкция копии, смешивание. Material Builder: 10 многослойных
  PBR-материалов, глобальные параметры, детерминированные планы, варианты,
  переносимый JSON. 51 рецепт (METALS, PAINT, WEAR, CORROSION, DIRT, ENVIRONMENT,
  MANUFACTURING). 7 профилей экспорта (Blender Principled, Maya Arnold, Unreal,
  Unity URP/HDRP, Generic MR/SG). Визуальный контроль (турнтейбл, съёмка каналов,
  макро, контактные листы), анализ PNG/QImage, карты различий, PBR-валидация,
  оценка стоимости, preflight, отчёты транзакций. Модули `common`, `masks`,
  `materials`, `variants`, `presets`, `visual_review`, `image_analysis`,
  `pbr_validation`, `optimization`, `export_pipeline`, `transactions`,
  `capabilities`, `advanced`; данные — `material_library.json`,
  `export_profiles.json`, `recipes.json`. Проверено в Painter 12.1 на модели с одним
  текстурным сетом; ограничения — `QA_v0.7.0.md`.

- **v0.6.0** (29.12.2026) — 60 тулов, рабочие процессы. Инспекция: `bridge_capabilities`,
  `query_layers`, `inspect_effect`, `audit_project`, `anchor_dependencies`,
  `get_view_state`, `inspect_projection`, `get_geometry`. Рецепты: `list_recipes`,
  `apply_recipe` — 12 сочетаний Smart Mask + Grunge в `recipes.json`, `seed`, по
  умолчанию превью, создание через `execute=true`; ресурсы: `preview_resources`,
  `resource_io`. Маски и эффекты: `edit_mask`, `add_effect`, `edit_effect`,
  `move_effect`, `link_anchor_point`, `set_projection`, `set_geometry_mask`,
  `set_channel_source`. Структура: `transfer_layer` между сетами, `batch_edit`
  (план → `execute=true`, до 50 действий), `checkpoint`/`diff_checkpoint` (в памяти,
  восстанавливают только параметры совпавших узлов), `edit_session` (именованная
  группа «MCP Edits»). Вьюпорт: `set_camera`, `set_lighting`, `set_view_mode`,
  `capture_views`, `compare_variants`. Модули `effects.py`, `inspection.py`,
  `viewport.py`, `studio.py`; `SAFE` в `commands.py` — тулы, разрешённые в read-only.

- **v0.5.0** (28.12.2026) — 30 тулов: +8 операций со слоями и смешиванием
  (`set_blending_mode`, `set_channel_opacity`, `set_active_channels`, `create_group`,
  `duplicate_layer`, `move_layer`, `add_filter`, `add_anchor_point`). Дублирование,
  объединение и перенос идут через штатные команды видимой панели Layers; `move_layer`
  — физический драг мышью, только с `allow_mouse=true` (проверено на Windows, 100%).
  Новый модуль `authoring.py` (правки слоёв, сравнение, экспорт, бэйк), схемы тулов —
  `commands.py`.
- **v0.4.0** (28.12.2026) — 22 тула: +7 текстурирования (`create_fill_layer`,
  `add_generator`, `set_layer_parameters`, `apply_smart_material`,
  `compare_before_after`, `export_textures`, `bake_mesh_maps`). Экспорт и бэйк —
  отдельное согласие; SPP не сохраняется.
- **v0.3.0** (28.12.2026) — 15 тулов (+`get_layer_info`, `get_mesh_maps`,
  `search_resources`, `get_api_help`, `diagnose_substance`), режим
  `get_screenshot(mode="viewport")`. Доступ: каждый запрос несёт локальный токен
  (`.bridge-token` рядом с установленным скриптом, создаёт установщик); один процесс
  stdio держит блокировку записи 60 с после последней пишущей команды; установка
  `install.cmd --read-only` запрещает execute, повтор журнала и очистку кольца.
  Обслуживание: `diagnose.cmd` (пути, конфиги, UTF-8, тулы, соединение) и
  `uninstall.cmd` (папка плагина — в резервную копию, стандартные записи удаляются,
  изменённые сохраняются). Установщик не работает при запущенном Painter'е и прежнюю
  папку плагина переименовывает в `backup-…`, а не удаляет.

- **v0.2.1** (28.12.2026) — stdio в UTF-8 независимо от кодовой страницы Windows
  (`reconfigure` stdin/stdout; у клиентов, стартующих Python с легаси-кодировкой,
  `tools/list` таймаутил), ответы на MCP `ping` и `resources/templates/list`;
  установщик добавляет `-X utf8` в запись Codex, не падает на не-ASCII путях и всегда
  печатает примеры JSON/TOML; `build_release.py` не перезаписывает существующий zip.

- **v0.2.0** (28.12.2026) — автоустановщик. `install.cmd` (двойной клик или перетащить
  zip/папку релиза на него) сам находит папку плагинов Painter'а (Uninstall-ветка реестра,
  затем стандартные папки; Steam-сборки попадают в ту же ветку), берёт Python из
  поставки Painter'а — собственный Python пользователю не нужен — ставит флаг
  автозапуска и регистрирует сервер в найденных харнесах (ZCode — JSON, Codex — TOML;
  бэкап конфига, идентичная запись не переписывается); остальным печатает готовую запись.
  `--dry-run`, `--no-register`, `--skip codex`, `--only zcode`.
- **v0.1.0** (28.12.2026) — Painter 12.1.0 (Python 3.13.9, PySide6 6.8.6). 10 тулов.
- Офлайн-тест без Painter (реальный модуль моста на заглушке API, настоящий TCP +
  stdio-сервер подпроцессом): **18/18 PASS** — фреймер, ping, scene/hierarchy (в т.ч.
  кап узлов), исполнение кода (главный поток, print один раз, трейсбек, undo-скоуп,
  2-секундная команда), консоль, реестр, сессии + replay, stdio JSON-RPC. Песочница
  теста — приватный TEMP (реальные каталоги сессий/реестра не трогает).
- Живой GUI-тест ПРОЙДЕН 28.12 (Painter 12.1.0 запущен юзером): автозапуск по флагу
  сработал без клика («menu added» + «listening on 127.0.0.1:9890» в консоли); смоук
  **5/5**; `execute` идёт в MainThread (Python 3.13.9), print в кольце ровно один раз;
  пресеты экспорта и API читаются; значение выражения, трейсбек ошибки, 2-секундная
  команда; меню «MCP Socket» в меню-баре и окно статуса проверены глазами (скриншот).
  На реальном проекте (семпл JadeToad, 21 узел): `get_hierarchy` живьём; замена
  материала через `insert_smart_material` (мутация по явному запросу юзера) — скоуп
  ScopedModification подтверждён, см. «Факты API». Точное число шагов отмены API не
  читает (действия Undo/Redo в Qt — «already deleted»).
- Установлено в `<Documents>\Adobe\Adobe Substance 3D Painter\python\plugins\mcp_socket_substance\`
  (инсталлер); ZCode-конфиг — запись `substance` (порт :9890).

## Архитектура (как у всей семьи, два процесса)

```
ZCode ──stdio JSON-RPC──▶ substance_mcp.py (системный Python 3.14, stdlib only)
              ──TCP 127.0.0.1:9890──▶ mcp_socket_substance/server.py (внутри Painter)
```

Порт 9890 (вне диапазона офсетов Nuke 9897–9907), занят → автоофсет +1..+10.
Реестр экземпляров `%TEMP%\mcp_socket_substance_instances\` (heartbeat — daemon-поток,
10 с). JSONL-сессии `%TEMP%\mcp_socket_substance\sessions\` (гэп 10 с, хранить 30).

## Потоки (отличие от Nuke/Maya)

В Painter нет `executeInMainThread`. Команды из сокет-потока кладутся в `queue.Queue`,
а на главном потоке их разбирает `QTimer` (опрос 20 мс) — тот же приём, что в
`antifreeze_probe` отработал 18+ часов. Ответы уходят через writer-поток соединения
(медленный клиент не блокирует UI), сессия пишется только после реальной отправки.

- Таймер подключён один раз и переживает `importlib.reload`: слот смотрит всё вверх
  в globals модуля на момент вызова; глобали держатся через `_keep()`.
- Heartbeat-поток API не трогает: имя проекта для реестра обновляет главный поток
  (кэш, обновление на каждой команде и раз в ~5 с).
- Таймаут ZCode-клиента код в Painter НЕ прерывает (как во всей семье).

## Контракт плагина Painter (по исходникам загрузчика `substance_painter_plugins.py`)

- Плагин = Python-модуль/пакет в `<user resources>\python\plugins\` c `start_plugin()` /
  `close_plugin()`; при повторном включении меню вызывает `reload_plugin()` — он здесь
  перезагружает `server.py`/`ui.py`.
- **Никаких импортов `substance_painter` / PySide на уровне модуля** — интерпретатор
  падает молча до `start_plugin` (грабля probe v0.1.0). Всё лениво внутри функций.
- Автозапуск = QSettings `python_plugins/<имя>/launch_at_start = on` (на Windows —
  `HKCU\Software\Adobe\Adobe Substance 3D Painter\python_plugins\...`). Меню Python
  на старте само «нажимает» чекбокс, если флаг установлен; инсталлер ставит флаг
  заранее, но только если hive уже существует (иначе — подсказка ткнуть один раз).

## Факты API 12.1 (офлайн-доки `resources/python-doc`, сверены по исходникам)

- `ui.get_main_window()`, `ui.add_menu(QMenu)`, `ui.delete_ui_element()` — меню и окно.
- `layerstack.ScopedModification(name)` — группировка правок стека в один undo;
  имя показывается в истории Painter.
- `Node.get_blending_mode(channel)` / `get_opacity(channel)` — для слоя нужен
  `ChannelType` (для узла маски — `None`); мост берёт BaseColor стека.
- `GroupLayerNode.sub_layers()` — дети группы; `LayerNode.content_effects()` /
  `mask_effects()` — эффекты; `Stack.all_channels()` → `Dict[ChannelType, Channel]`.
- `project.name()` возвращает `None` для несохранённого проекта.
- `textureset.all_texture_sets()` — имя функции именно такое (не `get_all_*`).
- `layerstack.insert_smart_material(position, smart_material)` ждёт **ResourceID**
  (`resource.identifier()`), не `Resource` (иначе `'Resource' object has no attribute
  'url'`); возвращает **один** `GroupLayerNode` (смарт-материал разворачивается в группу),
  не список. Позиция «наверх стека» — `InsertPosition.from_textureset_stack(stack)`.
  Искать материал: `shelf.resources("<запрос>")`, тип — `SMART_MATERIAL`.
- Исключение внутри скоупа Painter помечает сам: `(from within ScopedModification
  "MCP Socket: execute_substance_code")` — живое подтверждение, что скоуп открыт.

## Чего в Painter нет

- **API стека отмены нет** (по докам единственное упоминание undo — ScopedModification):
  тула `undo_agent_session` здесь нет, replay не откатывается целиком.
- `properties` — только чтение; FPS/VRAM из API не отдаются.

## Установка

```
install.cmd                                   двойной клик из распакованного релиза
install.cmd  <release.zip | папка релиза>     перетащить zip или папку на него
```

Установщик (Python внутри, `install_substance_mcp.py`; cmd сам ищет интерпретатор —
сначала `resources\pythonsdk\python.exe` из поставки Painter'а, потом `py -3`):
находит `<Documents>\Adobe\Adobe Substance 3D Painter\python` (старые имена папок и
`SUBSTANCE_PAINTER_PLUGINS_PATH` тоже), копирует `mcp_socket_substance/` +
`substance_mcp.py`, ставит флаг автозапуска, регистрирует stdio-сервер в харнесах,
конфиг которых есть на машине. Команда сервера — Python из поставки Painter'а.
Проверено через настоящий cmd: без аргумента и с zip из пути с пробелом.

## Сборка релиза

`py build_release.py` → `out\mcp_socket_substance_v<VERSION>.zip` (версия читается из
`server.py`). В релизе только то, что нужно пользователю: `install.cmd`,
`install_substance_mcp.py`, папка `mcp_socket_substance` (мост + `substance_mcp.py`
внутри), README EN/RU, LICENSE, NOTICE — 10 файлов. Тесты, этот файл и скрипт
сборки — только в репозитории.

## Грабли

- Процесс называется `Adobe Substance 3D Painter.exe` (Adobe-дистрибуция), не
  `painter.exe` — проверки «запущен ли» смотрят оба имени.
- Встроенные плагины Adobe делают module-level импорты и живут — но пользовательские
  с ними падали; правило ленивых импортов остаётся.
- Строки в `print()` моста — только ASCII (кодировка консоли Windows).
- `tasklist` обрезает имя образа до 25 символов: проверка «Painter запущен» — по
  префиксу `image[:25]`, полное имя в выводе не встречается.
- ZCode перечитывает `mcp.servers` на лету: смена команды сервера рестартует его
  без новой сессии (проверено 28.12 при переходе на Python из поставки Painter'а).
- `ui.get_main_window().menuBar()` в Painter мёртв — `Internal C++ object
  (QMenuBar) already deleted`; своё меню искать через `findChildren(QtWidgets.QMenu)`
  или держать ссылку (`server._menu`), видимость — `menuAction().isVisible()`.
- Ошибки сниппета: stdio-слой этой ветки добавляет к сообщению stderr и хвост трейсбека
  (в ветках Nuke/Maya/Houdini stdio передаёт только `message` — кандидат на перенос).
