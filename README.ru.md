# MCP Socket для Substance 3D Painter

Локальный MCP-мост для Substance 3D Painter — ветка Painter семейства [mcp-socket](https://github.com/abyrvalg379/mcp-socket). Внутри Painter работает TCP-прослушиватель с тем же wire-протоколом, что и у моста для Blender (совместим с blender-mcp 1.6.x), поэтому любой MCP-клиент управляет Painter через типизированные инструменты.

**Автор:** Maksim Kovalev · **Версия:** 0.2.1 · **Лицензия:** GPL-3.0

*Documentation in English: [README.md](README.md)* · Заметки по архитектуре и особенностям Painter 12.1: [PAINTER.md](PAINTER.md)

## Как это работает

```
MCP-клиент → substance_mcp.py (stdio) → TCP 127.0.0.1:9890 → mcp_socket_substance/server.py (внутри Painter)
```

Python API и Qt в Painter доступны только из главного потока, поэтому каждая команда ставится в очередь и выполняется на главном потоке таймером `QTimer`; ответ передаётся в отдельный поток записи соединения (лимит клиента — 180 с). Протокол — один JSON-документ на запрос, без framing:

```
→ {"type": "ping", "params": {}}
← {"status": "success", "result": {...}}
```

При занятом порту мост проходит 9890→9900 (второй экземпляр Painter); реестр экземпляров в `%TEMP%` с heartbeat раз в 10 с отслеживает живые процессы.

## Инструменты (10)

| Инструмент | Назначение |
|------|---------|
| `ping_substance` | версия Painter, pid, порт, проект, число текстурных сетов |
| `execute_substance_code` | Python внутри Painter — API `substance_painter` прединжектирован, stdout/stderr перехватываются, значение переменной `result` возвращается в JSON-безопасном виде; упавший сниппет возвращает свой stderr и трейсбек; правки стека слоёв за один вызов группируются в один шаг отмены |
| `get_scene_info` | файл/имя/состояние сохранения проекта, флаг занятости, последний импортированный меш, активный стек, текстурные сеты (стеки, каналы, разрешение, меши, UV-тайлы), пресеты экспорта |
| `get_hierarchy` | дерево стека слоёв по текстурным сетам: тип, видимость, режим смешивания, непрозрачность, маска, эффекты, вложенные группы; ограничение `max_nodes`, `texture_set` сужает вывод |
| `get_screenshot` | **физический** снимок экрана через `QScreen.grabWindow` (корректен на масштабируемых мониторах, в отличие от `QWidget.grab`); `mode="window"` кадрирует окно Painter, `"screen"` оставляет весь экран; `focus=true` сначала поднимает Painter |
| `get_console_log` | кольцевой буфер stdout/stderr всего сеанса Painter — глобальный tee плюс перехват на выполнение (`last_n` / `filter` / `stream`) |
| `clear_console_log` | очистить кольцо |
| `list_instances` | живые экземпляры Painter из реестра в `%TEMP%` (pid, порт, версия, проект) |
| `replay_last_session` | **РАЗРУШАЮЩИЙ** повтор изменяющих команд последнего записанного сеанса (шаги только для чтения пропускаются, повторённые помечаются) |
| `get_session_log_path` | путь к новейшему JSONL-журналу сеанса |

## Эргономика для агента

- **Один вызов = один шаг отмены** — по умолчанию `execute_substance_code` открывает `layerstack.ScopedModification("MCP Socket: execute_substance_code")`: все правки стека слоёв за вызов откатываются одним Undo в Painter. `undo_chunk=false` выполняет код без группировки. API Painter не даёт доступа к стеку отмены, поэтому инструмента `undo_agent_session` в этой ветке нет — журнал сеанса служит аудиторским следом.
- **Журнал сеанса и повтор** — каждая записанная команда добавляет JSON-строку в `%TEMP%\mcp_socket_substance\sessions\`; пауза более 10 с начинает новый файл, хранятся 30 новейших. `replay_last_session` повторяет изменяющие команды и помечает шаги `replay: true`; без доступа к стеку отмены повтор нельзя откатить целиком — инструмент для одноразовых проектов.
- **Меню и окно** — пункт **MCP Socket → Open Window** открывает окно состояния: заголовок с версией, старт/стоп, путь к журналу сеанса, просмотр консоли.

## Установка

**Windows, один шаг:** закрыть Painter и MCP-клиенты, распаковать релиз и запустить `install.cmd` двойным кликом — или перетащить zip релиза на него. Установщик сам находит всё остальное: папку плагинов Painter'а, Python из поставки Painter'а (собственный Python не нужен), флаг автозапуска и конфигурации Codex / ZCode, найденные на машине, где он регистрирует сервер (конфиг сначала копируется в бэкап; уже существующая такая же запись не переписывается). Для любого другого MCP-клиента установщик печатает готовые для вставки примеры JSON и TOML. Перезапустите MCP-клиент.

Затем запустить Painter — прослушиватель стартует автоматически на `127.0.0.1:9890` (занятый порт → +1…+10 для второго экземпляра).

| Параметр | Действие |
|--------|--------|
| `install.cmd --dry-run` | показать план, ничего не меняя |
| `install.cmd --no-register` | установить только плагин и напечатать запись конфига |
| `install.cmd --skip codex` / `--only zcode` | не трогать конфиг харнеса / зарегистрировать только в одном |

Любая ОС или вручную: `python install_substance_mcp.py` (Python 3.8+, Painter закрыт). Если в вашей конфигурации флаг «launch at start» хранится иначе — отметьте `mcp_socket_substance` в меню **Python** один раз, Painter запомнит выбор.

### Подключение из любого MCP-клиента

Версия 0.2.1 использует UTF-8 для обмена по stdio независимо от кодировки Windows. Для Codex установщик также добавляет `-X utf8`. В других клиентах достаточно указать Python из Painter и путь к скрипту. Сверьте формат настроек с вашим клиентом. Пример JSON приведён ниже.

```json
{
  "mcpServers": {
    "substance": {
      "command": "C:\\Program Files\\Adobe\\Adobe Substance 3D Painter\\resources\\pythonsdk\\python.exe",
      "args": ["C:\\Users\\you\\Documents\\Adobe\\Adobe Substance 3D Painter\\python\\plugins\\mcp_socket_substance\\substance_mcp.py"]
    }
  }
}
```

Клиенты с TOML-конфигурацией:

```toml
[mcp_servers.substance]
command = 'C:\Program Files\Adobe\Adobe Substance 3D Painter\resources\pythonsdk\python.exe'
args = ["-X", "utf8", 'C:\Users\you\Documents\Adobe\Adobe Substance 3D Painter\python\plugins\mcp_socket_substance\substance_mcp.py']
```

`--port 9891` или переменная окружения `SUBSTANCE_MCP_SOCKET_PORT` выбирает второй экземпляр Painter.

## Smoke-тест

Инструменты репозитория (в релизный zip не входят):

```
python tests/socket_smoke.py substance   # живой мост, только чтение
python test_offline.py                   # без Painter
```

`tests/socket_smoke.py` обращается к живому мосту по сырому TCP и отправляет только команды чтения (`ping`, `get_scene_info`, `get_hierarchy`, `list_instances`, `get_session_log_path`) — безопасно запускать во время работы. `test_offline.py` исполняет реальный модуль моста и установщик на заглушке API по настоящему TCP и stdio-сервер как подпроцесс (19 проверок). Тот же скрипт без аргументов проверяет ветки семейства для Blender (`:9876`), Maya (`:7777`), Houdini (`:9877`) и Nuke (`:9897`). `python build_release.py` собирает релизный zip.

## Безопасность

Только localhost, без аутентификации; `execute_substance_code` выполняет произвольный Python внутри Painter — это инструмент одной рабочей станции для связки «художник + агент», а не сервис. Не открывайте порт наружу.

## Связанные инструменты

- [mcp-socket](https://github.com/abyrvalg379/mcp-socket) — ветка для Blender (контрольные точки отмены, кольцо консоли, FBX-пресеты пайплайна, офскрин-рендер)
- [mcp-socket-maya](https://github.com/abyrvalg379/mcp-socket-maya) — ветка для Maya
- [mcp-socket-houdini](https://github.com/abyrvalg379/mcp-socket-houdini) — ветка для Houdini
- [mcp-socket-nuke](https://github.com/abyrvalg379/mcp-socket-nuke) — ветка для Nuke
- [PROKLADKA](https://github.com/abyrvalg379/prokladka) — FBX-мост Blender ↔ Maya ↔ Houdini ↔ UE
