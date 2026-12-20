# Прототип «один тред — темы и артефакты» в форке Chainlit

Дата: 20.12.2026. Ветка: `feat/thread-artifacts-prototype` (от `dev`, HEAD `8faece2a`, 3.0.0a48).
Постановка: `docs/research/Один_тред_изменения_интерфейса.md`, макет `Один_тред_макет.html` (W1–W7, M1–M9).
Пути ниже — от корня форка; номера строк — по HEAD ветки на 20.12.

Цель прототипа: показать владельцу в форке, без TMAPI и LLM, как живут в одном треде много
быстрых поисков и много артефактов. Что видно: чип адреса над полем ввода, реестр «Всё в этом
чате», дерево в истории, вкладки артефактов, лимит. Всё новое в интерфейсе делаем в форке.
Данные и решения «агента» — в демо-приложении с фейковыми данными.

## Решения 20.12 (владелец)

0. **Закреплённая вкладка реестра в панели — последней.** Волна 2, п. 2, её можно отложить. До
   неё реестр открывается тапом по чипу и виден деревом слева.
1. **Карточка артефакта в ленте — элемент движка форка, а не демо.** Как она устроена — §1.6:
   строка в ленте с полем `artifact`, данные карточки лежат в узле `cl.Artifacts`, рисует
   встроенный компонент фронтенда. Runtime-JSX приложения не участвует.
2. **Чип:** «→ T2 · Чехлы · A2»; при выбранной только теме — «→ T2 · Чехлы»; после «×» —
   приглушённый «Всё в этом чате · N» без крестика.
3. **Мигание чипа при смене темы самим человеком — оставляем**, как в постановке («человеком или
   агентом»). Посмотрим вживую.
4. **«Новый чат» на лимите** — полоса форка `LimitBar` над полем ввода плюс текстовая карточка
   приложения.

---

## 1. Граница: движок и приложение

### 1.1. Что уже есть и что не изобретаем

| Нужно                                                                | Уже есть                                                                                                                                       | Где                                                                                     |
| -------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------- |
| Вкладка на артефакт                                                  | слоты панели `cl.Sidebar.set_slot("art-A2", …, title=…)`, стабильные id, персист                                                               | `backend/chainlit/sidebar.py:47-174`, `ws/sidebar.py:115-316`                           |
| Незакрываемая вкладка                                                | `closable=False`                                                                                                                               | `ws/sidebar.py:86`, `sidebar.py:53`                                                     |
| Переключить вкладку, не поднимая панель на телефоне                  | правило «телефон отклоняет поднятие» в клиенте                                                                                                 | `libs/react-client/src/useChatSession.ts:185-227`                                       |
| Кнопки-коллбэки без регистрации в сессии                             | `POST /project/action` ищет коллбэк только по `name` (`controllers/project.py:1074-1100` → `runner.py:932-948`); готовая кнопка `ActionButton` | `frontend/src/components/chat/Messages/Message/Buttons/Actions/ActionButton.tsx`        |
| Ключ движка в `steps.metadata`, вынимаемый на чтении                 | `STEP_ACTIONS_KEY = "__actions"` и `split_step_actions`                                                                                        | `persistence/records.py:31`, `persist.py:115-145`                                       |
| Кнопки на карточке с `aid`                                           | `callAction` / `@cl.action_callback`, payload принадлежит приложению                                                                           | `callbacks.py:377`, `runner.py:932-948`                                                 |
| Структурированное намерение в сообщении                              | `Step.metadata` доходит до приложения нетронутым                                                                                               | `tests/ws/test_message_metadata.py:1-10`, `MessageComposer/index.tsx:110`               |
| Состояние сессии → кадр → персист в metadata треда → холодное резюме | образец: панель (`__sidebar`) и композер (`__composer`)                                                                                        | `persist.py:62-79, 229-276, 326-343`, `runner.py:414-444`, `handshake.py:310-334`       |
| Мигание при изменении                                                | `animate-handle-flash`, перезапуск через `key={pulse}`, базовая линия на первом кадре сессии                                                   | `tailwind.config.js:121-141`, `SidebarHandle.tsx:90-97`, `useElementSidebar.ts:236-280` |
| «Новый чат»                                                          | `NewChat` + `useChatInteract.clear()`                                                                                                          | `frontend/src/components/header/NewChat.tsx`, `useChatInteract.ts:63`                   |
| Фоновая работа, не запирающая композер                               | `runner.launch_background`                                                                                                                     | `runner.py:179-200`, `background.py`                                                    |

### 1.2. Новый примитив движка: `cl.Artifacts`

Модель берём с панели, не с композера. `Composer.set` заменяет состояние целиком
(`composer.py:35-52`), и адрес стирался бы каждым вызовом приложения. Активный адрес меняют
обе стороны: пользователь (чип, «×», дерево, реестр) и приложение (агент). Поэтому нужны `rev` и
правило ответа, как в `ws/sidebar.py:426-498`.

**Что держит движок и почему:**

1. **Дерево тем и артефактов как проекция для отображения.** Каждый узел — id, тема, родитель,
   вид, заголовок, статус, саммари до 200 символов, `slot`, `badge`. Нужно движку: дерево рисуют
   три места форка — чип, реестр, история слева — и оно должно пережить reload и холодное
   резюме без `on_chat_resume`. Так уже работают `__sidebar` и `__composer`
   (`runner.py:434-444`).
2. **Активный адрес `{topic, aid?}`.** Это единственное, что меняет и пользователь, и
   приложение. Истина — в движке; приложение читает `cl.Artifacts.address()` или
   `message.address`.
3. **Счётчики лимита (`used`).** Считает движок по дереву: тем = `len(topics)`, поисков = число
   корней (`parent is None`), артефактов = `len(artifacts)`. Определение одно, в модели. Клиент
   получает готовые числа в кадре и сам их не пересчитывает. Максимумы задаёт приложение
   (`set_limits`): владельцу нужны числа в `billing_plans.json`, это файл приложения.
4. **Отказ сверх лимита — только на добавление.** `upsert` _нового_ корня или _новой_ темы
   сверх максимума бросает `ArtifactLimitError`; `can_add(root=…, new_topic=…)` позволяет
   спросить заранее. Числа конфигурируемые, поэтому `used > max` — законное состояние. Тред,
   начатый при старых лимитах, без исключения восстанавливается (`artifacts_from_meta`),
   принимает `replace`, `set_limits` с меньшим максимумом и обновления существующих узлов.
   Закрыто только добавление. Решать, что считать поиском и когда блокировать, — дело
   приложения: оно вызывает `can_add` до платного действия.
5. **Карточка артефакта в ленте** (решение 20.12, п. 1). Ровно одна на артефакт, обновляется на
   месте. Устройство — §1.6.

**Что остаётся приложению и почему:**

- Данные артефакта (карточки, S3, `index.json`). Это доменная истина; запись движка —
  проекция для экрана. При расхождении приложение вызывает `cl.Artifacts.replace(state)`
  (например, в `on_chat_resume`). Двух равноправных истин нет.
- Решение агента «к какой теме относится сообщение» и переключение (`cl.Artifacts.select`).
- Содержимое вкладки `art-*` и политика «открыт активный и два последних» — через
  существующий `cl.Sidebar`.
- Содержимое карточки: факты, миниатюры, действия и их коллбэки. Движок отвечает только за
  форму и за то, что карточка одна.
- Текстовая карточка лимита «В этом чате больше не ищем» и кнопка «Продолжить». Кнопка «Новый
  чат» — в форке (см. ниже): действие приложения не умеет начать новый тред на клиенте.

**API (новый файл `backend/chainlit/artifacts.py`, модель — в `backend/chainlit/ws/artifacts.py`,
по образцу пары `sidebar.py` / `ws/sidebar.py`; причина та же — `ws/session.py` не может
импортировать модуль, который тянет `chainlit.context`, см. докстринг `ws/sidebar.py:12-19`):**

```python
class Artifacts:
    async def upsert_topic(id: str, title: str, *, related: Sequence[str] = ()) -> None
    async def upsert(id: str, *, topic: str, kind: str, title: str,
                     parent: str | None = None,
                     status: Literal["running", "ready", "partial", "failed"] = "running",
                     summary: str = "", slot: str | None = None, badge: str | None = None,
                     card: ArtifactCard | None = None,  # None — карточку не трогать
                     select: bool = False) -> None      # ArtifactLimitError, ValueError
    async def remove(id: str) -> None                    # ValueError, если есть дети
    async def select(topic: str, aid: str | None = None) -> None   # «агент переключил»
    async def clear_selection() -> None
    async def set_limits(*, topics: int | None, searches: int | None, artifacts: int | None) -> None
    async def replace(state: ArtifactsState) -> None
    def can_add(*, root: bool, new_topic: bool = False) -> bool
    def next_id(parent: str | None = None) -> str        # "A3" / "A1.2"
    def address() -> ArtifactAddress | None
    def state() -> ArtifactsState
```

Каждый метод работает как `Sidebar`: мутирует модель, затем `persist.patch_artifacts(session)`,
затем шлёт один кадр `artifacts.state`. Тема и родитель проверяются в модели: тема должна
существовать, родитель — существовать и быть в той же теме. ID выбирает приложение, `next_id`
лишь подсказывает номер по конвенции постановки.

**Вкладка панели при выборе — половина клиента, а не движка.** Ответ сервера без `force` на
телефоне гасится (`useChatSession.ts:198-227`), так что `open` из шторки (M4 → M3) через кадр
сервера ничего бы не открыл. Поэтому `artifacts.user` модель панели не трогает. Панельную
половину клиент делает сам через `useElementSidebar.dispatch`, как `SidebarHandle`
(`SidebarHandle.tsx:39-55`):

- `select` → `activate(slot)`: скаляр, сервер отвечает молчанием, панель не поднимается («на
  телефоне панель не поднимается»);
- `open` → `activate(slot)` + `show`: явное действие человека, на телефоне честно поднимает
  оверлей.

Правило одно: кадр `sidebar.state` в ответ на `artifacts.user` не идёт.

**Хук `@cl.on_artifact_select(address: ArtifactAddress | None, op: Literal["select", "open"])`.**
`sidebar.user` идёт мимо runner (`connection.py:526-531`), а закрытую вкладку `art-*` заново
заполнить может только приложение. Хук зовётся **только когда нужен**: на `select`/`open`, если
у узла нет `slot` или этот слот сейчас не открыт в `session.sidebar`. Тогда клиентский
`activate` получает отказ, а приложение пересобирает слот: на `open` — с `activate="force"`, на
`select` — с `activate=False`. Отсюда `op` в сигнатуре.

Запуск — через `runner.launch_background` (`runner.py:179`): выбор темы не должен запирать
композер. Хук обязан терпеть параллельный `on_message`. Регистрация — по образцу
`action_callback` (`callbacks.py:377`, `config.py:533-555`, поле в `CodeSettings`). На `select`
из самого приложения хук не зовётся: оно знает, что переключило.

**Итог волны 1 (агент B): точные сигнатуры и решения по контракту.** Сверяться с этим блоком,
а не с наброском выше.

```python
import chainlit as cl
# cl.Artifacts — все методы статические; мутирующие — async
await cl.Artifacts.upsert_topic(id: str, title: str, *, related: Sequence[str] = ())
await cl.Artifacts.upsert(id: str, *, topic: str, kind: str, title: str,
        parent: str | None = None, status: Literal["running","ready","partial","failed"] = "running",
        summary: str = "", slot: str | None = None, badge: str | None = None,
        card: cl.ArtifactCard | None = None, select: bool = False)  # -> None
await cl.Artifacts.remove(id: str)
await cl.Artifacts.select(topic: str, aid: str | None = None)   # ValueError, если адреса нет
await cl.Artifacts.clear_selection()
await cl.Artifacts.set_limits(*, topics: int | None = None, searches: int | None = None,
        artifacts: int | None = None)                            # все None — счётчика нет
await cl.Artifacts.replace(state: cl.ArtifactsState)
cl.Artifacts.can_add(*, root: bool, new_topic: bool = False) -> bool
cl.Artifacts.next_id(parent: str | None = None) -> str          # "A3" / "A1.2"
cl.Artifacts.next_topic_id() -> str                              # "T3" (нет в наброске)
cl.Artifacts.address() -> cl.ArtifactAddress | None
cl.Artifacts.state() -> cl.ArtifactsState                        # модель, только читать

cl.ArtifactCard(kind_label="", progress=None, progress_text="", facts=[], thumbs=[], more=0,
                actions=[])          # actions: список cl.Action — движок сам приводит к проводу
cl.ArtifactFact(label, value)        # позиционно: cl.ArtifactFact("карточек", "20")
cl.ArtifactThumb(url, price="", label="")
cl.ArtifactAddress(topic, aid=None)
cl.ArtifactTopic(id, title, related=[]), cl.ArtifactNode(...)   # для replace()
cl.ArtifactsState(topics=[], artifacts=[], active=None, limits=None, rev=0)
cl.ArtifactLimitError                # .which ∈ {"topics","searches","artifacts"}, .used, .max

@cl.on_artifact_select
async def on_select(address: cl.ArtifactAddress, op: Literal["select", "open"]) -> None: ...

msg.address  # cl.Message.address: cl.ArtifactAddress | None — в on_message
```

Модель — `backend/chainlit/ws/artifacts.py`, фасад — `backend/chainlit/artifacts.py`.

Решения, которых не было в наброске:

- **`rev` и ход пользователя.** Применённый молча `artifacts.user` `rev` **не двигает**: клиент
  локально `rev` не двигает (§4), и сдвиг на сервере делал бы следующий тап «устаревшим», то
  есть полным кадром. Здесь сознательное отличие от панели. `rev` растёт только на мутациях
  приложения.
- **Когда зовётся хук.** Только `select`/`open` с `aid`, у узла которого нет `slot` или этот
  слот не открыт в `session.sidebar`. Не зовётся на тему без `aid`, на `clear`, на отказ
  (неизвестный адрес) и на `cl.Artifacts.select`.
- **Лимит `artifacts` распространяется и на детей.** Любой новый узел считается в `artifacts`,
  корень ещё и в `searches`, `new_topic` — в `topics`. `can_add(root=False)` проверяет только
  `artifacts`.
- **Узел не переезжает.** `upsert` существующего узла с другой темой или другим родителем —
  `ValueError`.
- **`replace`** переносит `card_step` по id и удаляет шаги карточек исчезнувших узлов. Если
  `state.limits` равно `None`, лимиты остаются прежними. `rev` и `card_step` из аргумента
  игнорируются. Адрес берётся **из аргумента** (`state.active`, заново разрешённый по новому
  дереву): `active=None` в аргументе снимает выбор пользователя. Приложение, которое хочет
  его сохранить, передаёт `cl.Artifacts.address()` в `state.active`.
- **Текст карточки (`output`)** обновляется тихо: в транскрипте и в строке, без кадра. Иначе
  после reload, в общем треде и в поиске по истории осталось бы «running».
- **Какой шаг карточка — решает дерево, а не ключ.** На резюме `artifact` ставится шагу, только
  если его называет `card_step` узла. Ключ `__artifact` вынимается из metadata всегда.
- **Адрес из `message.send` — целиком или ничего.** `aid`, которого нет или который живёт в
  другой теме, превращается в `None`, а не в «только тема».

### 1.3. Адрес сообщения: типизированное поле в `message.send`

Выбор: **клиент шлёт адрес, который показывал чип, а движок сверяет его с моделью.** Ключа в
`metadata` нет.

Почему не «сервер штампует адрес из модели». Гонка: чип показывал T2, агент переключил на T1,
кадр `artifacts.state` ещё в пути, человек жмёт Enter. Штамп из модели отнёс бы «покажи
дешевле» к T1, а человек его не видел. Постановка называет чип явной привязкой (раздел «К чему
относится сообщение», п. 1), поэтому адрес — то, что было на экране.

Почему не ключ в `Step.metadata`. Если движок сверяет адрес (несуществующий `aid` → `None`
плюс предупреждение), он правит словарь, который `test_message_metadata.py` закрепляет как
нетронутый. Если не сверяет — приложение получает непроверенный адрес из браузера, а сервер
здесь принципиально сам разрешает адреса из браузера (`SidebarUser.element_id`,
`protocol/client.py:130-133`). Поэтому — типизированное поле:
`MessageSend.address: ArtifactAddress | None`.

Путь на сервере: `connection.py:512-515` → `CallbackRunner.on_message(session, step, files,
address)` (`ws/session.py:117`) → `runner.on_message` / `_process` / `record_user_message`
(`runner.py:781-841`) → `cl.Message.address` (новый атрибут, `message.py`). Сверка — в
`record_user_message`, против `session.artifacts`. Ответ на ask (`runner.py:785-797`) адрес
игнорирует.

Отложено: хранить адрес на шаге (ключ движка `__address` в `steps.metadata`, вынимается как
`STEP_ACTIONS_KEY`, `persist.py:132-145`) и рисовать «→ T2» на пузыре пользователя после reload.

### 1.4. Мигание чипа

Мигание целиком на стороне клиента: поля «мигни» на проводе нет. Иначе повтор кадра после
reload мигал бы. Атом `artifactsPulseState {session, pulse}`. Первый кадр сессии — базовая
линия, как в `noteSidebarNews` (`useElementSidebar.ts:255-262`: `news.session !== session`). Любой
следующий кадр, где `active` изменился, даёт `pulse + 1`. Локальный выбор пользователя тоже даёт
`pulse + 1`: постановка требует мигания «человеком или агентом». Анимация — `animate-chip-flash`
(новые keyframes рядом с `handle-flash`, `tailwind.config.js:121-141`), 2–3 итерации,
`motion-reduce:animate-none`, перезапуск через `key={pulse}`.

### 1.5. Персист и восстановление: ключ `__artifacts` в пяти местах

Ключ движка регистрируется в пяти местах, и одно из них легко пропустить:

1. `persist.py:68` — `ENGINE_METADATA_KEYS |= {ARTIFACTS_META_KEY}` (через это же — `_VOLATILE_STATE`, `:76-79`).
2. `persist.py:326-343` — `thread_state` пишет `state[ARTIFACTS_META_KEY] = artifacts_meta(session.artifacts)` после фильтра.
3. `runner.py:434-444` — в `_resume` рядом с композером: `session.artifacts = artifacts_from_meta(engine_metadata.get(ARTIFACTS_META_KEY))`.
4. `ws/handshake.py:322-334` — в `restore()` после `session.send(session.composer)` и до `TaskIndicator`: `session.send(artifacts_frame(session.artifacts))`. Пустое состояние тоже отправляется — по той же причине, что композер.
5. `controllers/project.py:151-153` — `PRIVATE_METADATA_KEYS` повторяет множество литералом, а ключи импортирует из `ws/*` (`:106-107`), не из `persist`. Так и оставляем: добавляем `ARTIFACTS_META_KEY` из `chainlit.ws.artifacts`. Импорт `ENGINE_METADATA_KEYS` из `persist` протащил бы в контроллер `chainlit.context`. Пятое место закрывает тест (§6).

Новая функция `persist.patch_artifacts(session)` устроена как `patch_composer` (`persist.py:259-276`).
Патч пишется на **каждую** мутацию, включая `select`. У панели `activate` не пишется
(`persist.py:240-243`), но выбор темы редок и задаёт адрес сообщений: потерять его при падении
дороже одной записи.

`artifacts_meta` = кадр без `rev`, как `sidebar_meta` (`ws/sidebar.py:344-370`). Запись
компактная, при лимите 20 узлов — до ~6 КБ. Нераспознанная запись даёт пустое состояние и
предупреждение (`ws/composer.py:62-75`). На холодном резюме `rev` начинается с 0.

Поле сессии `self.artifacts = ArtifactsState()` (`ws/session.py`, рядом с `:313-319`).
`session.clear` (новый чат) освобождает сессию целиком (`connection.py:533-539`), ничего
дополнительно не нужно. На клиенте `clear()` сбрасывает атомы (§4).

### 1.6. Карточка артефакта — элемент движка

**Почему не custom element и не новый тип элемента.** Свойства `CustomElement` сериализуются в
`content` (`element.py:503-506`) и уходят блобом в хранилище (`persist.py:154-205`). Значит,
каждое обновление карточки — загрузка блоба плюс кадр `element.upsert`, а без хранилища карточка
не переживёт холодное резюме. Новый тип в `Element` (`payloads.py:266-277`) повёл бы туда же: те
же строки `elements`, тот же блоб. А данные карточки движок и так держит: это узел артефакта в
`session.artifacts`, который персистится в `__artifacts` и приходит кадром `artifacts.state`.

**Устройство: карточка = шаг ленты, который ссылается на узел.**

- **Позиция в ленте** — обычный шаг (`assistant_message`), который движок создаёт сам при первом
  `upsert(..., card=…)` для этого `aid`. На проводе у шага новое поле `Step.artifact: str | None`
  (aid). В базе оно лежит ключом движка `__artifact` в `steps.metadata`; на чтении его вынимают,
  как `__actions` (`persist.py:132-145`, `controllers/project.py:323-336`). Миграции нет.
- **Данные** — `ArtifactNode.card` в модели `cl.Artifacts`. Клиент рисует шаг с `artifact` из
  атома `artifactsState` по `aid`. Обновление на месте получается само собой: любой `upsert`
  шлёт `artifacts.state`, карточка перерисовывается, кадров `element.*` и записей `elements` нет.
- **«Одна на артефакт»** — инвариант модели. Узел помнит `card_step` (id шага), и повторный
  `upsert` новый шаг не создаёт. `card_step` персистится вместе с узлом, поэтому после холодного
  резюме вторая карточка тоже не появится.
- **Текст шага** (`output`) = «A1 · Поиск по фото · Смартфон — 20 карточек, ¥410–980». Это
  запасной вид там, где атома нет (общий тред, `ReadOnlyThread`), и строка для поиска по истории:
  `thread_page_query` ищет по `steps.output` (`statements.py:375-388`). При живом атоме текст не
  рисуется.
- **В `chat_context` шаг не попадает** (`chat_context.add` для него не зовётся): карточка — экран,
  а не реплика. Агент видит реестр через `cl.Artifacts.state()`.
- **`remove(aid)`** удаляет и шаг карточки (`step.delete` + `persist.delete_step`).

**Что в карточке (`payloads.ArtifactCard`):**

| Поле                                                                           | Что                                                                          | Где видно                                                     |
| ------------------------------------------------------------------------------ | ---------------------------------------------------------------------------- | ------------------------------------------------------------- | ----- |
| из узла: `id`, `topic` (+ название темы), `kind`, `title`, `status`, `summary` | строка «A1 · Поиск по фото · T1», заголовок, статус-бейдж                    | везде                                                         |
| `kind_label: str`                                                              | человеческое имя вида («Поиск по фото»): `kind` — машинная строка приложения | везде                                                         |
| `progress: float                                                               | None`(0…1),`progress_text: str`                                              | полоса и строка «Ищу в каталоге 1688…» при `status="running"` | везде |
| `facts: list[ArtifactFact{label, value}]`, до 4                                | «20 карточек», «¥410–980», «8 фабрик»                                        | везде                                                         |
| `thumbs: list[ArtifactThumb{url, price, label}]`, до 4; `more: int`            | лента миниатюр с ценой и «+16»                                               | только телефон (M1), на компьютере карточка компактная (W2)   |
| `actions: list[Action]`, до 3                                                  | кнопки → коллбэки приложения через существующий `POST /project/action`       | телефон: во всю ширину столбиком; компьютер: строкой          |

Ограничения проверяет движок (`ValueError`): фактов и миниатюр не больше 4, действий не больше
3, `progress` в пределах [0, 1], `url` миниатюры не `data:`. Последнее нужно, потому что карточка
лежит в `__artifacts`, а та — в metadata, которая уходит в список истории (§2).

«Открыть» — встроенный жест, а не одно из трёх действий: тап по заголовку или по миниатюре шлёт
`artifacts.user open` (§1.2). Поэтому на долю приложения остаются все три кнопки (M1: «Смотреть
20 карточек» = открыть, «Давай я разберу выдачу», «Собрать шорт-лист»).

Действия — существующая структура `Action` (`payloads.py:311-330`): `name` → `@cl.action_callback`,
в `payload` приложение кладёт `aid`. Регистрировать в сессии ничего не нужно: маршрут ищет только
коллбэк (`controllers/project.py:1074-1100`). Кнопки рисует существующий `ActionButton`.

**API:**

```python
await cl.Artifacts.upsert("A1", topic="T1", kind="search_photo", title="Смартфон",
    status="running",
    card=cl.ArtifactCard(kind_label="Поиск по фото", progress=0.3,
                         progress_text="Ищу в каталоге 1688 · 5 кредитов"))
...
await cl.Artifacts.upsert("A1", topic="T1", kind="search_photo", title="Смартфон",
    status="ready", summary="20 карточек, ¥410–980, 8 фабрик", badge="20",
    card=cl.ArtifactCard(kind_label="Поиск по фото",
        facts=[cl.ArtifactFact("карточек", "20"), cl.ArtifactFact("цены", "¥410–980")],
        thumbs=[cl.ArtifactThumb(url=…, price="¥410"), …], more=16,
        actions=[cl.Action(name="analyze", label="Давай я разберу выдачу", payload={"aid": "A1"}), …]))
```

`card=None` оставляет карточку как есть; новая `card` заменяет её целиком — по той же логике, что
у `Composer`: состояние говорится полностью.

**Размер.** У 20 узлов с карточками (URL миниатюр, а не data-URI) запись `__artifacts` — около
20–30 КБ. Чтобы список истории не возил её 20 раз за страницу, `list_threads`
(`controllers/project.py:754-774`) проецирует `__artifacts` до дерева без `card` (`artifacts_tree_meta`
в `ws/artifacts.py`). Исключение — `card.kindLabel`, он остаётся как `card: {kindLabel}`:
им дерево подписывает узел, и без него один и тот же узел в активном и неактивном треде
читался бы по-разному (просьба D1). `cardStep` снимается. Холодное резюме читает полную запись.

---

## 2. Дерево в левой панели истории

**Активный тред** — только из кадра `artifacts.state` (атом). Запись в списке тредов для него
устаревает с первым изменением.

**Неактивные треды** — данные уже приезжают. `POST /project/threads`
(`controllers/project.py:754-774`) → `ThreadService.page` → `row_to_thread`
(`persistence/services.py:586-599`) отдаёт `metadata` целиком, ключи движка не вырезаются
(вырезает только маршрут общего доступа, `project.py:342-347, 811-815`). Значит,
`thread.metadata.__artifacts` уже лежит в `threadHistoryState`, и нового REST для прототипа не
нужно. Одна правка: `list_threads` урезает `__artifacts` до дерева без карточек (§1.6). Оба
поведения закрепляем контроллерным тестом (§6): дерево в списке есть, карточек нет.

Когда список перезапрашивается: первый показ и первое взаимодействие нового треда
(`ThreadHistory.tsx:43-62, 136-141`). Для неактивных тредов этого достаточно: их дерево меняется
только в их собственной сессии.

Риск: список отдаёт всю `metadata`, вместе с `user_session` приложения. В демо карточки в
`user_session` не кладём (§5). У panda размер metadata надо проверить до выката (§8).

Как рисуем. Под строкой треда в `ThreadList.tsx:406-468` — `ThreadArtifactTree`.

- На компьютере — до артефактов. Активный тред раскрыт; другие свёрнуты в «· 2 темы» и
  раскрываются по клику на шеврон. Внизу активного дерева — счётчик «Поисков 2 из 6» (W1–W7).
- На телефоне (`useIsMobile`) — только темы: «T1 · Смартфон · 3».

Клик по узлу:

- в активном треде — `select` (или `open` для артефакта);
- в неактивном — `navigate('/thread/<id>')` и запрос фокуса в атом `artifactFocusRequestState
{threadId, topic, aid}`. Слушатель отправляет `select`, когда `currentThreadId` совпадёт и
  придёт первый `artifacts.state` этой сессии. Это последняя задача волны 2, её можно отложить
  (§7).

Ограничение среды: левая панель есть только при `requireLogin && dataPersistence`
(`frontend/src/hooks/useHasLeftSidebar.ts`). В Cypress-приложениях БД нет: ни одно
`cypress/e2e/*/main.py` не задаёт `DATABASE_URL`. Поэтому дерево в истории проверяем в vitest, а
вживую — в демо с `DATABASE_URL` (§5).

---

## 3. Протокол

Всё меняется одним блоком (AGENTS.md п. 5), затем
`uv run --no-project --directory backend scripts/gen_protocol_types.py`.

**`protocol/payloads.py` (новое):**

```python
ArtifactStatus = Literal["running", "ready", "partial", "failed"]

class ArtifactAddress(Struct, rename="camel", omit_defaults=True):
    topic: str
    aid: str | None = None

class ArtifactTopic(Struct, …):
    id: str
    title: str
    related: list[str] = []

class ArtifactNode(Struct, …):
    id: str
    topic: str
    kind: str                      # строка приложения: search_photo, shortlist, …
    title: str
    parent: str | None = None
    status: ArtifactStatus = "running"
    summary: str = ""
    slot: str | None = None        # слот панели, который открывает выбор
    badge: str | None = None       # «20», «7» — число в дереве и в чипе
    card: ArtifactCard | None = None   # карточка в ленте (§1.6)
    card_step: str | None = None       # id шага карточки; «одна на артефакт»

class ArtifactFact(Struct, …):
    label: str
    value: str

class ArtifactThumb(Struct, …):
    url: str
    price: str = ""
    label: str = ""

class ArtifactCard(Struct, …):
    kind_label: str = ""
    progress: float | None = None
    progress_text: str = ""
    facts: list[ArtifactFact] = []      # ≤ 4
    thumbs: list[ArtifactThumb] = []    # ≤ 4
    more: int = 0                       # «+N»
    actions: list[Action] = []          # ≤ 3, существующий payloads.Action

class ArtifactCount(Struct, …):
    used: int = 0
    max: int | None = None

class ArtifactLimits(Struct, …):
    topics: ArtifactCount = ArtifactCount()
    searches: ArtifactCount = ArtifactCount()
    artifacts: ArtifactCount = ArtifactCount()
```

**`protocol/server.py` (новое):**

```python
class ArtifactsState(_Msg, tag="artifacts.state"):
    topics: list[ArtifactTopic] = []
    artifacts: list[ArtifactNode] = []  # в порядке создания; дерево — по parent
    active: ArtifactAddress | None = None
    limits: ArtifactLimits | None = (
        None  # None — приложение лимитов не задало, счётчика нет
    )
    rev: int = 0
```

Добавить в `ServerMsg` (`server.py:365-391`) и в `__all__`.

**`protocol/payloads.py` (изменённое):** `Step.artifact: str | None = None` (`payloads.py:122-153`).
В `StepPatch` поле не добавляется: шаг карточки движок после создания не правит, данные идут
через `artifacts.state`.

**`protocol/client.py` (новое и изменённое):**

```python
ArtifactsOp = Literal["select", "clear", "open"]


class ArtifactsUser(_Msg, tag="artifacts.user"):
    op: ArtifactsOp
    topic: str | None = None
    aid: str | None = None
    rev: int = 0


class MessageSend(_Msg, tag="message.send"):  # client.py:87-89
    message: Step
    file_references: list[FileRef] = []
    address: ArtifactAddress | None = None  # новое
```

Добавить в `ClientMsg` (`client.py:147-155`).

Правило ответа на `artifacts.user` — как у `apply_user_op` (`ws/sidebar.py:426-461`):

- `select`/`open`/`clear` при совпавшем `rev` — молчание (клиент уже применил). Для модели
  адреса `open` — то же, что `select`; разница только в клиентской половине панели и в `op`
  хука;
- устаревший `rev`, неизвестный `topic`/`aid` — полный `artifacts.state`;
- `sidebar.state` в ответ не идёт никогда (§1.2).

**Тесты протокола и документация в том же изменении:**

- `backend/tests/protocol/samples.py` — образцы `artifacts.state` с узлом, у которого есть `card`
  (рядом с `:125-138`), `step.upsert` с `artifact`,
  `artifacts.user` и `message.send` с `address` (рядом с `:165`);
- `backend/tests/protocol/test_coverage.py:204-206` — `artifacts.state` в `NEW_SERVER_TAGS`,
  `artifacts.user` в `NEW_CLIENT_TAGS`;
- `backend/tests/socketspec/` — словарь проверит `test_vocabulary.py`. Поле `Given.artifacts`
  (`spec.py:117`) и посев (`native.py:444-457`) требуют `session.artifacts`, поэтому они у
  агента B в волне 1, а не здесь;
- `backend/chainlit/protocol/README.md`, `docs/architecture/backend.md` §4 (сейчас «24 server
  tags, 6 client tags» — счёт устарел ещё до нас: в `ClientMsg` 7 ветвей),
  `docs/architecture/client.md` §4 (таблица тегов, «All 23 server tags», «The seven client
  tags»), докстринг `_dispatch` (`connection.py:483`, «Six tags»);
- заглушка `'artifacts.state': () => {}` в `useChatSession.ts` (рядом с `:463-490`):
  `ServerMsgHandlers` — отображение по всем тегам, и без заглушки новый тег не компилируется ни у
  одного фронтенд-агента.

---

## 4. Фронтенд

**Где состояние.** Recoil, как всё остальное (`client.md` §3). Новые атомы — в новом файле
`libs/react-client/src/artifactsState.ts`: `state.ts` трогать не нужно, прецедент —
`composerState.ts`.

- `artifactsState: IArtifactsState` = `{topics, artifacts, active, limits, rev}`; по умолчанию
  пустое, никогда не `undefined`;
- `artifactsPulseState: {session?: string, pulse: number}`;
- `artifactFocusRequestState` (волна 2).

**`libs/react-client/src/useArtifacts.ts` (новый):**

- `applyArtifactsOp(state, op)` — чистая функция, экспортируется и тестируется отдельно, как
  `applySidebarOp` (`useElementSidebar.ts:44`);
- `noteArtifactsPulse(prev, next, session)` — чистая;
- хук `useArtifacts()` → `{state, address, select(topic, aid?), clear(), open(aid), tree}`.
  `dispatch` применяет операцию локально и шлёт `artifacts.user` с последним `rev`; локальная
  операция `rev` не двигает;
- `tree` — производное: темы → корни → дети, порядок как в массиве.

**`useChatSession.ts`.** Обработчик `artifacts.state` записывает атом целиком и считает пульс
через `useRecoilCallback` + `snapshot` (правило «атом не пишется внутри апдейтера»,
`client.md` §3). Сессию берёт из `sessionIdRef`, как `applySidebarFrame`.

**`useChatInteract.ts`.**

- `sendMessage` (`:123-143`) получает третий необязательный аргумент `{address?: IArtifactAddress
| null}`. Если его нет, адрес берётся из снимка атома в момент отправки. Через этот путь идёт
  и `sendUserMessage` custom-элементов, так что кнопки элементов тоже несут адрес.
- `clear()` (`:63`) сбрасывает `artifactsState` и `artifactsPulseState`.
- `index.ts` экспортирует хук, атомы и типы.

**Компоненты (новая папка `frontend/src/components/artifacts/`):**

| Файл                     | Что делает                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| ------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `AddressChip.tsx`        | Чип над полем ввода: «→ T2 · Чехлы · A2», одна строка, `truncate`. Крестик шлёт `clear`. Тап открывает `RegistrySheet`. Слой мигания `key={pulse}`. При выбранной только теме — «→ T2 · Чехлы». После «×» — приглушённый «Всё в этом чате · N» без крестика (решение 20.12, п. 2). Без дерева не рисуется вовсе.                                                                                                                                                                                                                              |
| `ArtifactRegistry.tsx`   | Реестр «Всё в этом чате». Шапка со счётчиками: «Поисков 2 из 6 · тем 2 из 3»; цвет `destructive` при `used >= max`. Под ней дерево тем и артефактов со статусом, `badge`, саммари одной строкой и «→ открыть». Один компонент на три места: шторка, (волна 2) вкладка панели, (частично) история.                                                                                                                                                                                                                                             |
| `RegistrySheet.tsx`      | Компьютер: `Popover` или `Dialog`, привязанный к чипу (`ui/popover.tsx`, `ui/dialog.tsx`). Телефон: нижняя `Sheet` на 2/3 экрана (`ui/sheet.tsx`). Тап по строке — `select` и закрыть; «→» — `open`.                                                                                                                                                                                                                                                                                                                                          |
| `LimitBar.tsx`           | Строка под чипом при `searches.used >= searches.max`: «Поисков 6 из 6 · в этом чате больше не ищем» и кнопка «Новый чат». Кнопка повторяет логику `NewChat.tsx` (выносим в хук `useStartNewChat`, чтобы не копировать). Поле ввода не блокируется: вопросы по найденному задавать можно.                                                                                                                                                                                                                                                      |
| `ThreadArtifactTree.tsx` | Дерево под строкой треда в истории (§2).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `ArtifactCard.tsx`       | Карточка в ленте (§1.6), читает узел из атома по `aid`. Строка «A1 · Поиск по фото · T1», заголовок, статус-бейдж (`running` — полоса `ui/progress.tsx` + `progressText`; `failed` — `destructive`), саммари в 1–2 строки, факты чипами. Миниатюры только `max-md`: горизонтальная прокрутка, цена поверх, «+N» последним. Действия через `ActionButton`: `max-md:flex-col max-md:w-full`, на компьютере строкой. Тап по заголовку или миниатюре → `open`. Без узла в атоме (общий тред, кадр ещё не пришёл) — `output` шага обычным текстом. |

**Изменяемые файлы:**

- `frontend/src/components/chat/Messages/Message/index.tsx:134-196` — ветка: у шага есть
  `artifact` → `<ArtifactCard aid=…/>` вместо `MessageContent`; кнопки шага (`MessageButtons`)
  не рисуются, у карточки свои;
- `libs/react-client/src/types/step.ts` — `artifact?: string` (`toWireStep`/разбор кадра
  пропускают поле);
- `frontend/src/components/chat/index.tsx:234-251` — монтировать `AddressChip` и `LimitBar` над
  `ChatFooter` и только в живом чате, по той же причине, что `SidebarHandle`. На телефоне язычок
  стоит `bottom-full mb-3` у композера (`:238`): чип ставим в ту же строку слева, язычок
  остаётся справа (M2). Оба остаются над клавиатурой, потому что прикреплены к подвалу.
- `frontend/src/components/LeftSidebar/ThreadList.tsx:406-468` — `ThreadArtifactTree` под
  `SidebarMenuItem`; для `thread.id === currentThreadId` — из атома, для остальных — из
  `thread.metadata?.__artifacts`, разобранного тем же конвертером, что кадр.
- `frontend/tailwind.config.js:121-141` — keyframes и анимация `chip-flash`. Safelist не нужен:
  класс использует сам форк. Safelist расширяем, только если демо-элементам нужен утилитарный
  класс, которого нет в хосте (AGENTS п. 7).
- Переводы: `backend/chainlit/translations/en-US.json` и `ru.json` (именно `ru`, не `ru-RU`),
  ключи `artifacts.chip.*`, `artifacts.registry.*`, `artifacts.limit.*`. В компонентах —
  `defaultValue`, как в `SidebarHandle.tsx:57-64`. Проверка — `chainlit lint-translations`; если
  он требует ключи во всех локалях, D владеет всем каталогом `backend/chainlit/translations/`.
  Panda подаёт переводы из своего `src/.chainlit/translations/`, поэтому
  после бампа ключи нужно туда слить (CLAUDE.md panda).

**Отложено из фронтенда:** M3 (артефакт на весь экран с чипами темы и кнопкой «Спросить про
A1»), системная «назад» Android для шторки и оверлея, M8 (строка фонового прогона), пометка
«→ T2» на пузыре пользователя.

---

## 5. Демо-приложение

**Где.** `cypress/e2e/thread_artifacts/`, а не `backend/chainlit/sample/`. Причины:

- `public/elements` раздаётся из каталога приложения (`plugin.py:358-366`, `self._public_dir`);
  у `sample/` своего `public/` нет, и он едет в колесо;
- та же папка служит фикстурой Cypress — по образцу `cypress/e2e/custom_element/`.

**Файлы:**

- `main.py` — приложение;
- `fake.py` — детерминированный генератор карточек;
- `public/elements/SearchResults.jsx` — содержимое вкладки `art-*` (единственный custom element
  демо; карточка в ленте — движковая, §1.6);
- `public/thumbs/*.svg` — 12 картинок-заглушек для миниатюр: раздаются по `/public/…`, поэтому
  URL короткие, а не data-URI, которые движок не примет в карточку (§1.6);
- `.chainlit/config.toml`, `chainlit.md`, `spec.cy.ts`.

**Запуск для владельца** (с деревом в истории):

1. отдельная база, не `chainlit_pytest` и не база panda (AGENTS п. 6), например
   `chainlit_artifacts_demo` в контейнере `chainlit-test-pg`;
2. `litestar database upgrade` по `docs/architecture/backend.md:776`;
3. `DATABASE_URL=… CHAINLIT_AUTH_SECRET=… uv run chainlit run
cypress/e2e/thread_artifacts/main.py -h`.

Без `DATABASE_URL` работает всё, кроме истории.

**Вход.** `@cl.password_auth_callback` с одной парой `demo/demo` — левая панель требует
`requireLogin`.

**Фейковые данные (`fake.py`).** `cards(query, page, seed)` → 20 карточек:

- заголовок по шаблону типа товара (словарь: телефон, чехол, зарядка, ночник, термокружка);
- цена ¥ из диапазона типа, MOQ, «фабрика/посредник», стаж;
- картинка — `/public/thumbs/{тип}-{n}.svg`, без сети. Во вкладке `SearchResults` можно и
  data-URI, в карточке — только URL.

Генератор детерминирован по `(query, page)`, поэтому вкладку можно заново собрать после
закрытия или холодного резюме без хранения. В `user_session` кладём только запросы, фильтры и
номер страницы, а не карточки: `user_session` уходит в metadata треда, а metadata целиком — в
список истории (§2).

**Сценарий (`main.py`).** «Агент» — набор правил, никакого LLM.

| Ввод                                                                                                   | Действие демо                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Что проверяет форк                                       |
| ------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------- |
| `on_chat_start`                                                                                        | `set_limits(topics=3, searches=6, artifacts=20)`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | счётчики                                                 |
| `/limits 3 2 20` (команда демо)                                                                        | `set_limits` с новыми числами. Через env нельзя: харнесс Cypress передаёт приложению свой `process.env` целиком, без настроек на спеку (`cypress/support/run.ts:86-88`)                                                                                                                                                                                                                                                                                                                                                                                                                               | лимит в e2e за два поиска                                |
| Фото (элемент в сообщении)                                                                             | `can_add(root, new_topic)` → новая тема `T{n}` («Товар по фото N» или текст сообщения) → `upsert(A{n}, kind="search_photo", status="running", select=True, card=ArtifactCard(progress=0.1, progress_text="Ищу в каталоге 1688 · 5 кредитов"))` → движок кладёт карточку в ленту → три шага `asyncio.sleep(0.4)` с `progress` 0.4/0.7/1.0 → 20 карточек → `set_slot("art-A{n}")` → `upsert(status="ready", summary=…, badge="20", card=ArtifactCard(facts=…, thumbs=4, more=16, actions=[«Давай я разберу выдачу», «Собрать шорт-лист», «Проверить продавца»]))` → та же карточка обновляется на месте | новая тема, чип мигает, вкладка, узел дерева «ищу… → 20» |
| Текст с новым товаром (тип не совпал ни с одной темой)                                                 | Вопрос с двумя действиями (M6/W4): «Новый поиск: чехлы · 5 кредитов» / «Уточнить A2 · бесплатно». Первое запускает поиск по описанию в новой теме со связью `related=[активная]`                                                                                                                                                                                                                                                                                                                                                                                                                      | связь тем, кнопки с ценой                                |
| «ещё 20»                                                                                               | Тот же артефакт: страница +1, вкладка и карточка обновляются (`badge="40"`, факт «40 карточек», `more=36`). Новый артефакт и новая карточка не создаются                                                                                                                                                                                                                                                                                                                                                                                                                                              | обновление на месте, лимит поисков не тронут             |
| «дешевле N»                                                                                            | Фильтр того же артефакта: чипы фильтра над карточками во вкладке, «×» снимает фильтр через `callAction("refine_clear")`                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | бесплатное уточнение                                     |
| «шорт-лист» / кнопка «Собрать шорт-лист»                                                               | Дочерний `A{n}.1`, `kind="shortlist"`, 7 «лучших» из родителя, своя вкладка                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | дочерний узел, лимит поисков не тронут                   |
| «проверь продавца» / кнопка                                                                            | Дочерний `A{n}.k`, `kind="supplier_check"`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | второй дочерний                                          |
| Вопрос про другую тему без глагола действия («а у телефонов какой MOQ?»)                               | Ответ по данным T1, чип не меняется; запоминаем `last_topic_mention`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | правило «справка без переключения»                       |
| Второе сообщение подряд про ту же неактивную тему, или глагол «вернёмся / собери / проверь» + её слово | `cl.Artifacts.select(T1, A1)` → чип мигает, вкладка переключается, в ленте сообщений нет                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | переключение агентом                                     |
| Сообщение с `address = None` (крестик)                                                                 | Ответ «ни к чему»: «Не понял, к какой теме — выберите в чипе или напишите товар»                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | пустой адрес                                             |
| Поиск сверх лимита                                                                                     | `can_add` вернул `False` → сообщение «В этом чате больше не ищем. Поисков 6 из 6. Деньги не списаны» с действием «Продолжить с тем, что нашли»; «Новый чат» — `LimitBar` форка                                                                                                                                                                                                                                                                                                                                                                                                                        | блокировка                                               |
| `@cl.on_artifact_select(address, op)` (зовётся, только если слота нет)                                 | Собрать вкладку заново генератором и `set_slot(activate="force" if op == "open" else False)`; держать открытыми активный и два последних (`close_slot` остальных)                                                                                                                                                                                                                                                                                                                                                                                                                                     | хук, политика вкладок                                    |

**Карточки в ленте** — движковые (§1.6). Демо задаёт только содержимое через
`upsert(card=…)`, а действия ловит `@cl.action_callback("analyze" | "shortlist" |
"supplier_check")` с `aid` в `payload`. У каждого вида артефакта свой набор: у поиска — три
кнопки выше, у шорт-листа — «Проверить продавца лучшего», у проверки — «Написать продавцу»
(заглушка-ответ).

**Custom element демо** — только `SearchResults.jsx`: сетка карточек, чипы фильтра, «Ещё 20».

Классы — только из safelist хоста; недостающие добавляем в safelist (§4).

---

## 6. Тесты

Каждый новый тест — с мутационной проверкой (AGENTS п. 3): ломаем охраняемое поведение,
видим красный, возвращаем.

**Бэкенд, без сервисов:**

| Файл                                                                            | Что закрепляет                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Мутация                                                                                                        |
| ------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------- |
| `backend/tests/ws/test_artifacts_model.py`                                      | инварианты: тема существует; родитель существует и в той же теме; `remove` с детьми — `ValueError`; `select` неизвестного → `False`; счёт `used` (корни = поиски); `can_add` и `ArtifactLimitError` на добавление; `used > max` после снижения лимита — восстановление, `replace` и обновление существующего узла проходят; `rev` растёт на каждой мутации; `artifacts_meta` ↔ `artifacts_from_meta` round-trip без `rev`; битая запись → пустое состояние и warning; саммари обрезается до 200 | считать поисками все узлы, а не корни; не бросать сверх лимита; бросать и на обновлении; оставить `rev` в meta |
| `backend/tests/ws/test_artifacts_user_op.py`                                    | правило ответа: `select`/`open`/`clear` при совпавшем `rev` — молчание; устаревший `rev` — полный кадр; неизвестный `aid` — полный кадр; `sidebar.state` не шлётся никогда; хук зовётся только при отсутствующем слоте и получает `op`                                                                                                                                                                                                                                                          | убрать сверку `rev`; звать хук всегда                                                                          |
| `backend/tests/test_artifacts.py`                                               | `cl.Artifacts` поверх мок-сессии (как `test_composer.py`): один кадр на вызов, патч metadata отправлен, `select` из приложения хук не зовёт                                                                                                                                                                                                                                                                                                                                                     | убрать `patch_artifacts`                                                                                       |
| `backend/tests/ws/test_message_address.py` (рядом с `test_message_metadata.py`) | `address` из `message.send` доходит до `cl.Message.address`; неизвестный `aid` → `None` + warning; `metadata` при этом нетронута; ответ на ask адрес игнорирует                                                                                                                                                                                                                                                                                                                                 | не сверять с моделью                                                                                           |
| `backend/tests/test_artifact_card.py`                                           | первый `upsert(card=…)` создаёт ровно один шаг с `artifact=aid` и `output`-заглушкой; повторные шлют только `artifacts.state` и шага не создают; `card=None` карточку сохраняет; лимиты 4/4/3, `progress` вне [0, 1] и `data:`-URL → `ValueError`; `remove` удаляет шаг; шаг карточки не попадает в `chat_context`                                                                                                                                                                              | создавать шаг на каждый `upsert`; пропустить проверку `data:`                                                  |
| `backend/tests/socketspec/cases/artifacts.py`                                   | переподключение: `artifacts.state` после `composer.state` и до `task.indicator`; пустое состояние тоже отправляется; `artifacts.user` с устаревшим `rev` → кадр                                                                                                                                                                                                                                                                                                                                 | переставить порядок в `restore`                                                                                |
| `backend/tests/test_callbacks.py` (дополнить)                                   | `@cl.on_artifact_select` регистрируется; запуск через `launch_background` не запирает композер (`accepting=True`)                                                                                                                                                                                                                                                                                                                                                                               | запустить через `_launch`                                                                                      |
| `backend/tests/protocol/*`                                                      | образцы, round-trip, coverage                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | —                                                                                                              |
| `backend/tests/test_public_api.py:65-76`                                        | `Artifacts`, `ArtifactAddress` в `__all__`                                                                                                                                                                                                                                                                                                                                                                                                                                                      | —                                                                                                              |

**Бэкенд, PostgreSQL** (`tests/persistence` и `test_runner_persistence.py`; только `chainlit_pytest`):

- холодное резюме восстанавливает `__artifacts` **до** `on_chat_resume`, а `user_session` и
  dict хука ключа не видят (мутация: убрать ключ из `ENGINE_METADATA_KEYS`);
- шаг карточки после резюме приходит с `artifact`, `__artifact` из его `metadata` вынут (хуки и
  общий тред его не видят); `upsert` после резюме второй карточки не создаёт (мутация: не
  персистить `card_step`);
- `tests/controllers/test_project.py`: `POST /project/threads` отдаёт
  `metadata.__artifacts` без `card` (дерево есть, карточек нет); общий тред — без ключа совсем
  (мутации: забыть ключ в `PRIVATE_METADATA_KEYS`; не проецировать список).

**Live-server** (транспорт тронут: новая ветка `_dispatch` и поле `message.send`; AGENTS п. 4),
в `backend/tests/ws/test_connection.py`:

- `test_live_artifacts_select_then_send[websockets|websockets-sansio]`: на настоящем сокете
  подряд `artifacts.user select T1` и `message.send` с `address=T1`. Проверяем: `on_message`
  видит `T1`, ответа на `select` нет; затем reload (новый сокет) — `restored: true`, в повторе
  `artifacts.state` с `active=T1`.
- Мутация: не передавать `address` в `runner.on_message`.

**Фронтенд, vitest:**

- `libs/react-client/tests/artifactsReducer.spec.ts` — `applyArtifactsOp`, `tree`;
- `libs/react-client/tests/artifactsPulse.spec.ts` — первый кадр сессии без пульса; смена
  `active` → +1; тот же `active` → без изменений; новая сессия сбрасывает (мутация: убрать
  базовую линию);
- `frontend/tests/addressChip.spec.tsx` — текст «→ T2 · Чехлы · A2»; крестик шлёт
  `artifacts.user clear`; слой мигания меняет узел при смене `pulse` (как
  `sidebarHandle.spec.tsx:83-101`); `motion-reduce:animate-none`;
- `frontend/tests/registrySheet.spec.tsx` — счётчики и красный при лимите; тап по строке →
  `select` + `sidebar.user activate`, шторка закрыта; «→» → `open` + `activate` + `show` (на
  телефонном вьюпорте панель поднимается);
- `frontend/tests/threadArtifactTree.spec.tsx` — текущий тред из атома, чужие из `metadata`;
  на телефоне глубина до тем;
- `frontend/tests/sendAddress.spec.tsx` — `sendMessage` несёт `address` из атома; после
  `clear` адреса нет; явный `address` из элемента важнее чипа;
- `frontend/tests/limitBar.spec.tsx` — при `used >= max` полоса есть, кнопка зовёт `clear()`;
- `frontend/tests/artifactCard.spec.tsx`:
  - шаг с `artifact` рисует карточку из атома;
  - новый кадр с тем же `aid` обновляет тот же DOM-узел (без перемонтирования — проверка через
    ref);
  - `running` — полоса прогресса; миниатюры и «+N» только на мобильном вьюпорте;
  - кнопки на мобильном столбиком, клик → `callAction` с `payload.aid`; тап по миниатюре →
    `artifacts.user open`;
  - без узла в атоме — текст `output`.

  Мутация: рисовать `MessageContent` для шагов с `artifact`.

**Cypress (один сценарий)** — `cypress/e2e/thread_artifacts/spec.cy.ts`:

1. вход `demo/demo`, команда `/limits 3 2 20`;
2. фото → движковая карточка A1 с прогрессом, затем «готово · 20» — **одна** карточка в ленте
   (`cy.get('[data-artifact-card="A1"]').should('have.length', 1)`), вкладка «T1 · A1 …», чип
   «→ T1 · … · A1»;
3. «чехлы к нему» → кнопка «Новый поиск» → A2 в T2, чип мигнул (проверяем `data-chip-flash` с
   новым `key`) и показывает «→ T2 · Чехлы · A2»;
4. тап по чипу → реестр с двумя темами, «Поисков 2 из 2» красным;
5. выбор T1 → чип «→ T1»;
6. третий поиск → сообщение лимита и `LimitBar` с «Новый чат».

Дерево в истории в Cypress не проверяем: без БД панели нет (§2). Его закрывает vitest плюс
ручная приёмка в демо с `DATABASE_URL`. На ru-RU машине три спеки красные всегда
(AGENTS §5) — этот сценарий в их число не входит.

---

## 7. Задачи для параллельных агентов

У каждого агента — свой набор файлов. Общих гейтов агенты не запускают (AGENTS п. 10):
только `pytest <свои файлы>`, `lint.py <свои пути>`, `pnpm --filter … test <свой spec>`.
Интеграцию, полные гейты и коммиты делает родитель.

### Волна 0 — последовательно, один агент «protocol» (≈ 0,5 дня)

Владеет: `backend/chainlit/protocol/{payloads,server,client}.py`, `protocol/README.md`,
`libs/react-client/src/protocol/messages.ts` (только генератором), `backend/tests/protocol/samples.py`,
`backend/tests/protocol/test_coverage.py`, поле `Step.artifact` и структуры карточки
(`ArtifactCard`, `ArtifactFact`, `ArtifactThumb`), заглушка `'artifacts.state'` в
`libs/react-client/src/useChatSession.ts`, счётчики тегов в `docs/architecture/backend.md` §4,
`client.md` §4 и докстринге `connection.py:483`.

Готово, когда: `gen_protocol_types.py --check` зелёный, `pytest backend/tests/protocol
backend/tests/socketspec` зелёный, `pnpm type-check` зелёный.

### Волна 1 — параллельно, после волны 0

**B — бэкенд-движок (≈ 3 дня: +0,5 на карточку — шаг, `__artifact` в `steps.metadata`,
проекция списка).** Владеет:

- `backend/chainlit/ws/artifacts.py` (новый), `backend/chainlit/artifacts.py` (новый);
- `backend/chainlit/ws/session.py`, `ws/connection.py`, `ws/handshake.py`;
- `backend/chainlit/persist.py`, `runner.py`, `message.py`, `callbacks.py`, `config.py`
  (`CodeSettings`), `controllers/project.py` (`PRIVATE_METADATA_KEYS`), `emitter.py`
  (`artifacts_state()` рядом с `:465`), `persistence/records.py` (ключ `ARTIFACT_STEP_KEY`
  рядом с `STEP_ACTIONS_KEY`, `:31`);
- `backend/chainlit/__init__.py`;
- все бэкенд-тесты из §6, кроме протокольных, включая `tests/ws/test_connection.py` (live),
  `tests/test_public_api.py`, `tests/socketspec/spec.py` (`Given.artifacts`),
  `tests/socketspec/native.py` (посев) и `tests/socketspec/cases/{__init__,artifacts}.py`.

**C — react-client (≈ 1 день).** Владеет: `libs/react-client/src/{artifactsState,useArtifacts}.ts`
(новые), `useChatSession.ts` (заменяет заглушку), `useChatInteract.ts`, `index.ts`,
`types/step.ts` (`artifact`), тесты
`libs/react-client/tests/artifacts*.spec.ts`.

Контракт для D (фиксируется в начале волны, чтобы D не ждал):

- `useArtifacts(): {state, address, tree, select, clear, open}`;
- `useArtifactsPulse(): {pulse}`;
- `useArtifactNode(aid): IArtifactNode | undefined` (для карточки);
- `parseArtifactsMeta(meta) → IArtifactsState`.

**D — компоненты (≈ 3 дня: +1 на карточку, включая мобильный вид). Первые часы — на моках
хука C.** Можно разделить на D1 (чип, реестр, `LimitBar`, дерево) и D2 (`ArtifactCard.tsx` +
ветка в `Message/index.tsx`) — тогда по календарю ≈ 2 дня. Владеет:

- `frontend/src/components/artifacts/*` (новые; при разделении `ArtifactCard.tsx` у D2);
- `frontend/src/components/chat/Messages/Message/index.tsx` (D2);
- `frontend/src/components/chat/index.tsx`;
- `frontend/src/components/LeftSidebar/ThreadList.tsx`;
- `frontend/src/components/header/NewChat.tsx` (вынос `useStartNewChat`) и
  `frontend/src/hooks/useStartNewChat.ts`;
- `frontend/tailwind.config.js`;
- `backend/chainlit/translations/{en-US,ru}.json` (или весь каталог, см. §4);
- фронтенд-тесты из §6.

**E — демо и Cypress (≈ 1,5 дня; JSX карточки не пишет).** Владеет `cypress/e2e/thread_artifacts/**`. Пишет по API из
§1.2. До слияния B — против ветки B в своём worktree; `spec.cy.ts` запускает родитель после
интеграции.

### Волна 2 — родитель плюс один агент (≈ 1–1,5 дня)

1. Интеграция, полные гейты: `pytest`, `type_check.py`, `lint.py`, `pnpm test`, `pnpm
type-check`, `gen_protocol_types --check`, Cypress-спека. Документация:
   `docs/architecture/backend.md` (новый раздел «Artifacts» рядом с панелью и композером),
   `client.md` §4.
2. **Закреплённая вкладка реестра в панели** (W2/W5) — первым кандидатом на отсрочку. Слот
   держит только элементы, а реестр — компонент форка. Предложение: зарезервированный слот
   `REGISTRY_SLOT = "__artifacts"` в `ws/sidebar.py` по образцу `PREVIEW_SLOT` (`:55`), которому
   разрешено быть пустым и незакрываемым. Нужны исключения в трёх местах:
   - `set_slot` с пустым списком закрывает слот (`ws/sidebar.py:199-200`);
   - `state_from_meta` выкидывает пустой слот (`:407-408`);
   - `orphaned`/`release` его не касаются.

   `ElementSideView` рисует для него `ArtifactRegistry`. Включает приложение:
   `cl.Artifacts.pin_registry_tab()`. Это правка хорошо оттестированной модели панели, поэтому
   отдельный тест на каждый тронутый инвариант. Отличается от остальной работы тем, что тянет
   правку модели, а не нового модуля.

3. Клик по узлу **неактивного** треда → открыть тред на этом артефакте
   (`artifactFocusRequestState`, §2). Тоже можно отложить: без этого клик просто открывает тред.

**Итого:** ≈ 8–9 агенто-дней (было 6–7; +2 на движковую карточку). По календарю ≈ 3,5–4 дня:
волна 0 — 0,5 дня (дольше прежнего на структуры карточки), волна 1 — ≈ 2,5–3 дня параллельно (её
длину задаёт B), волна 2 — ≈ 1 день.

**Что откладываем из прототипа целиком:**

- M3 (полноэкранный артефакт с чипами темы);
- «назад» на Android;
- M8 (строка фонового прогона);
- адрес на шаге пользователя после reload;
- заметки тем — это данные агента, им в движке не место;
- REST-проекция дерева вместо полной `metadata` в списке;
- «Работать с T1» под ответом про другую тему — делается действием приложения без форка.

---

## 8. Риски и вопросы владельцу

**Вопросы владельцу** закрыты решениями 20.12 (начало документа). Новые:

- **Набор действий на карточке у каждого вида артефакта.** Движок разрешает до трёх; какие
  именно — формулировки приложения (память «UI-копирайт: ценность нажатия»). Для прототипа
  тексты демо из §5.
- **Миниатюры на компьютере.** По постановке (W2) карточка на компьютере компактная, без
  миниатюр. Если владелец захочет их и там — это один класс, а не переделка.

**Риски:**

- **Две записи дерева: `index.json` приложения и `__artifacts` движка.** Правило: движок —
  проекция для экрана и истина только для активного адреса; приложение сверяет и при
  расхождении делает `replace`. Если panda забудет `replace` после падения между записью в S3 и
  вызовом `cl.Artifacts`, дерево отстанет до следующего `upsert`.
- **Размер metadata в списке истории.** `list_threads` отдаёт `metadata` целиком, вместе с
  `user_session` приложения. В демо это под контролем. У panda перед выкатом снять размеры
  `threads.metadata` на проде через MCP; если они велики — проекция в
  `statements.thread_page_query`.
- **Хук `on_artifact_select` идёт параллельно с `on_message`.** Это тот же контракт, что у
  `run_in_background` («не предполагай, что ты один», `background.py:24-27`). Демо это
  выдерживает; panda должна учесть это в шлюзах оплаты.
- **Хук через `launch_background` зажигает спиннер и «Стоп»** (`background.py`: «shown as
  running»). Поэтому хук зовётся только при отсутствующем слоте (§1.2): обычный тап по чипу
  индикатор не трогает. Мигнёт он лишь при пересборке закрытой вкладки, где идёт настоящая
  работа.
- **Счёт «поиск = корневой артефакт» живёт в движке.** Если panda захочет корень, который не
  поиск (например, «товар по ссылке»), лимит его посчитает. Постановка так и определяет
  («корневых артефактов»), но это стоит проговорить.
- **Карточка зависит от атома.** Шаг карточки приходит в `thread.resume` раньше
  `artifacts.state` (порядок `restore`, §1.5), поэтому на долю кадра видна текстовая заглушка
  `output`. Если мигание заметно — скелетон вместо текста при живой сессии.
- **Карточки в общем треде** — только текст `output`: `__artifacts` приватен (§1.5, п. 5). Это
  сознательно; если нужна полноценная карточка по ссылке, открывать `__artifacts` в
  `public_metadata` придётся отдельным решением.
- **Транспорт.** Добавляется одна новая ветка `_dispatch` и одно поле в `message.send`. Риск
  низкий, закрыт live-тестом. Литстар-примитивов в `chainlit/ws` не добавляем (AGENTS п. 8):
  `ws/artifacts.py` — чистая модель.
- **Переводы panda.** Новые ключи нужно слить в `src/.chainlit/translations/` при бампе колеса,
  иначе чип покажет ключи вместо текста.
