# HTTP-контракт канала iOS

Источник: `PRODUCT_IOS.md`, lock rallyiOS 18–35. IAP/проверка чеков **не входят**.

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

## Экспериментальный контур ServeLab Auto (Debug-only, lock #232)

Изолированные эндпоинты в `servelab_api.py` + `data/servelab.db`. Не монтируются без `SERVELAB_ENABLED=1`. Не затрагивают `review_jobs`, `billing.py`, квоты, Forum и `/v1/*`.
Авторизация: если в `.env` задан `SERVELAB_TOKEN`, требуется заголовок `X-ServeLab-Token`; иначе принимается обычный `Authorization: Bearer <token>` (ошибка 401 в Lab не должна разлогинивать боевой аккаунт).

| Метод | Путь | Назначение |
|-------|------|------------|
| GET | `/lab/v1/config` | Конфиг, модель, `maxFrames`, лимиты `$0.50/run`, `$3.00/day`, остаток бюджета, `tariffDate`, `authMode`. |
| POST | `/lab/v1/runs` | multipart `manifest` + `frame_<id>` JPEG, обязательный `Idempotency-Key`. Возвращает `202` (`200` при повторе ключа, `409` при конфликте тела, `402` при превышении бюджета, `413` >20 МБ). |
| GET | `/lab/v1/runs/{run_id}` | Статус, прогресс, `usage`, `costUSD`, `priceStatus`, `result`, `warnings`, `billingMayStillApply`. |
| POST | `/lab/v1/runs/{run_id}/cancel` | Отмена задачи (честно выставляет `billingMayStillApply=true`, если запрос к провайдеру уже стартовал). |
