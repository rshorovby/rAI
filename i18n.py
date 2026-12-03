"""Локализация UI и определение языка ответа модели."""

from typing import Any, Optional

LANG_KEY = "lang"
DEFAULT_LANG = "en"
UI_LANGS = ("ru", "en")

_LANGUAGE_NAMES = {
    "ru": "Russian",
    "en": "English",
    "uk": "Ukrainian",
    "de": "German",
    "fr": "French",
    "es": "Spanish",
    "it": "Italian",
    "pt": "Portuguese",
    "pl": "Polish",
    "tr": "Turkish",
    "zh": "Chinese",
    "ja": "Japanese",
    "ko": "Korean",
    "ar": "Arabic",
    "he": "Hebrew",
    "nl": "Dutch",
    "sv": "Swedish",
    "cs": "Czech",
    "ro": "Romanian",
    "hu": "Hungarian",
    "fi": "Finnish",
    "da": "Danish",
    "no": "Norwegian",
    "id": "Indonesian",
    "vi": "Vietnamese",
    "th": "Thai",
    "hi": "Hindi",
    "bn": "Bengali",
    "fa": "Persian",
    "el": "Greek",
    "bg": "Bulgarian",
    "sr": "Serbian",
    "hr": "Croatian",
    "sk": "Slovak",
    "sl": "Slovenian",
    "lt": "Lithuanian",
    "lv": "Latvian",
    "et": "Estonian",
    "ka": "Georgian",
    "az": "Azerbaijani",
    "kk": "Kazakh",
    "uz": "Uzbek",
}


def normalize_language_code(language_code: Optional[str]) -> str:
    if not language_code:
        return DEFAULT_LANG
    return language_code.lower().split("-")[0]


def resolve_ui_lang(language_code: Optional[str]) -> str:
    """Язык кнопок и системных сообщений бота (ru или en)."""
    if normalize_language_code(language_code) == "ru":
        return "ru"
    return DEFAULT_LANG


def bot_language(preferred: Optional[str]) -> str:
    """Язык бота: явный выбор ru/en, иначе русский — локаль Telegram не учитывается."""
    if preferred in UI_LANGS:
        return preferred
    return "ru"


def language_name_for_model(language_code: str) -> str:
    base = normalize_language_code(language_code)
    return _LANGUAGE_NAMES.get(
        base,
        f"the language with ISO 639-1 code '{base}'",
    )


def language_instruction(language_code: str) -> str:
    name = language_name_for_model(language_code)
    return (
        f"Write your entire response in {name}. "
        "All section headers, labels, and body text must be in that language."
    )


def report_section_headers(language_code: str) -> dict[str, str]:
    base = normalize_language_code(language_code)
    headers = {
        "ru": {
            "summary": "Краткое резюме",
            "video": "Что происходит на видео",
            "categories": "Разбор по категориям",
            "top3": "Топ-3 приоритета для тренировки",
            "next_video": "Следующее видео",
            "limitations": "Ограничения анализа",
        },
        "en": {
            "summary": "Brief summary",
            "video": "What happens in the video",
            "categories": "Breakdown by category",
            "top3": "Top 3 training priorities",
            "next_video": "Next video",
            "limitations": "Analysis limitations",
        },
    }
    return headers.get(base, headers["en"])


def t(lang: str, key: str, **kwargs: Any) -> str:
    ui_lang = lang if lang in UI_LANGS else DEFAULT_LANG
    template = _MESSAGES[ui_lang][key]
    return template.format(**kwargs) if kwargs else template


_MESSAGES: dict[str, dict[str, str]] = {
    "ru": {
        "welcome": (
            "🎾 *Добро пожаловать в AdvantAce!*\n\n"
            "Разбираем вашу технику по короткому видео вместе с *реальным тренером* "
            "с большим опытом.\n\n"
            "*Как это работает:*\n"
            "1. AI-помощник за ~1 минуту готовит разбор ударов, ног и баланса\n"
            "2. Опытный тренер смотрит то же видео и может добавить свой фидбек\n"
            "3. Вы задаёте вопросы — бот помнит контекст разбора\n\n"
            "*Что получите:*\n"
            "• ошибки по критичности 🔴🟠🟡\n"
            "• топ-3 приоритета на тренировку\n"
            "• комментарии тренера, когда захочет уточнить или усилить разбор\n\n"
            "*Как начать:* видео до 20 сек (лучше сбоку или сзади). "
            "Можно подпись: «болит локоть», «это форхенд».\n\n"
            "👇 *Отправьте первое видео прямо сейчас*"
        ),
        "bot_short_description": (
            "🎾 Видео до 20 сек → AI-разбор + фидбек опытного тренера. Нажмите «Старт»."
        ),
        "bot_description": (
            "🎾 AdvantAce — разбор техники с AI и реальным тренером\n\n"
            "Снимите до 20 секунд одного элемента (лучше сбоку или сзади) и отправьте сюда.\n\n"
            "Сначала AI за минуту разберёт удары, ноги и главные ошибки. "
            "Затем опытный тренер может дополнить разбор своим комментарием.\n\n"
            "Анализирует ваши видео, запоминает стиль игры, цели, историю общения "
            "и профиль игрока — и предлагает персонализированные тренировки, "
            "которые со временем становятся всё эффективнее.\n\n"
            "👇 Нажмите «Старт», чтобы начать"
        ),
        "help": (
            "📋 *Справка*\n\n"
            "• Принимаются видео до 20 МБ\n"
            "• Длительность: до 20 секунд, хватит 2–3 повторений одного удара\n"
            "• Лучшие ракурсы: сбоку, сзади-сбоку, иногда сверху\n"
            "• На видео должен быть виден игрок и его удары/движение\n"
            "• К видео можно добавить подпись: «это форхенд сверху», «болит локоть» и т.п.\n\n"
            "После видео вы сначала получаете AI-разбор, а опытный тренер может "
            "дополнить его отдельным сообщением. Вопросы пишите обычным текстом — "
            "бот отвечает в контексте последнего видео. Новое видео начинает новый диалог.\n\n"
            "/new — сбросить текущий диалог без отправки видео\n"
            "/link — код привязки к приложению iOS"
        ),
        "btn_help": "📋 Справка",
        "btn_new": "🔄 Новый разбор",
        "btn_history": "📊 Мои разборы",
        "cmd_start": "Начать работу",
        "cmd_help": "Справка по использованию",
        "cmd_plan": "Статус",
        "cmd_progress": "Мой прогресс",
        "cmd_focus": "Фокус недели",
        "cmd_new": "Новый разбор",
        "cmd_history": "Мои прошлые разборы",
        "link_code": (
            "Код для приложения AdvantAce (10 минут):\n\n`{code}`\n\n"
            "Откройте приложение кнопкой ниже."
        ),
        "btn_open_app": "Открыть в приложении",
        "link_invalid": "Код не найден или истёк. Сгенерируйте новый в приложении.",
        "link_telegram_not_empty": (
            "У этого Telegram уже есть разборы. Привязка кода из приложения "
            "нужна для пустого Telegram."
        ),
        "link_ok": "Telegram привязан к приложению.",
        "ios_waitlist_ack": (
            "📱 *Записали вас в ранний доступ к приложению для iPhone.*\n\n"
            "Напишем сюда, как только откроем доступ. А пока можно разбирать "
            "удары прямо в этом боте — вся история потом перенесётся в приложение "
            "через /link."
        ),
        "btn_upgrade_pro": "⭐ Открыть Pro",
        "paywall_text": (
            "🔒 *Лимит разборов исчерпан*\n\n"
            "В этом месяце использовано {used} из {limit}.\n"
            "Pro даёт больше разборов, память прогресса и фокус недели.\n\n"
            "Оплата через Telegram Stars — одним нажатием."
        ),
        "video_too_long": (
            "Видео длиннее {max_sec} сек. Бот анализирует технику конкретного "
            "элемента, поэтому хватит 2–3 повторений удара. "
            "Обрежьте ролик и пришлите снова."
        ),
        "plan_status": (
            "📦 *Тариф: {plan}*\n\n"
            "• Разборы в этом месяце: {used}/{limit} (осталось {left})\n"
            "• Сброс квоты: {reset}\n"
            "• Pro действует до: {expires}"
        ),
        "plan_status_open": (
            "🎾 *Открытая бета*\n\n"
            "Сейчас бот бесплатный для всех — набираем базу игроков.\n\n"
            "• Разборов в этом месяце: {used}\n"
            "• Макс. длина видео: {max_sec} сек"
        ),
        "monetization_off": (
            "Сейчас бот в открытой бете — оплата не нужна. Просто отправьте видео."
        ),
        "focus_empty": (
            "Фокус недели ещё не задан. Сделайте разбор — бот выберет фокус для этого удара."
        ),
        "focus_status": (
            "🎯 *Фокус недели*\n\n"
            "{items}\n\n"
            "Снимите следующее видео того же удара — проверим, стало ли лучше."
        ),
        "focus_status_item": "• *{stroke}*: {focus}\n  до {expires}",
        "progress_empty": (
            "Пока мало данных для прогресса. Сделайте 2–3 разбора одного удара."
        ),
        "progress_header": "📈 *Прогресс за 90 дней*",
        "progress_last_focus": "Последний фокус: {focus}",
        "invoice_title": "AdvantAce Pro — 1 месяц",
        "invoice_description": (
            "Больше разборов, фокус недели, память прогресса и упражнения."
        ),
        "payment_success": (
            "✅ *Pro активирован!*\n\n"
            "Лимит разборов увеличен. Отправьте видео — продолжим."
        ),
        "subscription_expiring": (
            "⏳ Pro заканчивается {expires}.\n"
            "Продлите подписку, чтобы не потерять лимит разборов."
        ),
        "subscription_expired": (
            "📭 Pro закончился. Вы снова на Free.\n" "Можно продлить — кнопка ниже."
        ),
        "digest_weekly": (
            "📅 *Недельный дайджест*\n\n"
            "Фокус: {focus}\n"
            "Стрик: {streak} нед. подряд\n"
            "Разборов за неделю: {analyses}\n\n"
            "Снимите короткое видео и проверим прогресс."
        ),
        "new_confirm_prompt": (
            "Переписка этого разбора сбросится. Профиль и прошлые отчёты останутся. "
            "Что учесть в новом видео — напишите в подписи к ролику."
        ),
        "new_confirm_yes": "Сбросить",
        "new_confirm_no": "Оставить",
        "new_reset_legacy": "Диалог сброшен. Отправьте новое видео для разбора.",
        "new_reset": "Переписка сброшена. Отправьте видео для разбора.",
        "new_send_video": "Отправьте видео для разбора.",
        "new_kept": "Продолжаем этот разбор.",
        "followup_out_of_scope": (
            "Могу отвечать только по этому разбору и по теннису. "
            "По другим темам помочь не могу."
        ),
        "history_empty": (
            "У вас пока нет сохранённых разборов. Отправьте видео — и я его запомню."
        ),
        "history_header": "📊 *Ваши разборы* (всего {count})\n",
        "history_priorities": "_Приоритеты:_ {top3}",
        "video_too_large": "Видео слишком большое. Максимум — {max_mb} МБ.",
        "video_unsupported": (
            "Формат видео не поддерживается. Отправьте MP4, MOV или WebM."
        ),
        "status_analyzing": (
            "⏳ Видео получено. Анализирую технику — это может занять до минуты..."
        ),
        "status_analyzing_comment": (
            "⏳ Видео и комментарий получены. Анализирую — это может занять до минуты..."
        ),
        "pf_checking": "🔍 Проверяю видео…",
        "pf_video": "📹 Видео: {facts}",
        "pf_unit_sec": "{n} с",
        "pf_unit_fps": "{n} кадров/с",
        "pf_watching": "🧠 Смотрю технику — обычно до минуты…",
        "pf_tips_header": "Совет к следующей съёмке:",
        "pf_tip_low_fps": (
            "• {fps} кадров/с — быстрые движения смазываются. Если телефон умеет, "
            "снимайте в 60 кадров/с или slow-mo."
        ),
        "pf_tip_low_res": (
            "• Разрешение {resolution} — детали техники видно хуже. "
            "Снимайте хотя бы в 720p."
        ),
        "pf_tip_dark": (
            "• Видео тёмное — суставы и ракетку видно хуже. "
            "Снимайте при хорошем свете и не против солнца."
        ),
        "pose_scanning": "🎯 Ищу удары по движению и звуку…",
        "pose_found": "Нашёл ударов: {n}. Контакт: {times} с.",
        "pose_none": "Отдельные удары не выделил. Дальше разбор по видео.",
        "dialog_ready": "*Кратко по видео*",
        "dialog_section_empty": "_В отчёте нет этой секции._",
        "dialog_title_video": "📹 *Подробнее про видео*",
        "dialog_title_cats": ("🔎 *Углублённый анализ*\nВыберите категорию:"),
        "dialog_title_top3": "📋 *Советы на тренировку*",
        "dialog_title_prio": "📌 *Совет {n}*",
        "dialog_title_error": ("🔴 *Ошибка {n} из {total}*\n\n{text}"),
        "dialog_label_remark": "Замечание",
        "dialog_label_observation": "Наблюдение",
        "dialog_label_strength": "Сильная сторона",
        "dialog_note_title": "{badge}*{label} {n} из {total}*\n\n{text}",
        "dialog_title_finish": (
            "✅ *Завершить разбор*\n\n"
            "Можете взять задание на следующее видео или оценить разбор."
        ),
        "dialog_btn_video": "📹 Подробнее про видео",
        "dialog_btn_errors": "🔴 Разбор ошибок",
        "dialog_btn_cats": "🔎 Углублённый анализ",
        "dialog_btn_top3": "📋 Советы на тренировку",
        "dialog_btn_drills": "🏋️ Упражнения",
        "dialog_btn_next": "📹 Что снять дальше",
        "dialog_btn_finish": "✅ Завершить разбор",
        "dialog_btn_enough": "✅ Достаточно",
        "dialog_btn_back": "↩️ К резюме",
        "dialog_btn_ask": "💬 Задать вопрос текстом",
        "dialog_btn_feedback": "⭐ Оценить разбор",
        "dialog_btn_err_deep": "🔍 Углубиться / рекомендация",
        "dialog_btn_err_next": "➡️ Следующая ошибка",
        "dialog_btn_obs_next": "➡️ К следующему наблюдению",
        "dialog_btn_focus": "🎯 Сформировать фокус",
        "dialog_btn_err_done": "✅ Ошибки закончились",
        "dialog_focus_ready": "🎯 *Фокус на эту неделю*\n\n{focus}",
        "dialog_focus_drill": "Упражнение: {drill}",
        "dialog_focus_empty": (
            "По этому видео не получилось выбрать один фокус. "
            "Можно завершить разбор."
        ),
        "dialog_errors_done": (
            "✅ Все приоритетные ошибки разобрали.\n"
            "Можете вернуться к резюме или завершить разбор."
        ),
        "dialog_no_errors": "В отчёте не нашлось приоритетных ошибок.",
        "dialog_continue": "Куда дальше?",
        "dialog_ask_hint": "💬 Напишите вопрос текстом — я помню этот разбор.",
        "dialog_stale": "Разбор уже закрыт. Отправьте новое видео или /new.",
        "dialog_no_cats": "В отчёте не нашлось разбивки по категориям.",
        "dialog_no_prio": "Этот пункт приоритета не найден.",
        "dialog_drill_soon": (
            "🏋️ Видео-примеры упражнений появятся в следующей версии — "
            "пока держитесь текстовой рекомендации выше."
        ),
        "video_not_found": "Видео не найдено. Отправьте его заново.",
        "video_not_found_retry": "Видео не найдено — отправьте его заново.",
        "followup_hint": "💬 Можете задавать уточняющие вопросы текстом.",
        "followup_hint_next": (
            "📹 *Следующее видео:*\n{next_video}\n\n"
            "💬 Можете задавать уточняющие вопросы текстом."
        ),
        "feedback_prompt": "Разбор был полезен?",
        "feedback_useful": "👍 Полезно",
        "feedback_not_useful": "👎 Не помогло",
        "feedback_actionable": "✅ Понятно, что делать на тренировке",
        "feedback_thanks": "Спасибо за отзыв — это помогает улучшить разборы.",
        "vi_got_video": "📹 Видео получил.",
        "vi_question_stroke": "Что будем разбирать в первую очередь?",
        "vi_question_serve_type": "Какой тип подачи?",
        "vi_question_look": "На что смотреть в первую очередь?",
        "vi_skip": "⏭ Пропустить — разбери как есть",
        "vi_invalid": "Выберите вариант на кнопках или нажмите «Пропустить».",
        "vi_in_progress": (
            "Сначала ответьте на вопрос выше — или нажмите «Пропустить»."
        ),
        "vi_opt_stroke_forehand": "🎾 Форхенд",
        "vi_opt_stroke_backhand": "🤚 Бэкхенд",
        "vi_opt_stroke_slice": "✂️ Резаный удар",
        "vi_opt_stroke_serve": "🚀 Подача",
        "vi_opt_stroke_volley": "🏓 У сетки / волей",
        "vi_opt_stroke_footwork": "👟 Ноги / передвижение",
        "vi_opt_stroke_rally": "🔄 Серия ударов / розыгрыш",
        "vi_opt_serve_type_flat": "Плоская",
        "vi_opt_serve_type_slice": "Слайс",
        "vi_opt_serve_type_kick": "Кик",
        "vi_opt_serve_type_unsure": "Не уверен",
        "vi_opt_look_technique": "Техника удара",
        "vi_opt_look_footwork": "Ноги и баланс",
        "vi_opt_look_contact": "Точка удара / тайминг",
        "vi_opt_look_general": "Общий разбор",
        "vi_val_stroke_forehand": "форхенд",
        "vi_val_stroke_backhand": "бэкхенд",
        "vi_val_stroke_slice": "резаный удар",
        "vi_val_stroke_serve": "подача",
        "vi_val_stroke_volley": "волей / игра у сетки",
        "vi_val_stroke_footwork": "ноги и передвижение",
        "vi_val_stroke_rally": "серия ударов / розыгрыш",
        "vi_val_serve_type_flat": "плоская",
        "vi_val_serve_type_slice": "слайс",
        "vi_val_serve_type_kick": "кик",
        "vi_val_serve_type_unsure": "не уверен",
        "vi_val_look_technique": "техника удара",
        "vi_val_look_footwork": "ноги и баланс",
        "vi_val_look_contact": "точка удара и тайминг",
        "vi_val_look_general": "общий разбор",
        "reminder_with_task": (
            "🎾 Давно не виделись!\n\n"
            "Домашнее задание было:\n{task}\n\n"
            "Снимите 10–20 сек сбоку или сзади и пришлите видео — посмотрим прогресс."
        ),
        "reminder_generic": (
            "🎾 Давно не виделись!\n\n"
            "Снимите 10–20 сек своего удара (сбоку или сзади) и пришлите — "
            "разберём, что изменилось."
        ),
        "survey_no_video_intro": (
            "Привет! 👋\n\n"
            "Заметили, что вы пока не отправили видео для анализа техники. "
            "Нам очень важно, чтобы бот был удобным и полезным. "
            "Поэтому хотим спросить: *что вас останавливает?*\n\n"
            "Это займёт не больше 10 секунд, но поможет нам улучшить сервис.\n\n"
            "Пожалуйста, выберите один или несколько вариантов."
        ),
        "survey_opt_record": "1️⃣ Сложно записать видео на корте",
        "survey_opt_tech": "2️⃣ Технические проблемы при загрузке",
        "survey_opt_forgot": "3️⃣ Забыл(а) / не было времени",
        "survey_opt_doubt": "4️⃣ Сомневаюсь в пользе анализа",
        "survey_opt_howto": "5️⃣ Не уверен(а), как снять видео",
        "survey_opt_shy": "6️⃣ Стесняюсь показывать технику",
        "survey_opt_other": "7️⃣ Другое",
        "survey_btn_done": "✅ Готово",
        "survey_pick_one": "Выберите хотя бы один вариант.",
        "survey_other_prompt": (
            "Напишите, что ещё мешает отправить видео — одним сообщением."
        ),
        "survey_thanks": (
            "Спасибо! 🙏 Ваш ответ поможет сделать бота удобнее.\n\n"
            "Когда будете готовы — пришлите 10–20 сек видео удара сбоку или сзади."
        ),
        "survey_coach_sent": "✅ Опрос отправлен игроку.",
        "survey_coach_failed": "⚠️ Не удалось отправить опрос игроку.",
        "survey_no_onboarding_intro": (
            "Привет! 👋\n\n"
            "Заметили, что вы нажали /start, но не завершили короткий опрос о себе. "
            "Нам важно сделать бот удобным — *что вас остановило?*\n\n"
            "Это займёт не больше 10 секунд.\n\n"
            "Пожалуйста, выберите один или несколько вариантов."
        ),
        "survey_ob_opt_long": "1️⃣ Слишком много вопросов / долго",
        "survey_ob_opt_unclear": "2️⃣ Не понял(а), зачем это нужно",
        "survey_ob_opt_forgot": "3️⃣ Забыл(а) / не было времени",
        "survey_ob_opt_doubt": "4️⃣ Сомневаюсь, что бот будет полезен",
        "survey_ob_opt_tech": "5️⃣ Технические проблемы с ботом",
        "survey_ob_opt_privacy": "6️⃣ Не хочу делиться личной информацией",
        "survey_ob_opt_other": "7️⃣ Другое",
        "survey_no_onboarding_thanks": (
            "Спасибо! 🙏 Ваш ответ поможет нам улучшить бота.\n\n"
            "Когда будете готовы — нажмите /start и пройдите короткий опрос. "
            "Это займёт минуту."
        ),
        "survey_fb_intro": (
            "Привет! 👋\n\n"
            "Мы развиваем приложение и хотим сделать его ещё полезнее. "
            "Ответь, пожалуйста, на 3 коротких вопроса — это займёт меньше минуты.\n\n"
            "*1/3. Как тебе приложение в целом?*"
        ),
        "survey_fb_rating_great": "🔥 Отлично",
        "survey_fb_rating_ok": "👍 Нормально, но есть нюансы",
        "survey_fb_rating_bad": "😕 Пока не зашло",
        "survey_fb_sub_prompt": (
            "*2/3. За что из этого ты бы готов(а) платить по подписке?*\n\n"
            "Можно выбрать несколько вариантов, потом нажми «Далее»."
        ),
        "survey_fb_sub_more_analyses": "🎬 Больше разборов / безлимит видео",
        "survey_fb_sub_coach_review": "🎾 Разбор и комментарии от тренера",
        "survey_fb_sub_deep_analysis": "🔬 Более глубокий анализ техники",
        "survey_fb_sub_plan_progress": "📈 План тренировок и прогресс",
        "survey_fb_sub_free_only": "🆓 Пока хватает бесплатной версии",
        "survey_fb_btn_next": "➡️ Далее",
        "survey_fb_open_prompt": (
            "*3/3. Последний шаг!*\n\n"
            "Что тебе больше всего нравится, а что хочется улучшить или добавить?\n\n"
            "Можешь написать сообщением или просто *надиктовать голосовое* 🎙 — "
            "мы лично всё посмотрим и послушаем."
        ),
        "survey_fb_btn_skip": "Пропустить и завершить",
        "survey_fb_thanks": (
            "Спасибо за обратную связь! 🙏\n\n"
            "Это реально помогает нам развивать приложение в нужную сторону."
        ),
        "practice_ask": (
            "🎾 *Когда следующая тренировка?*\n\n"
            "Фокус: {focus}\n"
            "Упражнение: {drill}\n\n"
            "Напомню перед занятием, на что смотреть — и спрошу после, получилось ли."
        ),
        "practice_btn_today": "Сегодня вечером",
        "practice_btn_tomorrow": "Завтра",
        "practice_btn_plus2": "Через 2–3 дня",
        "practice_btn_weekend": "В эти выходные",
        "practice_btn_unknown": "Пока не знаю",
        "practice_btn_mute": "Не беспокоить неделю",
        "practice_date_saved": (
            "✅ Записал: тренировка *{date}*.\n"
            "Перед занятием напомню про фокус и упражнение."
        ),
        "practice_date_unknown": (
            "✅ Ок — напишу завтра вечером и спрошу, получилось ли попробовать упражнение."
        ),
        "practice_muted": "👌 Не буду писать неделю. Можно вернуться в любой момент с видео.",
        "practice_pre": (
            "🎾 *Сегодня на корте*\n\n"
            "Фокус: {focus}\n"
            "Упражнение: {drill}\n\n"
            "Не надо идеально — 10–15 повторов достаточно."
        ),
        "practice_btn_pre_ok": "Понял",
        "practice_btn_pre_move": "Тренировка перенесена",
        "practice_pre_ok": "👍 Отлично. Вечером спрошу, как прошло.",
        "practice_post": ("🎾 Получилось попробовать «{drill}» на тренировке?"),
        "practice_btn_post_yes": "Да, почувствовал разницу",
        "practice_btn_post_hard": "Пробовал, пока не легло",
        "practice_btn_post_skip": "Не успел",
        "practice_post_yes": (
            "🔥 Класс. Снимите 10–20 сек того же удара (сбоку или сзади) — "
            "сравним с прошлым разбором.\n\n"
            "{next_video}"
        ),
        "practice_post_hard": (
            "Ок — упростим. На ближайшей тренировке делайте только одну вещь:\n"
            "*{cue}*\n\n"
            "Другое упражнение: {alt_drill}\n\n"
            "Когда будет готово — пришлите короткое видео."
        ),
        "practice_post_skip": ("Ничего страшного. Когда будет следующая тренировка?"),
        "practice_no_plan": "Цепочка уже закрыта. Отправьте новое видео или /new.",
        "review_ack": (
            "🎾 Видео получил.\n\n"
            "Сейчас AI-помощник подготовит разбор — обычно до минуты. "
            "Параллельно видео увидит опытный тренер и сможет добавить свой фидбек."
        ),
        "review_received": (
            "🎾 Видео получил.\n\n"
            "Сейчас AI-помощник подготовит разбор — обычно до минуты. "
            "Параллельно видео увидит опытный тренер и сможет добавить свой фидбек."
        ),
        "review_preparing": ("⏳ Анализирую технику — это может занять до минуты..."),
        "review_forum_failed": (
            "⚠️ Разбор готов, но не удалось отправить его в кабинет тренера. "
            "Мы уже видим ошибку в логах — при необходимости напишите нам."
        ),
        "review_btn_message_coach": "✉️ Написать тренеру",
        "review_btn_reply_coach": "✉️ Ответить тренеру",
        "review_btn_continue_bot": "💬 Продолжить общение с ботом",
        "review_coach_reply_hint": (
            "Кнопка ниже — ответить тренеру. Если напишете без неё, "
            "ответит ИИ-ассистент."
        ),
        "review_coach_mode_prompt": (
            "Пишите тренеру — перешлю в кабинет и отвечать не буду. "
            "Чтобы снова говорить с ИИ-ассистентом, нажмите кнопку ниже."
        ),
        "review_continue_bot_ok": ("Снова общаемся здесь. Напишите вопрос по разбору."),
        "review_message_prompt": ("Напишите сообщение тренеру — перешлю в кабинет."),
        "review_message_sent": "✅ Передал тренеру.",
        "review_no_open_job": "Сначала отправьте видео — после разбора можно писать тренеру.",
        "review_no_topic": "Сначала отправьте видео — после разбора можно писать тренеру.",
        "review_coach_hint": (
            "Опытный тренер может дополнить AI-разбор своим комментарием. "
            "Если хотите что-то уточнить у тренера — кнопка ниже."
        ),
        "review_coach_message": "💬 *Сообщение от тренера:*\n\n{text}",
        "review_coach_media_header": "💬 *Сообщение от тренера:*",
        "review_fallback_banner": (
            "⚠️ *Это предварительный разбор AI:* тренер не успел проверить вручную. "
            "Можно опираться на него на тренировке; при следующем видео тренер "
            "посмотрит приоритетнее."
        ),
        "review_coach_notes_block": "*Замечания тренера:*\n{notes}",
        "review_delivered_coach": "✅ Тренер отправил разбор.",
        "retry_status": "⏳ Повторяю разбор — это может занять до минуты...",
        "retry_button": "🔄 Попробовать ещё раз",
        "retry_simple_button": "⚡ Разобрать проще",
        "retry_simple_status": (
            "⏳ Разбираю на запасной модели — обычно отвечает быстрее..."
        ),
        "analysis_used_simple_model": (
            "ℹ️ Разбор сделан на запасной модели: основная сейчас была перегружена."
        ),
        "no_active_analysis": (
            "Сначала отправьте видео для разбора — после этого можно задавать "
            "вопросы и просить разъяснения. К видео можно добавить подпись с контекстом."
        ),
        "context_lost": (
            "Контекст разбора потерян (возможно, бот перезапускался). "
            "Отправьте видео заново — и кнопки снова заработают."
        ),
        "quick_question_failed": (
            "⚠️ Не удалось получить ответ от ИИ. Попробуйте ещё раз "
            "или задайте вопрос текстом."
        ),
        "unsupported": (
            "Отправьте видео с теннисистом (до 20 сек) или задайте текстовый вопрос "
            "после разбора. Документы и фото пока не поддерживаются."
        ),
        "no_session_internal": "Нет активного разбора. Отправьте видео.",
        "chat_ack": "Понял. Готов ответить на вопросы и уточнения по этому разбору.",
        "error_quota": (
            "⚠️ *Исчерпана квота Gemini API*\n\n"
            "Бесплатный лимит запросов закончился или для вашего ключа квота = 0.\n\n"
            "Что сделать:\n"
            "1. Проверьте лимиты: https://ai.dev/rate-limit\n"
            "2. Создайте новый ключ на https://aistudio.google.com/apikey\n"
            "   (должен начинаться с `AIzaSy...`)\n"
            "3. Подождите до сброса дневного лимита\n"
            "4. Или подключите платный тариф в Google AI Studio"
        ),
        "error_overloaded": (
            "⏳ Сейчас не получается разобрать видео — ИИ-модели перегружены.\n\n"
            "С вашим роликом всё в порядке: видео уже у тренера, он сможет дать "
            "разбор вручную.\n\n"
            "Можно также нажать «Повторить» чуть позже."
        ),
        "error_internal": (
            "⏳ Временный сбой сервиса анализа. Попробуйте ещё раз через минуту."
        ),
        "error_region": (
            "⚠️ *Gemini недоступен в вашем регионе*\n\n"
            "Запустите бота через VPN или на сервере за рубежом (VPS в EU/US)."
        ),
        "error_api_key": (
            "⚠️ *Неверный API-ключ Gemini*\n\n"
            "Создайте ключ на https://aistudio.google.com/apikey "
            "и вставьте его в файл `.env` как `GEMINI_API_KEY`."
        ),
        "error_timeout": (
            "⏱ Не успел обработать видео вовремя. "
            "Попробуйте короче ролик или повторите позже."
        ),
        "error_generic": (
            "❌ Не удалось проанализировать видео.\n\n"
            "Попробуйте ещё раз или отправьте другой ракурс. "
            "Если ошибка повторяется — проверьте ключ Gemini в `.env`."
        ),
        "analysis_fallback_status": (
            "⏳ Основная модель не ответила — пробую запасную…"
        ),
        "cmd_profile": "Мой профиль",
        "ob_intro": (
            "👋 *Давайте познакомимся — около минуты*\n\n"
            "Ответы помогут AI и тренеру точнее разобрать вашу технику: "
            "подстроят глубину критики, приоритеты и упражнения под вас."
        ),
        "ob_progress": "Вопрос {n} из {total}:",
        "ob_question_age": "Сколько лет игроку?",
        "ob_question_level": "Какой у вас уровень игры?",
        "ob_question_level_junior": "Как сейчас играет ребёнок?",
        "ob_question_hand": "Какая у вас ведущая рука?",
        "ob_question_backhand": "Какой у вас бэкхенд?",
        "ob_question_frequency": "Как часто вы играете в теннис?",
        "ob_question_experience": "Сколько лет вы в теннисе?",
        "ob_question_coaching": "Занимаетесь ли с тренером?",
        "ob_question_focus": "Что для вас сейчас главное?",
        "ob_question_injuries": (
            "Есть травмы или дискомфорт при игре?\n"
            "Опишите текстом или нажмите «Нет»."
        ),
        "ob_skip": "⏭ Пропустить настройку",
        "ob_skip_warning": (
            "Хорошо, настройку пропустили.\n\n"
            "⚠️ Без профиля разбор будет более общим — ИИ не знает ваш уровень "
            "и цели. Вы всегда можете заполнить профиль через /profile.\n\n"
            "👇 Отправьте видео до 20 сек, чтобы начать."
        ),
        "ob_complete": (
            "✅ *Профиль сохранён!*\n\n"
            "Теперь разборы будут точнее — с учётом вашего уровня и бэкхенда.\n\n"
            "👇 *Отправьте первое видео* (до 20 сек, лучше сбоку или сзади)."
        ),
        "ob_injuries_none": "Нет",
        "ob_edit_profile": "✏️ Изменить профиль",
        "ob_reset_profile": "🔄 Начать с нуля",
        "profile_reset_confirm_prompt": (
            "⚠️ *Сбросить профиль и все разборы?*\n\n"
            "Будут удалены:\n"
            "• ваш профиль (уровень, бэкхенд, травмы)\n"
            "• история всех прошлых разборов\n"
            "• текущий активный разбор\n\n"
            "После сброса вы пройдёте настройку заново — как при первом входе.\n\n"
            "Подтвердите действие:"
        ),
        "profile_reset_confirm_yes": "✅ Да, сбросить всё",
        "profile_reset_confirm_no": "❌ Отмена",
        "ob_in_progress_video": (
            "Сначала завершите настройку профиля — ответьте на вопрос выше "
            "или нажмите «Пропустить настройку»."
        ),
        "ob_invalid_answer": "Выберите вариант на кнопках или нажмите «Пропустить настройку».",
        "profile_not_set": (
            "Профиль ещё не настроен.\n\n"
            "Нажмите «Изменить профиль», чтобы пройти короткую настройку.\n\n"
            "• Язык бота и ИИ: {language}"
        ),
        "profile_skipped": (
            "Профиль не заполнен (настройка была пропущена).\n\n"
            "Разборы идут в общем режиме. Нажмите «Изменить профиль», "
            "чтобы сделать их точнее.\n\n"
            "• Язык бота и ИИ: {language}"
        ),
        "profile_view": (
            "👤 *Ваш профиль*\n\n"
            "• Язык бота и ИИ: {language}\n"
            "• Уровень: {level}\n"
            "• Ведущая рука: {hand}\n"
            "• Бэкхенд: {backhand}\n"
            "• Частота игры: {frequency}\n"
            "• Стаж: {experience}\n"
            "• Тренер: {coaching}\n"
            "{age_line}"
            "• Травмы/ограничения: {injuries}\n"
            "• Обновлён: {updated_at}\n\n"
            "«Изменить профиль» — обновить данные.\n"
            "«Начать с нуля» — удалить профиль и историю и пройти настройку заново.\n"
            "«Русский» / «English» — язык бота и ответов ИИ."
        ),
        "profile_lang_name_ru": "Русский",
        "profile_lang_name_en": "English",
        "profile_lang_device": "как в Telegram",
        "profile_btn_lang_ru": "🇷🇺 Русский",
        "profile_btn_lang_en": "🇬🇧 English",
        "profile_lang_saved": "✅ Язык бота и ответов ИИ: {language}.",
        "profile_edit_prompt": "Давайте обновим профиль.",
        "profile_age_line": "• Возраст: {age} (указан {recorded})\n",
        "profile_age_line_nodate": "• Возраст: {age}\n",
        "ob_opt_age_u8": "7 и младше",
        "ob_opt_age_y8_9": "8–9",
        "ob_opt_age_y10_11": "10–11",
        "ob_opt_age_y12_13": "12–13",
        "ob_opt_age_y14_15": "14–15",
        "ob_opt_age_y16_17": "16–17",
        "ob_opt_age_adult": "18+",
        "ob_val_age_u8": "7 и младше",
        "ob_val_age_y8_9": "8–9",
        "ob_val_age_y10_11": "10–11",
        "ob_val_age_y12_13": "12–13",
        "ob_val_age_y14_15": "14–15",
        "ob_val_age_y16_17": "16–17",
        "ob_val_age_adult": "18+",
        "ob_opt_level_beginner": "🌱 Начинающий",
        "ob_opt_level_recreational": "🎾 Любитель",
        "ob_opt_level_advanced": "💪 Продвинутый",
        "ob_opt_level_competitive": "🏆 Pro",
        "ob_opt_level_starting": "Начинает",
        "ob_opt_level_training": "Тренируется",
        "ob_opt_level_tournaments": "Играет турниры",
        "ob_opt_hand_right": "Правая",
        "ob_opt_hand_left": "Левая",
        "ob_opt_backhand_one_handed": "Одноручный",
        "ob_opt_backhand_two_handed": "Двуручный",
        "ob_opt_frequency_1": "1 раз в неделю",
        "ob_opt_frequency_2": "2 раза в неделю",
        "ob_opt_frequency_3_4": "3–4 раза в неделю",
        "ob_opt_frequency_5_plus": "5+ раз в неделю",
        "ob_opt_experience_under_1": "Меньше года",
        "ob_opt_experience_y1_3": "1–3 года",
        "ob_opt_experience_y3_7": "3–7 лет",
        "ob_opt_experience_y7_15": "7–15 лет",
        "ob_opt_experience_y15_plus": "15+ лет",
        "ob_opt_coaching_individual": "Индивидуально",
        "ob_opt_coaching_group": "В группе",
        "ob_opt_coaching_both": "И то и другое",
        "ob_opt_coaching_none": "Не занимаюсь",
        "ob_opt_focus_stability": "Стабильность",
        "ob_opt_focus_power": "Сила",
        "ob_opt_focus_technique": "Техника",
        "ob_opt_focus_footwork": "Ноги и перемещение",
        "ob_opt_focus_serve": "Подача",
        "ob_opt_focus_all": "Всё понемногу",
        "ob_val_level_beginner": "Начинающий",
        "ob_val_level_recreational": "Любитель",
        "ob_val_level_advanced": "Продвинутый",
        "ob_val_level_competitive": "Pro",
        "ob_val_level_starting": "Начинает",
        "ob_val_level_training": "Тренируется",
        "ob_val_level_tournaments": "Играет турниры",
        "ob_val_hand_right": "Правая",
        "ob_val_hand_left": "Левая",
        "ob_val_backhand_one_handed": "Одноручный",
        "ob_val_backhand_two_handed": "Двуручный",
        "ob_val_frequency_1": "1 раз в неделю",
        "ob_val_frequency_2": "2 раза в неделю",
        "ob_val_frequency_3_4": "3–4 раза в неделю",
        "ob_val_frequency_5_plus": "5+ раз в неделю",
        "ob_val_experience_under_1": "Меньше года",
        "ob_val_experience_y1_3": "1–3 года",
        "ob_val_experience_y3_7": "3–7 лет",
        "ob_val_experience_y7_15": "7–15 лет",
        "ob_val_experience_y15_plus": "15+ лет",
        "ob_val_coaching_individual": "Индивидуально",
        "ob_val_coaching_group": "В группе",
        "ob_val_coaching_both": "И то и другое",
        "ob_val_coaching_none": "Не занимаюсь",
        "ob_val_focus_strokes": "Удары",
        "ob_val_focus_stability": "Стабильность",
        "ob_val_focus_power": "Сила",
        "ob_val_focus_technique": "Техника",
        "ob_val_focus_footwork": "Ноги и перемещение",
        "ob_val_focus_serve": "Подача",
        "ob_val_focus_all": "Всё понемногу",
        "tr_btn_create": "Завести",
        "tr_btn_select": "Выбрать",
        "tr_btn_rename": "Переименовать",
        "tr_btn_archive": "Архив",
        "tr_btn_cancel": "Отмена",
        "tr_btn_back": "Назад",
        "tr_instruction": (
            "Вы в режиме тренера.\n\n"
            "1. «Завести» — имя ученика, затем анкета или пропуск.\n"
            "2. Этот ученик становится текущим. Видео идёт ему.\n"
            "3. «Выбрать» — смена ученика.\n"
            "4. «Изменить профиль» и «Переименовать» — у текущего.\n"
            "5. «Архив» — убрать из списка. История в форуме остаётся."
        ),
        "tr_home_active": "Сейчас: {name}\n\nПришлите видео этого ученика.",
        "tr_home_empty": (
            "Ученик не выбран.\n\nЗаведите карточку или выберите ученика."
        ),
        "tr_ask_name": "Имя ученика. Оно будет в списке и в теме форума.",
        "tr_name_empty": "Имя не может быть пустым.",
        "tr_name_long": "Имя длиннее 60 символов.",
        "tr_name_taken": "Такое имя уже есть среди ваших учеников.",
        "tr_name_reserved": "Это имя занято кнопкой. Выберите другое.",
        "tr_video_busy": "Сначала закончите карточку или нажмите «Отмена».",
        "tr_video_need_card": "Сначала выберите или заведите ученика.",
        "tr_ask_rename": "Новое имя для {name}.",
        "tr_renamed": "Теперь это {name}.",
        "tr_ask_archive": (
            "Чтобы убрать {name} из списка, отправьте это имя ещё раз. "
            "Тема в форуме останется."
        ),
        "tr_archived": "{name} в архиве.",
        "tr_archive_mismatch": "Имя не совпало. Архив отменён.",
        "tr_no_students": "Список пуст. Нажмите «Завести».",
        "tr_cancelled": "Отменено.",
        "tr_card_ready": "Карточка {name} готова. Видео пойдёт этому ученику.",
        "tr_profile_updated": "Профиль {name} обновлён.",
        "tr_msg_prompt": (
            "{name}. Следующее сообщение уйдёт штатному тренеру в тему "
            "этого ученика.\nОтмена — «Отмена»."
        ),
        "tr_not_yours": "Это не ваш ученик.",
        "tr_off_notice": "Режим тренера выключен.",
        "tr_need_card": "Сначала выберите ученика.",
    },
    "en": {
        "welcome": (
            "🎾 *Welcome to AdvantAce!*\n\n"
            "We review your technique from a short video with a *real coach* "
            "who has years of experience.\n\n"
            "*How it works:*\n"
            "1. An AI assistant prepares a stroke, footwork, and balance review in ~1 minute\n"
            "2. An experienced coach watches the same clip and may add personal feedback\n"
            "3. Ask follow-up questions — the bot remembers your review context\n\n"
            "*What you get:*\n"
            "• mistakes ranked by severity 🔴🟠🟡\n"
            "• top 3 training priorities\n"
            "• coach comments when they want to sharpen or expand the review\n\n"
            "*To start:* send a video up to 20 sec (side or rear angle works best). "
            'Add a caption if you like: "elbow hurts", "this is my forehand".\n\n'
            "👇 *Send your first video now*"
        ),
        "bot_short_description": (
            "🎾 Video up to 20 sec → AI review + feedback from an experienced coach. Tap Start."
        ),
        "bot_description": (
            "🎾 AdvantAce — tennis technique review with AI and a real coach\n\n"
            "Record up to 20 seconds of one element (side or rear angle works best) and send "
            "it here.\n\n"
            "First, AI breaks down strokes, footwork, and key mistakes in about a minute. "
            "Then an experienced coach may add their own comment.\n\n"
            "It analyzes your videos and remembers your playing style, goals, chat history, "
            "and player profile — then suggests personalized drills that get more effective "
            "over time.\n\n"
            "👇 Tap Start to begin"
        ),
        "help": (
            "📋 *Help*\n\n"
            "• Videos up to 20 MB are accepted\n"
            "• Length: up to 20 seconds, 2–3 repetitions of one stroke are enough\n"
            "• Best angles: side, rear-side, sometimes overhead\n"
            "• The player and their strokes/movement must be visible\n"
            '• You can add a caption: "overhead forehand", "elbow hurts", etc.\n\n'
            "After you send a video you get an AI review first; an experienced coach "
            "may add a separate comment. Send text questions anytime — the bot replies "
            "in context of the last video. A new video starts a new dialog.\n\n"
            "/new — reset the current dialog without sending a video\n"
            "/link — code to link the iOS app"
        ),
        "btn_help": "📋 Help",
        "btn_new": "🔄 New analysis",
        "btn_history": "📊 My analyses",
        "cmd_start": "Get started",
        "cmd_help": "Usage help",
        "cmd_plan": "Status",
        "cmd_progress": "My progress",
        "cmd_focus": "Weekly focus",
        "cmd_new": "New analysis",
        "cmd_history": "My past analyses",
        "link_code": (
            "Code for the AdvantAce app (10 minutes):\n\n`{code}`\n\n"
            "Open the app with the button below."
        ),
        "btn_open_app": "Open in app",
        "link_invalid": "Code not found or expired. Generate a new one in the app.",
        "link_telegram_not_empty": (
            "This Telegram account already has reviews. An app code can only "
            "link an empty Telegram account."
        ),
        "link_ok": "Telegram is linked to the app.",
        "ios_waitlist_ack": (
            "📱 *You're on the early-access list for the iPhone app.*\n\n"
            "We'll message you here as soon as it opens. In the meantime, you can "
            "send clips right in this bot — your full history will transfer to the "
            "app via /link."
        ),
        "btn_upgrade_pro": "⭐ Unlock Pro",
        "paywall_text": (
            "🔒 *Analysis limit reached*\n\n"
            "This month you used {used} of {limit}.\n"
            "Pro unlocks more analyses, weekly focus, and progress memory.\n\n"
            "Pay with Telegram Stars in one tap."
        ),
        "video_too_long": (
            "Video is longer than {max_sec}s. The bot analyzes the technique of "
            "one specific element, so 2–3 repetitions of the stroke are enough. "
            "Trim the clip and send it again."
        ),
        "plan_status": (
            "📦 *Plan: {plan}*\n\n"
            "• Analyses this month: {used}/{limit} ({left} left)\n"
            "• Quota resets: {reset}\n"
            "• Pro valid until: {expires}"
        ),
        "plan_status_open": (
            "🎾 *Open beta*\n\n"
            "The bot is free for everyone while we grow the player base.\n\n"
            "• Analyses this month: {used}\n"
            "• Max video length: {max_sec}s"
        ),
        "monetization_off": (
            "The bot is in open beta — no payment needed. Just send a video."
        ),
        "focus_empty": (
            "No weekly focus yet. Send a video — the coach will set one for that stroke."
        ),
        "focus_status": (
            "🎯 *Weekly focus*\n\n"
            "{items}\n\n"
            "Film your next clip of the same stroke — we'll check if it improved."
        ),
        "focus_status_item": "• *{stroke}*: {focus}\n  until {expires}",
        "progress_empty": (
            "Not enough data yet. Send 2–3 analyses of the same stroke."
        ),
        "progress_header": "📈 *Progress (90 days)*",
        "progress_last_focus": "Latest focus: {focus}",
        "invoice_title": "AdvantAce Pro — 1 month",
        "invoice_description": (
            "More analyses, weekly focus, progress memory, and drills."
        ),
        "payment_success": (
            "✅ *Pro activated!*\n\n"
            "Your analysis limit is higher. Send a video to continue."
        ),
        "subscription_expiring": (
            "⏳ Pro ends on {expires}.\n" "Renew to keep your higher analysis limit."
        ),
        "subscription_expired": (
            "📭 Pro ended. You're back on Free.\n" "Renew anytime — button below."
        ),
        "digest_weekly": (
            "📅 *Weekly digest*\n\n"
            "Focus: {focus}\n"
            "Streak: {streak} weeks\n"
            "Analyses this week: {analyses}\n\n"
            "Film a short clip and we'll check your progress."
        ),
        "new_confirm_prompt": (
            "This analysis chat will be reset. Your profile and past reports stay. "
            "Put anything the new video should take into account in the video caption."
        ),
        "new_confirm_yes": "Reset",
        "new_confirm_no": "Keep",
        "new_reset_legacy": "Dialog reset. Send a new video for analysis.",
        "new_reset": "Chat reset. Send a video for analysis.",
        "new_send_video": "Send a video for analysis.",
        "new_kept": "Continuing this analysis.",
        "followup_out_of_scope": (
            "I can only answer about this analysis and about tennis. "
            "I can't help with other topics."
        ),
        "history_empty": (
            "You don't have any saved analyses yet. Send a video — I'll remember it."
        ),
        "history_header": "📊 *Your analyses* ({count} total)\n",
        "history_priorities": "_Priorities:_ {top3}",
        "video_too_large": "Video is too large. Maximum size is {max_mb} MB.",
        "video_unsupported": (
            "Video format not supported. Please send MP4, MOV, or WebM."
        ),
        "status_analyzing": (
            "⏳ Video received. Analyzing technique — this may take up to a minute..."
        ),
        "status_analyzing_comment": (
            "⏳ Video and caption received. Analyzing — this may take up to a minute..."
        ),
        "pf_checking": "🔍 Checking the video…",
        "pf_video": "📹 Video: {facts}",
        "pf_unit_sec": "{n} s",
        "pf_unit_fps": "{n} fps",
        "pf_watching": "🧠 Watching your technique — usually under a minute…",
        "pf_tips_header": "Tip for your next recording:",
        "pf_tip_low_fps": (
            "• {fps} fps — fast movements get blurry. If your phone supports it, "
            "record at 60 fps or in slow-mo."
        ),
        "pf_tip_low_res": (
            "• {resolution} resolution — technique details are harder to see. "
            "Record at least in 720p."
        ),
        "pf_tip_dark": (
            "• The video is dark — joints and the racket are harder to see. "
            "Record in good light and not against the sun."
        ),
        "pose_scanning": "🎯 Finding strokes from movement and sound…",
        "pose_found": "Strokes found: {n}. Contact: {times} s.",
        "pose_none": "No separate strokes stood out. The review will use the video.",
        "dialog_ready": "*Brief take on the video*",
        "dialog_section_empty": "_This section is missing from the report._",
        "dialog_title_video": "📹 *More about the video*",
        "dialog_title_cats": "🔎 *Deep dive*\nPick a category:",
        "dialog_title_top3": "📋 *Practice tips*",
        "dialog_title_prio": "📌 *Tip {n}*",
        "dialog_title_error": "🔴 *Error {n} of {total}*\n\n{text}",
        "dialog_label_remark": "Note",
        "dialog_label_observation": "Observation",
        "dialog_label_strength": "Strength",
        "dialog_note_title": "{badge}*{label} {n} of {total}*\n\n{text}",
        "dialog_title_finish": (
            "✅ *Finish analysis*\n\n" "Get a next-video task or rate this analysis."
        ),
        "dialog_btn_video": "📹 More about the video",
        "dialog_btn_errors": "🔴 Error walkthrough",
        "dialog_btn_cats": "🔎 Deep dive",
        "dialog_btn_top3": "📋 Practice tips",
        "dialog_btn_drills": "🏋️ Drills",
        "dialog_btn_next": "📹 What to film next",
        "dialog_btn_finish": "✅ Finish analysis",
        "dialog_btn_enough": "✅ Enough",
        "dialog_btn_back": "↩️ Back to summary",
        "dialog_btn_ask": "💬 Ask in text",
        "dialog_btn_feedback": "⭐ Rate the analysis",
        "dialog_btn_err_deep": "🔍 Go deeper / tip",
        "dialog_btn_err_next": "➡️ Next error",
        "dialog_btn_obs_next": "➡️ Next observation",
        "dialog_btn_focus": "🎯 Set a focus",
        "dialog_btn_err_done": "✅ Errors done",
        "dialog_focus_ready": "🎯 *Focus for this week*\n\n{focus}",
        "dialog_focus_drill": "Drill: {drill}",
        "dialog_focus_empty": (
            "Couldn't pick a single focus from this video. You can finish the analysis."
        ),
        "dialog_errors_done": (
            "✅ All priority errors covered.\n"
            "You can go back to the summary or finish."
        ),
        "dialog_no_errors": "No priority errors found in the report.",
        "dialog_continue": "Where next?",
        "dialog_ask_hint": "💬 Type your question — I still have this analysis.",
        "dialog_stale": "This analysis is closed. Send a new video or /new.",
        "dialog_no_cats": "No category breakdown found in the report.",
        "dialog_no_prio": "That priority item was not found.",
        "dialog_drill_soon": (
            "🏋️ Video drill examples will arrive in a later version — "
            "use the written tip above for now."
        ),
        "video_not_found": "Video not found. Please send it again.",
        "video_not_found_retry": "Video not found — please send it again.",
        "followup_hint": "💬 You can ask follow-up questions in text.",
        "followup_hint_next": (
            "📹 *Next video:*\n{next_video}\n\n"
            "💬 You can ask follow-up questions in text."
        ),
        "reminder_with_task": (
            "🎾 Long time no see!\n\n"
            "Your homework was:\n{task}\n\n"
            "Film 10–20 sec from the side or back and send the video — let's check progress."
        ),
        "reminder_generic": (
            "🎾 Long time no see!\n\n"
            "Film 10–20 sec of your stroke (side or back angle) and send it — "
            "we'll see what changed."
        ),
        "survey_no_video_intro": (
            "Hi! 👋\n\n"
            "We noticed you haven't sent a video for technique analysis yet. "
            "We want AdvantAce to be useful and easy — "
            "*what's stopping you?*\n\n"
            "This takes less than 10 seconds and helps us improve.\n\n"
            "Please pick one or more options."
        ),
        "survey_opt_record": "1️⃣ Hard to record on court",
        "survey_opt_tech": "2️⃣ Upload issues (format, length)",
        "survey_opt_forgot": "3️⃣ Forgot / no time",
        "survey_opt_doubt": "4️⃣ Doubt the analysis will help",
        "survey_opt_howto": "5️⃣ Not sure how to film",
        "survey_opt_shy": "6️⃣ Shy about showing my technique",
        "survey_opt_other": "7️⃣ Other",
        "survey_btn_done": "✅ Done",
        "survey_pick_one": "Pick at least one option.",
        "survey_other_prompt": "Tell us what else is stopping you — in one message.",
        "survey_thanks": (
            "Thanks! 🙏 Your answer helps us improve.\n\n"
            "When you're ready — send a 10–20 sec side or back view clip."
        ),
        "survey_coach_sent": "✅ Survey sent to the player.",
        "survey_coach_failed": "⚠️ Couldn't send the survey to the player.",
        "survey_no_onboarding_intro": (
            "Hi! 👋\n\n"
            "We noticed you tapped /start but didn't finish the short profile quiz. "
            "We want AdvantAce to be easy — *what stopped you?*\n\n"
            "This takes less than 10 seconds.\n\n"
            "Please pick one or more options."
        ),
        "survey_ob_opt_long": "1️⃣ Too many questions / takes too long",
        "survey_ob_opt_unclear": "2️⃣ Didn't understand why it's needed",
        "survey_ob_opt_forgot": "3️⃣ Forgot / no time",
        "survey_ob_opt_doubt": "4️⃣ Doubt the bot will be useful",
        "survey_ob_opt_tech": "5️⃣ Technical issues with the bot",
        "survey_ob_opt_privacy": "6️⃣ Don't want to share personal info",
        "survey_ob_opt_other": "7️⃣ Other",
        "survey_no_onboarding_thanks": (
            "Thanks! 🙏 Your answer helps us improve.\n\n"
            "When you're ready — tap /start and complete the short profile quiz. "
            "It takes about a minute."
        ),
        "survey_fb_intro": (
            "Hi! 👋\n\n"
            "We're actively improving AdvantAce and would love your honest feedback. "
            "3 quick questions — takes less than a minute.\n\n"
            "*1/3. How do you like the app overall?*"
        ),
        "survey_fb_rating_great": "🔥 Love it",
        "survey_fb_rating_ok": "👍 Good, with some rough edges",
        "survey_fb_rating_bad": "😕 Not working for me yet",
        "survey_fb_sub_prompt": (
            "*2/3. Which of these would you consider paying for in a subscription?*\n\n"
            "Pick one or more, then tap Next."
        ),
        "survey_fb_sub_more_analyses": "🎬 More analyses / unlimited videos",
        "survey_fb_sub_coach_review": "🎾 Coach review & personal comments",
        "survey_fb_sub_deep_analysis": "🔬 Deeper technique analysis",
        "survey_fb_sub_plan_progress": "📈 Training plan & progress tracking",
        "survey_fb_sub_free_only": "🆓 Free version is enough for now",
        "survey_fb_btn_next": "➡️ Next",
        "survey_fb_open_prompt": (
            "*3/3. Last step!*\n\n"
            "What do you like most, and what would you improve or add?\n\n"
            "Reply with a text message or just *send a voice note* 🎙 — "
            "we'll personally read or listen to every one."
        ),
        "survey_fb_btn_skip": "Skip and finish",
        "survey_fb_thanks": (
            "Thank you for your feedback! 🙏\n\n"
            "It really helps us shape the app in the right direction."
        ),
        "practice_ask": (
            "🎾 *When is your next practice?*\n\n"
            "Focus: {focus}\n"
            "Drill: {drill}\n\n"
            "I'll remind you what to work on before practice — and check in after."
        ),
        "practice_btn_today": "Tonight",
        "practice_btn_tomorrow": "Tomorrow",
        "practice_btn_plus2": "In 2–3 days",
        "practice_btn_weekend": "This weekend",
        "practice_btn_unknown": "Not sure yet",
        "practice_btn_mute": "Don't ping for a week",
        "practice_date_saved": (
            "✅ Noted: practice on *{date}*.\n"
            "I'll remind you about the focus and drill beforehand."
        ),
        "practice_date_unknown": (
            "✅ Got it — I'll check in tomorrow evening and ask if you tried the drill."
        ),
        "practice_muted": "👌 I won't message for a week. Send a video anytime to continue.",
        "practice_pre": (
            "🎾 *On court today*\n\n"
            "Focus: {focus}\n"
            "Drill: {drill}\n\n"
            "Don't aim for perfect — 10–15 reps is enough."
        ),
        "practice_btn_pre_ok": "Got it",
        "practice_btn_pre_move": "Practice was moved",
        "practice_pre_ok": "👍 Great. I'll ask how it went this evening.",
        "practice_post": ("🎾 Did you get to try “{drill}” at practice?"),
        "practice_btn_post_yes": "Yes — felt a difference",
        "practice_btn_post_hard": "Tried it, not clicking yet",
        "practice_btn_post_skip": "Didn't have time",
        "practice_post_yes": (
            "🔥 Nice. Film 10–20 sec of the same stroke (side or back) — "
            "we'll compare with the last analysis.\n\n"
            "{next_video}"
        ),
        "practice_post_hard": (
            "OK — simplify. On the next practice do just one thing:\n"
            "*{cue}*\n\n"
            "Alt drill: {alt_drill}\n\n"
            "When ready — send a short video."
        ),
        "practice_post_skip": ("No worries. When is your next practice?"),
        "practice_no_plan": "That chain is closed. Send a new video or /new.",
        "review_ack": (
            "🎾 Got your video.\n\n"
            "The AI assistant will prepare a review — usually within a minute. "
            "At the same time an experienced coach will see the clip and may add feedback."
        ),
        "review_received": (
            "🎾 Got your video.\n\n"
            "The AI assistant will prepare a review — usually within a minute. "
            "At the same time an experienced coach will see the clip and may add feedback."
        ),
        "review_preparing": (
            "⏳ Analyzing technique — this may take up to a minute..."
        ),
        "review_forum_failed": (
            "⚠️ The review is ready, but I couldn't post it to the coach cabinet. "
            "Please contact us if needed."
        ),
        "review_btn_message_coach": "✉️ Message the coach",
        "review_btn_reply_coach": "✉️ Reply to the coach",
        "review_btn_continue_bot": "💬 Continue with the bot",
        "review_coach_reply_hint": (
            "The button below replies to the coach. If you write without it, "
            "the AI assistant will answer."
        ),
        "review_coach_mode_prompt": (
            "Write to the coach — I'll forward it and won't answer. "
            "To talk to the AI assistant again, use the button below."
        ),
        "review_continue_bot_ok": (
            "We're talking here again. Ask a question about the review."
        ),
        "review_message_prompt": (
            "Write a message for the coach — I'll forward it to the cabinet."
        ),
        "review_message_sent": "✅ Sent to the coach.",
        "review_no_open_job": "Send a video first — then you can message the coach.",
        "review_no_topic": "Send a video first — then you can message the coach.",
        "review_coach_hint": (
            "An experienced coach may add their own comment on the AI review. "
            "To ask the coach something — use the button below."
        ),
        "review_coach_message": "💬 *Message from the coach:*\n\n{text}",
        "review_coach_media_header": "💬 *Message from the coach:*",
        "review_fallback_banner": (
            "⚠️ *This is a preliminary AI review:* a coach didn't check it manually. "
            "You can still use it at practice; the next video will be prioritized."
        ),
        "review_coach_notes_block": "*Coach notes:*\n{notes}",
        "review_delivered_coach": "✅ The coach sent your review.",
        "feedback_prompt": "Was this analysis useful?",
        "feedback_useful": "👍 Useful",
        "feedback_not_useful": "👎 Not helpful",
        "feedback_actionable": "✅ I know what to do at practice",
        "feedback_thanks": "Thanks for the feedback — it helps improve the analyses.",
        "vi_got_video": "📹 Got the video.",
        "vi_question_stroke": "What should we look at first?",
        "vi_question_serve_type": "What kind of serve?",
        "vi_question_look": "What should I look at first?",
        "vi_skip": "⏭ Skip — analyze as-is",
        "vi_invalid": "Choose a button option or tap Skip.",
        "vi_in_progress": ("Please answer the question above — or tap Skip."),
        "vi_opt_stroke_forehand": "🎾 Forehand",
        "vi_opt_stroke_backhand": "🤚 Backhand",
        "vi_opt_stroke_slice": "✂️ Slice",
        "vi_opt_stroke_serve": "🚀 Serve",
        "vi_opt_stroke_volley": "🏓 Net / volley",
        "vi_opt_stroke_footwork": "👟 Footwork / movement",
        "vi_opt_stroke_rally": "🔄 Rally / point",
        "vi_opt_serve_type_flat": "Flat",
        "vi_opt_serve_type_slice": "Slice",
        "vi_opt_serve_type_kick": "Kick",
        "vi_opt_serve_type_unsure": "Not sure",
        "vi_opt_look_technique": "Stroke technique",
        "vi_opt_look_footwork": "Feet and balance",
        "vi_opt_look_contact": "Contact point / timing",
        "vi_opt_look_general": "General review",
        "vi_val_stroke_forehand": "forehand",
        "vi_val_stroke_backhand": "backhand",
        "vi_val_stroke_slice": "slice",
        "vi_val_stroke_serve": "serve",
        "vi_val_stroke_volley": "volley / net play",
        "vi_val_stroke_footwork": "footwork and movement",
        "vi_val_stroke_rally": "rally / point",
        "vi_val_serve_type_flat": "flat",
        "vi_val_serve_type_slice": "slice",
        "vi_val_serve_type_kick": "kick",
        "vi_val_serve_type_unsure": "not sure",
        "vi_val_look_technique": "stroke technique",
        "vi_val_look_footwork": "feet and balance",
        "vi_val_look_contact": "contact point and timing",
        "vi_val_look_general": "general review",
        "retry_status": "⏳ Retrying analysis — this may take up to a minute...",
        "retry_button": "🔄 Try again",
        "retry_simple_button": "⚡ Use simpler model",
        "retry_simple_status": (
            "⏳ Analyzing with a backup model — usually responds faster..."
        ),
        "analysis_used_simple_model": (
            "ℹ️ Analysis used a backup model because the main one was overloaded."
        ),
        "no_active_analysis": (
            "Send a video for analysis first — then you can ask questions "
            "and request clarifications. You can add a caption with context."
        ),
        "context_lost": (
            "Analysis context was lost (the bot may have restarted). "
            "Send the video again to continue."
        ),
        "quick_question_failed": (
            "⚠️ Could not get a response from the AI. Try again "
            "or ask your question in text."
        ),
        "unsupported": (
            "Send a video of a tennis player (up to 20 sec) or ask a text question "
            "after an analysis. Documents and photos are not supported yet."
        ),
        "no_session_internal": "No active analysis. Send a video.",
        "chat_ack": ("Got it. I'm ready to answer questions about this analysis."),
        "error_quota": (
            "⚠️ *Gemini API quota exhausted*\n\n"
            "The free request limit is used up or your key has zero quota.\n\n"
            "What to do:\n"
            "1. Check limits: https://ai.dev/rate-limit\n"
            "2. Create a new key at https://aistudio.google.com/apikey\n"
            "   (should start with `AIzaSy...`)\n"
            "3. Wait for the daily limit to reset\n"
            "4. Or enable a paid plan in Google AI Studio"
        ),
        "error_overloaded": (
            "⏳ Can't analyze the video right now — AI models are overloaded.\n\n"
            "Your clip is fine: it was already sent to the coach, who can review it "
            "manually.\n\n"
            "You can also tap Retry a bit later."
        ),
        "error_internal": (
            "⏳ Temporary analysis service glitch. Try again in about a minute."
        ),
        "error_region": (
            "⚠️ *Gemini is not available in your region*\n\n"
            "Run the bot via VPN or on a server abroad (VPS in EU/US)."
        ),
        "error_api_key": (
            "⚠️ *Invalid Gemini API key*\n\n"
            "Create a key at https://aistudio.google.com/apikey "
            "and set it in `.env` as `GEMINI_API_KEY`."
        ),
        "error_timeout": (
            "⏱ Could not process the video in time. "
            "Try a shorter clip or retry later."
        ),
        "error_generic": (
            "❌ Could not analyze the video.\n\n"
            "Try again or send a different angle. "
            "If it keeps failing — check the Gemini key in `.env`."
        ),
        "analysis_fallback_status": (
            "⏳ Primary model didn't respond — trying the backup model…"
        ),
        "cmd_profile": "My profile",
        "ob_intro": (
            "👋 *Let's get acquainted — about a minute*\n\n"
            "Your answers help the AI and coach review your technique more accurately: "
            "depth of critique, priorities, and drills tailored to you."
        ),
        "ob_progress": "Question {n} of {total}:",
        "ob_question_age": "How old is the player?",
        "ob_question_level": "What's your skill level?",
        "ob_question_level_junior": "How does the child play right now?",
        "ob_question_hand": "What's your dominant hand?",
        "ob_question_backhand": "What's your backhand?",
        "ob_question_frequency": "How often do you play tennis?",
        "ob_question_experience": "How many years have you played tennis?",
        "ob_question_coaching": "Do you train with a coach?",
        "ob_question_focus": "What's your primary goal right now?",
        "ob_question_injuries": (
            "Any injuries or discomfort while playing?\n" "Describe in text or tap No."
        ),
        "ob_skip": "⏭ Skip setup",
        "ob_skip_warning": (
            "OK, setup skipped.\n\n"
            "⚠️ Without a profile, analysis will be more generic — the AI doesn't "
            "know your level or goals. You can always fill your profile via /profile.\n\n"
            "👇 Send a video up to 20 sec to get started."
        ),
        "ob_complete": (
            "✅ *Profile saved!*\n\n"
            "Analyses will now be more accurate — tailored to your level and backhand.\n\n"
            "👇 *Send your first video* (up to 20 sec, side or rear angle works best)."
        ),
        "ob_injuries_none": "No",
        "ob_edit_profile": "✏️ Edit profile",
        "ob_reset_profile": "🔄 Start over",
        "profile_reset_confirm_prompt": (
            "⚠️ *Reset profile and all analyses?*\n\n"
            "This will delete:\n"
            "• your profile (level, backhand, injuries)\n"
            "• history of all past analyses\n"
            "• the current active analysis\n\n"
            "After reset you'll go through setup again — like your first visit.\n\n"
            "Confirm:"
        ),
        "profile_reset_confirm_yes": "✅ Yes, reset everything",
        "profile_reset_confirm_no": "❌ Cancel",
        "ob_in_progress_video": (
            "Please finish profile setup first — answer the question above "
            "or tap Skip setup."
        ),
        "ob_invalid_answer": "Pick an option from the buttons or tap Skip setup.",
        "profile_not_set": (
            "Profile not set up yet.\n\n"
            "Tap Edit profile to complete a short setup.\n\n"
            "• Bot and AI language: {language}"
        ),
        "profile_skipped": (
            "Profile not filled in (setup was skipped).\n\n"
            "Analyses run in generic mode. Tap Edit profile "
            "to make them more accurate.\n\n"
            "• Bot and AI language: {language}"
        ),
        "profile_view": (
            "👤 *Your profile*\n\n"
            "• Bot and AI language: {language}\n"
            "• Level: {level}\n"
            "• Dominant hand: {hand}\n"
            "• Backhand: {backhand}\n"
            "• Play frequency: {frequency}\n"
            "• Experience: {experience}\n"
            "• Coaching: {coaching}\n"
            "{age_line}"
            "• Injuries/limitations: {injuries}\n"
            "• Updated: {updated_at}\n\n"
            "Edit profile — update your details.\n"
            "Start over — delete profile and history and set up again.\n"
            "Russian / English — language of the bot and AI replies."
        ),
        "profile_lang_name_ru": "Russian",
        "profile_lang_name_en": "English",
        "profile_lang_device": "Telegram language",
        "profile_btn_lang_ru": "🇷🇺 Русский",
        "profile_btn_lang_en": "🇬🇧 English",
        "profile_lang_saved": "✅ Bot and AI language: {language}.",
        "profile_edit_prompt": "Let's update your profile.",
        "profile_age_line": "• Age: {age} (as of {recorded})\n",
        "profile_age_line_nodate": "• Age: {age}\n",
        "ob_opt_age_u8": "7 and under",
        "ob_opt_age_y8_9": "8–9",
        "ob_opt_age_y10_11": "10–11",
        "ob_opt_age_y12_13": "12–13",
        "ob_opt_age_y14_15": "14–15",
        "ob_opt_age_y16_17": "16–17",
        "ob_opt_age_adult": "18+",
        "ob_val_age_u8": "7 and under",
        "ob_val_age_y8_9": "8–9",
        "ob_val_age_y10_11": "10–11",
        "ob_val_age_y12_13": "12–13",
        "ob_val_age_y14_15": "14–15",
        "ob_val_age_y16_17": "16–17",
        "ob_val_age_adult": "18+",
        "ob_opt_level_beginner": "🌱 Beginner",
        "ob_opt_level_recreational": "🎾 Recreational",
        "ob_opt_level_advanced": "💪 Advanced",
        "ob_opt_level_competitive": "🏆 Pro",
        "ob_opt_level_starting": "Just starting",
        "ob_opt_level_training": "Training",
        "ob_opt_level_tournaments": "Plays tournaments",
        "ob_opt_hand_right": "Right",
        "ob_opt_hand_left": "Left",
        "ob_opt_backhand_one_handed": "One-handed",
        "ob_opt_backhand_two_handed": "Two-handed",
        "ob_opt_frequency_1": "Once a week",
        "ob_opt_frequency_2": "Twice a week",
        "ob_opt_frequency_3_4": "3–4 times a week",
        "ob_opt_frequency_5_plus": "5+ times a week",
        "ob_opt_experience_under_1": "Less than a year",
        "ob_opt_experience_y1_3": "1–3 years",
        "ob_opt_experience_y3_7": "3–7 years",
        "ob_opt_experience_y7_15": "7–15 years",
        "ob_opt_experience_y15_plus": "15+ years",
        "ob_opt_coaching_individual": "Individual",
        "ob_opt_coaching_group": "Group",
        "ob_opt_coaching_both": "Both",
        "ob_opt_coaching_none": "No coaching",
        "ob_opt_focus_stability": "Consistency",
        "ob_opt_focus_power": "Power",
        "ob_opt_focus_technique": "Technique",
        "ob_opt_focus_footwork": "Footwork & movement",
        "ob_opt_focus_serve": "Serve",
        "ob_opt_focus_all": "A bit of everything",
        "ob_val_level_beginner": "Beginner",
        "ob_val_level_recreational": "Recreational",
        "ob_val_level_advanced": "Advanced",
        "ob_val_level_competitive": "Pro",
        "ob_val_level_starting": "Just starting",
        "ob_val_level_training": "Training",
        "ob_val_level_tournaments": "Plays tournaments",
        "ob_val_hand_right": "Right",
        "ob_val_hand_left": "Left",
        "ob_val_backhand_one_handed": "One-handed",
        "ob_val_backhand_two_handed": "Two-handed",
        "ob_val_frequency_1": "Once a week",
        "ob_val_frequency_2": "Twice a week",
        "ob_val_frequency_3_4": "3–4 times a week",
        "ob_val_frequency_5_plus": "5+ times a week",
        "ob_val_experience_under_1": "Less than a year",
        "ob_val_experience_y1_3": "1–3 years",
        "ob_val_experience_y3_7": "3–7 years",
        "ob_val_experience_y7_15": "7–15 years",
        "ob_val_experience_y15_plus": "15+ years",
        "ob_val_coaching_individual": "Individual",
        "ob_val_coaching_group": "Group",
        "ob_val_coaching_both": "Both",
        "ob_val_coaching_none": "No coaching",
        "ob_val_focus_strokes": "Strokes",
        "ob_val_focus_stability": "Consistency",
        "ob_val_focus_power": "Power",
        "ob_val_focus_technique": "Technique",
        "ob_val_focus_footwork": "Footwork & movement",
        "ob_val_focus_serve": "Serve",
        "ob_val_focus_all": "A bit of everything",
        "tr_btn_create": "Add student",
        "tr_btn_select": "Choose",
        "tr_btn_rename": "Rename",
        "tr_btn_archive": "Archive",
        "tr_btn_cancel": "Cancel",
        "tr_btn_back": "Back",
        "tr_instruction": (
            "You are in coach mode.\n\n"
            "1. Add student — name, then the questionnaire or skip.\n"
            "2. That student becomes current. Video goes to them.\n"
            "3. Choose — switch student.\n"
            "4. Edit profile and Rename apply to the current student.\n"
            "5. Archive removes them from the list. Forum history stays."
        ),
        "tr_home_active": "Current: {name}\n\nSend this student's video.",
        "tr_home_empty": "No student selected.\n\nAdd a card or choose a student.",
        "tr_ask_name": "Student name. It is the list label and the forum topic.",
        "tr_name_empty": "The name cannot be empty.",
        "tr_name_long": "The name is longer than 60 characters.",
        "tr_name_taken": "You already have a student with this name.",
        "tr_name_reserved": "That name is a button. Pick another.",
        "tr_video_busy": "Finish the card first, or press Cancel.",
        "tr_video_need_card": "Choose or add a student first.",
        "tr_ask_rename": "New name for {name}.",
        "tr_renamed": "Now this is {name}.",
        "tr_ask_archive": (
            "To remove {name} from the list, send that name again. "
            "The forum topic stays."
        ),
        "tr_archived": "{name} is archived.",
        "tr_archive_mismatch": "The name did not match. Archive cancelled.",
        "tr_no_students": "The list is empty. Press Add student.",
        "tr_cancelled": "Cancelled.",
        "tr_card_ready": "Card {name} is ready. Video will go to this student.",
        "tr_profile_updated": "Profile of {name} updated.",
        "tr_msg_prompt": (
            "{name}. The next message goes to the staff coach in this "
            "student's topic.\nCancel — Cancel."
        ),
        "tr_not_yours": "This is not your student.",
        "tr_off_notice": "Coach mode is off.",
        "tr_need_card": "Choose a student first.",
    },
}


def sync_user_lang(context_user_data: dict, language_code: Optional[str]) -> str:
    """Сохраняет язык UI в user_data и возвращает его."""
    lang = resolve_ui_lang(language_code)
    context_user_data[LANG_KEY] = lang
    context_user_data["language_code"] = normalize_language_code(language_code)
    return lang


def get_stored_lang(context_user_data: dict) -> str:
    return context_user_data.get(LANG_KEY, DEFAULT_LANG)


def get_stored_language_code(context_user_data: dict) -> str:
    return context_user_data.get("language_code", DEFAULT_LANG)
