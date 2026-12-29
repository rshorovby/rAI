# HTTP-контракт канала iOS

Источник: `PRODUCT_IOS.md`, lock rallyiOS 18–35. Проверка покупок Apple описана в разделе Premium iOS.

База: `/v1`. Авторизация: `Authorization: Bearer <opaque token>` (кроме `POST /v1/auth/apple`).  
Процесс: тот же, что бот. Снаружи: nginx + TLS на том же Droplet.

Публичный хост (пока нет своего домена): `https://rallymind.64.227.74.21.sslip.io`  
Включить на VPS: `sudo bash /home/rallyai/rAI/deploy/enable_http.sh`  
`APPLE_BUNDLE_ID` должен совпадать с bundle приложения (`com.rakets.rallymind`).

## Эндпоинты

| Метод | Путь | Назначение |
|-------|------|------------|
| POST | `/v1/auth/apple` | Sign in with Apple. Тело: `identity_token`, опционально `language_code`, `given_name`, `family_name`. Имя сидится только если `display_name` ещё не задан. Ответ: `token`, `player_id`, `telegram_linked`, `display_name`, `profile`. |
| GET | `/v1/me` | Канал: `player_id`, `telegram_linked`, `language_code`, `display_name` (`null` → клиент «Игрок»), `ntrp` (`null` до сида квиза). Анкета: `profile` = `null` (нет строки → квиз) или `{level,hand,frequency,experience,coaching,focus,injuries,skipped}`. |
| PUT | `/v1/me/profile` | Записать анкету. Тело: те же 7 полей, ключи как бот. `skipped` сбрасывается. `injuries` пустая = нет травм (не `"none"`). Сид `ntrp` с `level`: beginner 2.0 / recreational 3.0 / advanced 4.0 / competitive 5.0. |
| POST | `/v1/me/profile/skip` | Строка `skipped: true`, поля пустые. |
| PATCH | `/v1/me/display-name` | Тело: `display_name` (строка, ≤80). Пустая — стереть (клиент плейсхолдер). Не затирает 7 полей квиза. |
| POST | `/v1/me/logout` | Удалить текущий токен. |
| DELETE | `/v1/me` | Удалить аккаунт (`player_id` и привязки). |
| POST | `/v1/link/telegram` | Код из бота (`/link`) → привязка к пустому iOS. Тело: `code`. |
| POST | `/v1/link/app-code` | Код из приложения для пустого Telegram. Ответ: `code`, `expires_in`. |
| POST | `/v1/jobs` | multipart: `video` + `stroke` + опционально `strokes` (JSON-массив сегментов) + `look` + `comment` + `language_code`. `stroke` = единственный выбранный, иначе `general`. iOS не шлёт `look`. `source_channel=ios`. Не cancel других iOS-заявок. После анализа — тот же пост в Forum, что у бота (тема `player_id`, видео, черновик, кнопки). Ответ — `ai_sent`. JSON разбора: `primary_segment` + `detected_segments`. |
| GET | `/v1/jobs` | `?open=1` — `queued` / `in_review` / `ai_sent`. Иначе `ai_sent` / `sent_coach` / `sent_fallback`. |
| GET | `/v1/jobs/{id}` | Заявка + `markdown` / `scores` / `focus` / `drills` / `stroke` / `summary` / `next_video` / `findings` (≤3: `problem`, `recommendation`, `detail`, `practice`, `drill_ids`, `drills`) / `elaborations` (`lane`, `key`, `text`) / `coach_messages_count` / `last_coach_message_id` / `phase_breakdown` (`null` или `{overall_score, level_label, fix_first, phases[6]}`). Ключи фаз: форхенд/бэкхенд `ready, unit_turn, backswing, forward_swing, contact, follow_through`; подача `ready, toss, trophy, racket_drop, contact, follow_through`. Нет блока у старых заявок и у slice/volley/footwork/rally. |
| POST | `/v1/jobs/{id}/elaborations` | Углубление пункта. Тело: `lane` (`observation` / `priority`), `key` (текст карточки, подстрока markdown этой заявки). `text` — JSON `why`, `ideal`, `steps[{title,detail}]`. Уже валидный JSON отдаётся без модели. Сплошной старый текст заменяется новым ответом. |
| GET | `/v1/jobs/{id}/messages` | Лента чата по заявке: последние 10 пар ИИ + все сообщения живого тренера и игрока тренеру (`{id, role, target, kind, text, created_at, audio?}`). `role`: `user` / `assistant` / `coach`. `kind`: `text` / `voice`. Для `voice` есть `audio: {duration_sec, waveform}`. Нет отчёта или чужая заявка — `404`. |
| POST | `/v1/jobs/{id}/messages` | Новый вопрос. Тело: `text` (1…2000 после trim), `language_code` (`ru` / `en`), опционально `target` (`ai` по умолчанию или `coach`). При `ai` — ответ Gemini; при `coach` — пересылка текста в тему игрока в Forum. Ответ — вся лента. `400` пустой/длинный текст, плохой язык или `target`. `409`, если ИИ-ход уже считается. `502` — сбой модели или доставки в Forum, в ленту ничего не пишется. |
| GET | `/v1/jobs/{id}/media/{message_id}` | Аудиофайл голосового сообщения тренера (`audio/mp4`, `.m4a`, поддержка `Range`). Только владелец заявки, иначе `404`. |
| GET | `/v1/dossier` | Прогресс и изученность игрока и 6 сегментов: pending / committed (`progress_*`, `familiarity_*`, `coverage_*` = алиас изученности), `ntrp`, `job_count_*`, `progress_mean_*`, `focus`, `focus_status` (`supervision` / `agreed`), слоты (внутренние), `next_to_film`, `goals_unlocked`. Канон формул на сервере. |
| GET | `/v1/progress` | Ряды scores, как `/progress`. |
| POST | `/v1/device-tokens` | Тело: `token`. APNs. |

## Правила

- Пустой iOS = нет `review_jobs` и нет `player_sessions`. Иначе Telegram→iOS — 409.
- `/link/telegram`: заполненный iOS-профиль копируется на surviving `player_id` и побеждает Telegram. Анкета Telegram подставляется, только если iOS `skipped` или строки нет. Непустое iOS `display_name` копируется на surviving; иначе имя — из Telegram `users`.
- Cancel открытых заявок при новом видео из бота — только `source_channel=telegram`.
- Отчёт в JSON: markdown + разобранные поля, не HTML. `markdown` = `final_text` или `draft_text` (AI игроку сразу, lock rallyiOS #40/#53). `findings` — массив ≤3 (`problem`, `recommendation`, `detail`, `practice`, `drill_ids`). `detail` / `practice` пустые у старых разборов. `findings[].drills` — до 3 карточек каталога `{id, title, description, url}`, собранных при отдаче по `drill_ids` и `language_code` заявки; неизвестный id пропускается; `url` только https, иначе пустая строка. Пустой `findings`, если модели нет или заявка старая. `summary` / `next_video` — секции отчёта, не простыня категорий.
- `ai_sent` — разбор уже у игрока, супервизия в Forum ещё не канон. В обоих списках, пока нет `sent_coach` / `sent_fallback`. На клиенте «На супервизии».
- `sent_coach` — тренер нажал «✅ ОК» в Forum. Игроку повторно не шлём. На клиенте «Согласован». История да, `?open=1` — нет.
- Заявка содержит `coverage.contributions` (слоты этого job), `accent_mismatch`, `detected_segments`. Покрытие пишется в `enqueue_review`. iOS: 0 выбранных → полный write в `primary_segment`, остальные detected ≤1 слота; 1 выбранный → как акцент, при расхождении с ИИ писать в primary (#51); 2+ → полный write в первый выбранный, если primary в выборе, иначе в ИИ. Telegram intake без `strokes` — по-прежнему только акцент.
- iOS-заявка после анализа постится в Forum тем же `_post_review_job_to_forum`, что Telegram. В шапке «Канал: iOS». Temp-файл удаляется после отправки. Сбой Forum не откатывает `ai_sent` игроку. Сообщения тренера в теме Forum (текст и голосовые/аудио) сохраняются в ленту разбора и доступны в iOS-чате даже без Telegram у игрока.

## Экспериментальный контур ServeLab Auto & Review (Debug-only, lock #232–#234)

Изолированные эндпоинты в `servelab_api.py` + `data/servelab.db`. Не монтируются без `SERVELAB_ENABLED=1`. Не затрагивают `review_jobs`, `billing.py`, квоты, Forum и `/v1/*`.
Авторизация: если в `.env` задан `SERVELAB_TOKEN`, требуется заголовок `X-ServeLab-Token`; иначе принимается `Authorization: Bearer <token>` (только на штатном origin клиента; ошибка 401 в Lab не должна разлогинивать боевой аккаунт). Произвольный URL в Debug-клиенте требует привязанный к origin `X-ServeLab-Token`; междоменные HTTP-редиректы блокируются.

| Метод | Путь | Назначение |
|-------|------|------------|
| GET | `/lab/v1/config` | Конфиг, модель, `maxFrames`, лимиты `maxRunUSD` (`$0.50`), `dailyBudgetUSD` (`$3.00`), остаток бюджета, `maxOutputTokens`, `reviewMaxFrames` (`12`), `reviewMaxRunUSD` (`$0.30`), `reviewMaxOutputTokens`, `minAutoOutputTokens`, `minReviewOutputTokens`, `maxImageSidePx` (`1024`), `tariffDate`, `authMode`. |
| POST | `/lab/v1/runs` | multipart `manifest` (≤128 КБ, строгая схема `mpSubset`/`flags`) + `frame_<id>` JPEG (проверка SOF-размеров ≤1024 px и площади ≤1024²), обязательный `Idempotency-Key`. Бюджет считается до отправки по размерам изображений + тексту + схеме; `max_output_tokens` провайдера жёстко ограничен в пределах `maxRunUSD` и атомарно резервируется (`BEGIN IMMEDIATE`). Ответ: `202` (`200` при повторе ключа, `409` при конфликте тела, `402` при превышении бюджета, `413` >20 МБ или oversize manifest, `400 invalid_frame_dimensions`). |
| GET | `/lab/v1/runs/by-key/{idempotency_key}` | Восстановление запуска (Auto или Review) по `Idempotency-Key` внутри `owner_scope` (на случай потери ответа POST). Возвращает `200` snapshot или `404 not_found`. |
| GET | `/lab/v1/runs/{run_id}` | Статус, `mode` (`auto` / `auto_review`), `parentRunID`, `reservedUSD`, `resultSHA256`, `usage`, `costUSD`, `priceStatus` (`estimated_from_usage` / `unknown_tariff` / `unknown_usage`), `result`, `warnings`, `billingMayStillApply`. |
| POST | `/lab/v1/runs/{run_id}/cancel` | Отмена задачи (выставляет `billingMayStillApply=true`, если запрос к провайдеру уже стартовал). |
| POST | `/lab/v1/runs/{parent_run_id}/review` | Адресная перепроверка S4 поверх завершённого серверного `auto`-запуска. multipart `manifest` (≤64 КБ: `parentRunID`, `parentResultSHA256` 64-hex, `parentMotionSHA256` 64-hex, `coordinates`, `side`, `locale`, `frames`) + пары `raw_<id>` и `overlay_<id>` JPEG (SOF ≤1024 px, до `reviewMaxFrames`), обязательный `Idempotency-Key`. |

### Подсказки Auto s3.1 (#239–240)

В том же ответе v1 поле `assessment.phaseCues` сохраняет `kind, frameID, text`. Дополнительно каждая карточка содержит `status` (keep / improve / unavailable), `observation`, `target` для графики, `evidence` (индексы отправленных кадров) и опциональное `landing` (foot, depth, balance, soleXY, baselineXY). Последнее поле задаёт два конца отрезка задней линии в пикселях [x1,y1,x2,y2]. Глубина качественная. Баланс требует видимого восстановления. При неподтверждённой глубине или заявленном балансе без кадра восстановления сервер может добавить `unverifiedAdvice: true`. Клиент скрывает оценку и текст такой карточки, сохраняя проверяемые признаки. Без подтверждения выводится unknown. Оценка техники не зависит от confidence. Восемь карточек включают leg_load отдельно от событий движения и различают follow_through и landing. Флаг `hoop_visible` разрешает проверку центра обода в 2D только на этом кадре. Старые ответы без этих данных читаются без миграции.

### Диагностика Auto в Debug (#241)

При новом POST с произвольным клиентским UUID в `X-ServeLab-Trace` ответ 202 дополнительно содержит `traceRequest` с текстом промпта, метками кадров, схемой и параметрами без изображений. Первый авторизованный GET результата по ID или ключу с тем же UUID получает `traceOutput` (только текст ответа модели до валидации). Срок в оперативной памяти до 120 с после генерации, максимум 16 записей. Заголовок не заменяет штатную авторизацию. В БД, хеш результата и журналы сервера эти поля не попадают. Без заголовка контракт прежний.

### Правила бюджета, `unknown_usage` и валидации родителя Review

- **Бюджет (R2)**. Новый клиент требует `budgetVersion >= 2` в config, показывает потолок Auto или Review и передаёт его в `manifest.maxChargeUSD`. Сервер берёт меньший из подтверждённого и серверного пределов. Для старого клиента без поля применяется серверный лимит. До генерации полный ввод с изображениями и схемой передаётся [счётчику токенов](https://developers.openai.com/api/reference/resources/responses/subresources/input_tokens/methods/count). При недоступности счётчика сервер возвращает `503 input_count_unavailable` без генерации. Для допустимого входа резервируется стоимость при максимальной ставке за вход и фактически разрешённом выходе. Auto и Review явно передают `service_tier=default`. Несогласованные доли кэша и reasoning переводят расход в `unknown_usage` с сохранением резерва. Дневной резерв проверяется внутри транзакции. При нехватке средств возвращается `402 budget_exceeded`. Смена формата после подсчёта запрещена. Точный предел зависит от совпадения счётчика и биллинга провайдера с действующим тарифом.
- **Совместимость**. Конфигурация содержит `reviewPromptVersion`. Если у старой строки в БД отсутствует хеш результата, сервер восстанавливает его из своего JSON при чтении по ID и ключу. Клиент использует это значение для Review.
- **Неизвестный usage (R2):** если провайдер не вернул `input_tokens`/`output_tokens` (или оба равны 0) для известной модели, сервер сохраняет `costUSD = null`, `priceStatus = "unknown_usage"`, `billingMayStillApply = true` и удерживает `reservedUSD` в `servelab_spend_ledger` (`status = 'unknown'`).
- **Версии и родитель Review (R7):** до чтения/резерва сервер проверяет, что родитель существует и принадлежит `owner_scope` (`404 parent_not_found`), не истёк (`410 parent_expired`), не является `auto_review` (`400 review_loop_forbidden`), имеет `mode == "auto"` (`400 invalid_parent_mode`), завершён со статусом `completed`/`partial` и непустым результатом (`409 parent_not_ready`). `parentResultSHA256` — канонический SHA-256 серверного результата Auto (проверяется константным сравнением, иначе `409 parent_version_mismatch`); `parentMotionSHA256` — SHA-256 локального `motion.json` Auto после fusion (формат 64-hex). Офлайн Replay B не имеет серверного `parentRunID` и не допускается на серверный Review.
- **Контракт ответа `result` для Review:** `{schemaVersion, parentRunID, noChangesNeeded, summary, patches[]}` (до 24 патчей в пределах whitelist `gripXY`, `elbowXYZ`, `hoopXY`, `hoopDeltaZ`, `twistDeg`, `ballXY`, `eventFrame` и переданных `frameID`).

## Premium iOS · #236–238

Отдельный IOS_PREMIUM_ENABLED=1, по умолчанию выключен. Глобальную монетизацию бота не включать. Все маршруты с Bearer кроме уведомлений Apple. В выключенном режиме GET возвращает только enabled=false, продаж и новых квот нет.

- `GET /v1/premium` при включённом Premium возвращает `enabled=true`, `accountToken` (UUID для StoreKit), `plan`, `expiresAt`, `resetsAt`, `videosLeft` и `questionsLeft`.
  - **Premium** на месяц или год, включая действующий пробный период, даёт безлимитные видеоразборы и ответы ИИ. При `plan="monthly"` или `"yearly"` поля `videosLeft`, `questionsLeft` и `resetsAt` равны JSON `null`. Прежний расход не ограничивает доступ. Клиент обновляет статус при наступлении `expiresAt` (секунды Unix, UTC). Старые клиенты, требующие числовой `videosLeft`, нужно обновить до включения продаж.
  - **Free** даёт один успешный видеоразбор и два ответа ИИ за всё время. `videosLeft` и `questionsLeft` содержат числовые остатки, `plan`, `expiresAt` и `resetsAt` равны `null`. После истечения или отзыва подписки возвращается прежний остаток Free. Разборы и ответы за время Premium его не расходуют.
- POST /v1/premium/transactions с JSON signedTransaction (JWS Apple) → тот же статус. Верификация подписи, приложения, окружения, продукта и владельца на сервере. 409 при конфликте игрока. Повтор безопасен.
- POST /v1/premium/notifications — Apple Server Notifications V2, JSON signedPayload. Подписанные обновления учитываются по времени подписи. Истечение проверяется и без уведомления.
- POST /v1/premium/events — JSON со строками name, source, plan. Ответ 204. Для пейвола с #248 добавляется variant. Значения a1 после анкеты, a2 при наличии разбора, standard для обычного экрана. Отдельно source принимает onboarding, report, video, chat или account. Один video может открыть a2 или standard. Для старых версий отсутствие variant допустимо. У onboarding_completed и report_viewed нет варианта.
- paywall_viewed фиксирует открытие без выбранного тарифа. paywall_ready содержит реальный начальный план, paywall_load_failed фиксирует отсутствие цен после повторной попытки. plan_selected, purchase_started/cancelled/pending/failed, paywall_closed и free_analysis_selected различают выбор, покупку, крестик и бесплатный путь A1. restored, restore_empty и restore_failed отделены от покупки. plan принимает monthly, yearly либо пустую строку. Необязательное trialOffered («yes» или «no») означает наличие бесплатной недели в показанном списке. Транзакции и фактическую пробу фиксирует только сервер.
- POST /v1/jobs и POST /v1/jobs/{id}/messages для target=ai при исчерпании соответствующего лимита Free дают 403 с error=quota. Авторизация остаётся действительной. 401 завершает сессию. Чат тренера и чтение отчётов без новых ограничений.

Обязательные настройки при включении: IOS_PRODUCT_MONTHLY, IOS_PRODUCT_YEARLY (разные ID из App Store Connect), APPLE_BUNDLE_ID, IOS_APP_APPLE_ID (число), IOS_STORE_ENVIRONMENT (Sandbox или Production), IOS_APPLE_ROOTS (пути к доверенным DER-корням Apple через двоеточие). Сервер проверяет подписи официальной библиотекой Apple с online checks. Разные окружения используют отдельные базы и URL уведомлений. Включение только после проверки конфигурации и совместимости клиентов. Покупки Xcode не отправлять в production. Нужен свежий accountToken из GET перед покупкой. Снятие автопродления сохраняет доступ до expiresAt. Учёт без Billing Grace Period. Приватный ключ для проверки входящих JWS не требуется.

Аналитика iOS: premium_metrics.sql выполняется на базе с включённым Premium. Первый запрос считает события и уникальных игроков за 30 дней UTC. Второй показывает конверсию за полные 14 дней. first и last — два представления одной когорты, суммировать их нельзя. last берёт последний показ перед началом доступа, у не купивших — перед концом окна. Старые показы без variant относятся к legacy. События клиента best effort. Пробу, оплату, продления и отзыв доступа клиент записывать не может. Из транзакций измеряется факт начала периода, финансовую выручку сверять с Apple. Не смешивать тестовую и боевую базу.

### Парный разбор одной подачи (Debug, #249–250)

Отдельный маршрут с обычной iOS Bearer-сессией. Доступ только при заданном
`SERVE_PAIR_PLAYER_ID`, совпадающем с серверным player_id, и настроенных
ключах Gemini и OpenAI. Токен ServeLab не даёт доступа. Без записи в jobs,
прогресс, квоты и Forum. На сервере используются `SERVELAB_MODEL` и
`SERVE_PAIR_GEMINI_MODEL` (по умолчанию GEMINI_MODEL_PRO или GEMINI_MODEL).
Отдельные лимиты оценочной стоимости в USD `SERVE_PAIR_MAX_USD` (1 за пару)
и `SERVE_PAIR_SERIES_USD` (5 за серию, идентификатор `SERVE_PAIR_SERIES`,
по умолчанию pilot-1). При смене серии сохраняется доступ к старым голосам.
До включения проверить тарифы в pricing.py и servelab_schema.py.

- GET /lab/v1/pairs/config → 200 `{"enabled":true}`. Без сессии 401, для другого аккаунта или при отключении 404.
- POST /lab/v1/pairs/{uuid} → 202. Multipart как Auto с manifest и frame_{id},
  до 46 JPEG, manifest.comment для комментария. UUID создаёт клиент на подтверждении.
  Повтор с тем же содержимым возвращает прежнее состояние, с другим 409. 429 при исчерпании бюджета.
- GET /lab/v1/pairs/{uuid} → 202 `{"state":"running"}` либо 200
  `{"state":"ready","variants":[{"status":"completed","result":{...},"nextVideo":"..."},{"status":"failed"}]}`.
  Порядок A,B случайный и фиксируется при запуске. result в формате ServeLab s3.2,
  включая assessment, восемь phaseCues и геометрию. partial допускает неполную геометрию.
- POST /lab/v1/pairs/{uuid}/vote с JSON `{"choice":"A","reason":"..."}`.
  Для полных пар choice равен A, B, tie или neither. При сбое доступен только incomplete.
  Повтор того же голоса допустим, смена запрещена (409). Ответ и последующие GET
  дополнительно содержат choice и metrics в порядке A,B с model, elapsedMs,
  usd (строка или null), сведениями о расходе и версии. Тело запроса, видео,
  контекст игрока и исходный ответ провайдера в базе не сохраняются.
  Валидированные ответы доступны в течение SERVELAB_RETENTION_HOURS,
  затем 410. В журнале остаются ключ дедупликации, результаты голосования и расходы.

Локальная сводка по серии на сервере доступна через
`.venv/bin/python serve_pairs.py`. Команда только читает БД и не вызывает модели.
По неоценённым парам показывает только количество. Для оценённых группирует
победы, сбои, частичные разборы, медиану, p95 и оценку цены по версии модели
и протокола. Время считается по валидным ответам. В расходы входят и
оплаченные сбои. Неизвестная стоимость делает итоговую цену недоступной.
Валидность здесь означает прохождение технических проверок. Качество советов
оценивается голосованием и ручной сверкой видео. Перед зачётной серией
задать новый идентификатор и лимит, достаточный для выбранного числа пар.
