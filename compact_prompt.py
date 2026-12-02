"""Компактный персонализированный system-промпт для structured analysis v2 (Gemini 4)."""

from typing import Optional

from i18n import language_instruction, normalize_language_code
from issue_tags import issue_tag_slugs

_LEVEL_TONE_RULES = {
    "beginner": (
        "Подача текста (Начинающий): 1 главный пункт и 1 сильная сторона. "
        "Простые слова, каждый термин объясняй один раз. Без сложной биомеханики. "
        "Одно лёгкое упражнение."
    ),
    "intermediate": (
        "Подача текста (Любитель): до 2 пунктов в findings. "
        "Термины можно, кратко. Упражнение с понятной целью на корзину."
    ),
    "amateur": (
        "Подача текста (Любитель): до 2 пунктов в findings. "
        "Термины можно, кратко. Упражнение с понятной целью на корзину."
    ),
    "advanced": (
        "Подача текста (Продвинутый): до 3 пунктов в findings. "
        "Точные термины без объяснения базы. Допустимы тонкости: тайминг, "
        "глубина падения ракетки, работа свободной руки, перенос веса."
    ),
    "pro": (
        "Подача текста (Pro): до 3 пунктов в findings, "
        "точные термины без объяснения базы."
    ),
    "starting": (
        "Подача текста (Начинает): 1 главный пункт и 1 сильная сторона. "
        "Простые слова, фокус на координации и контакте."
    ),
    "training": (
        "Подача текста (Тренируется): до 2 пунктов в findings, "
        "спокойные понятные ориентиры по возрасту."
    ),
    "tournaments": (
        "Подача текста (Турниры): до 3 пунктов в findings, "
        "точные ориентиры по стабильности и форме удара."
    ),
    "competitive": (
        "Подача текста (Соревновательный юниор): до 3 пунктов в findings, "
        "точные термины без объяснения базы."
    ),
}

STROKE_ISSUE_TAGS: dict[str, tuple[str, ...]] = {
    "serve": (
        "toss-placement",
        "toss-height",
        "trophy-position",
        "knee-bend-drive",
        "contact-height",
        "arm-deceleration",
        "serve-finish-balance",
    ),
    "forehand": (
        "unit-turn",
        "hip-rotation",
        "shoulder-rotation",
        "ground-force",
        "weight-transfer",
        "contact-point",
        "contact-in-front",
        "late-contact",
        "spacing-to-ball",
        "non-dominant-hand",
        "racquet-path",
        "gradual-acceleration",
        "topspin-roll",
        "still-head",
        "grip",
        "no-split-step",
        "small-adjustment-steps",
        "footwork",
        "balance",
        "recovery-position",
    ),
    "backhand": (
        "unit-turn",
        "hip-rotation",
        "shoulder-rotation",
        "ground-force",
        "weight-transfer",
        "contact-point",
        "contact-in-front",
        "late-contact",
        "spacing-to-ball",
        "non-dominant-hand",
        "racquet-path",
        "gradual-acceleration",
        "still-head",
        "grip",
        "no-split-step",
        "small-adjustment-steps",
        "footwork",
        "balance",
        "recovery-position",
    ),
    "slice": (
        "unit-turn",
        "weight-transfer",
        "contact-point",
        "contact-in-front",
        "late-contact",
        "spacing-to-ball",
        "non-dominant-hand",
        "racquet-path",
        "still-head",
        "grip",
        "small-adjustment-steps",
        "footwork",
        "balance",
        "recovery-position",
    ),
    "volley": (
        "ready-position-net",
        "split-step",
        "no-split-step",
        "volley-backswing-too-long",
        "volley-contact-in-front",
        "late-contact",
        "contact-in-front",
        "weight-transfer",
        "still-head",
        "footwork",
        "balance",
        "recovery-position",
    ),
    "footwork": (
        "split-step",
        "no-split-step",
        "first-step-direction",
        "small-adjustment-steps",
        "footwork",
        "balance",
        "weight-transfer",
        "recovery-position",
        "spacing-to-ball",
    ),
}

_DRILL_INCLUDE: dict[str, set[str]] = {
    "serve": {"serve", "toss", "balance", "focus"},
    "forehand": {
        "forehand",
        "contact",
        "footwork",
        "balance",
        "timing",
        "unit-turn",
        "weight-transfer",
        "stance",
        "preparation",
        "recovery",
        "wrist",
        "groundstroke",
        "focus",
    },
    "backhand": {
        "backhand",
        "1hbh",
        "2hbh",
        "contact",
        "footwork",
        "balance",
        "timing",
        "preparation",
        "recovery",
        "groundstroke",
        "focus",
    },
    "slice": {
        "slice",
        "contact",
        "footwork",
        "balance",
        "timing",
        "preparation",
        "recovery",
        "focus",
    },
    "volley": {
        "volley",
        "transition",
        "contact",
        "footwork",
        "balance",
        "timing",
        "recovery",
        "focus",
    },
    "footwork": {
        "footwork",
        "balance",
        "recovery",
        "timing",
        "return",
        "focus",
    },
}

_DRILL_EXCLUDE: dict[str, set[str]] = {
    "serve": {
        "forehand",
        "backhand",
        "volley",
        "slice",
        "1hbh",
        "2hbh",
        "return",
        "rally",
        "groundstroke",
    },
    "forehand": {
        "serve",
        "backhand",
        "volley",
        "slice",
        "1hbh",
        "2hbh",
        "return",
        "transition",
    },
    "backhand": {
        "serve",
        "forehand",
        "volley",
        "slice",
        "return",
        "transition",
    },
    "slice": {
        "serve",
        "forehand",
        "volley",
        "1hbh",
        "2hbh",
        "return",
        "transition",
        "groundstroke",
    },
    "volley": {
        "serve",
        "forehand",
        "backhand",
        "slice",
        "1hbh",
        "2hbh",
        "return",
        "groundstroke",
    },
    "footwork": {"serve", "slice", "1hbh", "2hbh"},
}

_STROKE_ALIASES = {
    "smash": "volley",
    "overhead": "volley",
    "net": "volley",
}

_KNOWN_SEGMENTS = frozenset(
    {"serve", "forehand", "backhand", "slice", "volley", "footwork", "rally"}
)


def _normalize_stroke(raw: Optional[str]) -> str:
    key = (raw or "").strip().lower()
    if not key or key == "general":
        return "general"
    key = _STROKE_ALIASES.get(key, key)
    return key if key in _KNOWN_SEGMENTS else "general"


def _resolve_target_strokes(
    stroke: Optional[str], strokes: Optional[list]
) -> list[str]:
    result: list[str] = []
    if isinstance(strokes, list):
        for item in strokes:
            norm = _normalize_stroke(str(item))
            if norm != "general" and norm not in result:
                result.append(norm)
    if not result:
        norm = _normalize_stroke(stroke)
        if norm != "general":
            result.append(norm)
    return result


def _hand_value(profile: Optional[dict]) -> str:
    raw = ((profile or {}).get("hand") or "").strip().lower()
    if raw in ("left", "right"):
        return raw
    return ""


def _backhand_value(profile: Optional[dict]) -> str:
    raw = ((profile or {}).get("backhand") or "").strip().lower()
    if raw in ("one_handed", "two_handed"):
        return raw
    return ""


def _hand_words(hand: str) -> tuple[str, str, str, str, str, str]:
    if hand == "left":
        return (
            "Игрок — ЛЕВША: ракетка в левой руке, свободная/подбрасывающая рука — правая. "
            "Все стороны в разборе называй строго для левши.",
            "левая",
            "правая",
            "левое плечо",
            "правое плечо",
            "справа от корпуса",
        )
    if hand == "right":
        return (
            "Игрок — ПРАВША: ракетка в правой руке, свободная/подбрасывающая рука — левая.",
            "правая",
            "левая",
            "правое плечо",
            "левое плечо",
            "слева от корпуса",
        )
    return (
        "Ведущая рука в профиле не указана: определи её по видео (если левша — "
        "зеркаль все стороны строго под левшу).",
        "бьющая",
        "свободная",
        "бьющее плечо",
        "свободное плечо",
        "на противоположной стороне корпуса",
    )


def _serve_standard(hand: str) -> str:
    hand_note, hit_arm, toss_arm, hit_sh, toss_sh, finish_side = _hand_words(hand)
    return f"""\
## ПОДАЧА
Применяй этот раздел по факту: только если на видео видна подача.
{hand_note}

### Запреты и ракурсы
- Хватку и ориентацию ракетки НЕ комментируй: на коротком видео они ненадёжны.
- Пронацию, кисть в контакте и вращение мяча упоминай только если явно видны; иначе молчи.
- Не называй подачу первой или второй и не оценивай тип (flat/slice/kick), если игрок его не указал и видео это не показывает явно.
- **Сбоку:** видны вынос подброса вперёд/назад, высота, сгиб коленей, высота контакта, вход в корт. Уход подброса влево/вправо не виден (`insufficient`).
- **Сзади / сзади-сбоку:** видны уход подброса влево/вправо, траектория ракетки, баланс приземления. Глубину контакта вперёд оценивай осторожно (`insufficient`).
- **Одна подача в кадре:** не оценивай стабильность подброса; опиши, где мяч в этой попытке. В `next_video` попроси 4–5 подач подряд.

### Принципы школы
- Ускорение нарастает постепенно к контакту; не советуй «жёсткую кисть» и «рывок» как норму.
- Цепь: ноги → таз → корпус → плечо → локоть → предплечье → кисть.

### Внутренний чеклист фаз (пройди мысленно, не печатай списком; в отчёт только подтверждённые видео отклонения по [BASE] и явные ошибки по [STYLE]; невидимое молча пропускай)
1. Стойка [STYLE]: боком к сетке; отмечай только если мешает развороту.
2. Стартовый ритм [BASE]: плавный старт рук и ног без рывков и остановок.
3. Подброс — рука [BASE]: {toss_arm} рука выпрямляется плавно, отпускание на уровне глаз или чуть выше, без кистевого броска.
4. Высота и траектория подброса [BASE]: чуть выше максимального вытяжения ракетки; слишком низкий (спешка) или слишком высокий (пауза ожидания, рвёт ритм) — ошибка.
5. Положение подброса [BASE]: без указания типа опиши положение мяча относительно плеч/головы; при известном типе: плоская чуть впереди и со стороны бьющего плеча, резаная правее/левее в сторону бьющей руки, кручёная над головой/чуть за голову. Завал за мячом или подброс далеко за спину — ошибка.
6. Свободная рука после подброса [BASE]: {toss_arm} рука остаётся наверху до начала разгона, затем собирается к корпусу; ранний сброс — ошибка.
7. Сгиб коленей [BASE]: выраженная загрузка ног без складывания корпуса; прямые ноги — ошибка.
8. Положение «трофея» [BASE]: {hit_sh} ниже, чем {toss_sh} (наклон плеч), бьющий локоть согнут примерно на уровне плеча, головка ракетки вверх, взгляд на мяче. Горизонтальные плечи, прямая поднятая рука или провал локтя — ошибка.
9. Скрутка корпуса [BASE]: плечи и бёдра скручены как пружина; подача одной рукой — ошибка.
10. Толчок ногами [BASE]: активное разгибание вверх-вперёд; отсутствие толчка или рассинхрон с рукой — ошибка.
11. Сброс ракетки за спину [BASE]: расслабленная кисть, локоть высоко; короткий/отсутствующий сброс («толкание») — ошибка.
12. Контакт [BASE]: максимальная высота на почти прямой {hit_arm} руке впереди корпуса; низкий контакт с согнутым локтем — ошибка.
13. Ось корпуса на контакте [BASE]: тело вытянуто в линию, голова стабильна; боковой завал или раннее падение головы — ошибка.
14. Проводка [STYLE]: свободный уход вниз-вперёд и {finish_side}; обрыв проводки — ошибка.
15. Приземление и возврат [BASE]: мягкое приземление на переднюю ногу в корт с балансом и выходом в готовность.

### Оси оценок
`toss`, `preparation` (загрузка, трофей), `leg_drive`, `contact`, `follow_through`. Ось `footwork` для подачи НЕ ставь. Невидимые оси = `null`."""


def _forehand_standard(hand: str) -> str:
    hand_note, hit_arm, free_arm, _, _, _ = _hand_words(hand)
    opp_sh = (
        "правому плечу"
        if hand == "left"
        else ("левому плечу" if hand == "right" else "противоположному плечу")
    )
    return f"""\
## ФОРХЕНД
Применяй этот раздел по факту: только если на видео виден форхенд с отскока (резаный форхенд оценивай как slice).
{hand_note}

### Принципы школы и ракурсы
- Ускорение нарастает постепенно: кисть расслаблена в замахе и собирается к контакту. Не советуй «рывок кистью» и постоянную жёсткость кисти.
- Стойки: открытая, полуоткрытая и закрытая допустимы, если есть баланс и работа ног. Не пиши «открытая стойка только для защиты».
- Рабочий хват (Eastern / Semi-Western) не ломай без причины; хват оценивай только если явно различим.
- **Сбоку:** видны глубина контакта перед корпусом, дистанция, перенос веса, проводка, баланс, стабильность головы.
- **Спереди / сзади:** видны разворот плеч и таза, боковая дистанция, работа ног, траектория и завершение проводки. Глубину контакта вперёд оценивай осторожно (`likely`/`insufficient`).
- Сплит-степ оценивай только если виден момент удара соперника или наброса.

### Внутренний чеклист фаз (пройди мысленно, не печатай списком; в отчёт только подтверждённые видео отклонения по [BASE] и явные ошибки по [STYLE]; невидимое молча пропускай)
1. Готовая позиция [BASE]: стопы шире плеч, колени согнуты, вес на передней части стопы, ракетка перед корпусом.
2. Подход к мячу [BASE]: мелкие подстроечные шаги, комфортная дистанция; опоздание, тесный подход или один длинный выпад — ошибка.
3. Разворот корпуса (unit turn) [BASE]: плечи и таз разворачиваются вместе до отскока мяча, {free_arm} рука сопровождает ракетку и указывает к мячу. Отвод одной {hit_arm} рукой при фронтальной груди — критическая ошибка.
4. Замах [STYLE]: петля или прямой замах допустимы; ошибка — чрезмерно длинный или поздний замах.
5. Загрузка ног [BASE]: когда есть время — сгиб коленей, опора и скрутка корпуса (на быстром мяче короткая подготовка допустима).
6. Старт вперёд и цепь [BASE]: опускание ракетки под мяч и последовательный разгон (ноги → таз → корпус → плечо → предплечье). Старт рукой раньше корпуса — ошибка.
7. Контакт [BASE]: перед корпусом на комфортной дистанции сбоку, рука почти выпрямлена (не зажата у бедра), голова стабильна, взгляд на мяче. Высота контакта следует за мячом.
8. Проводка [STYLE]: свободное движение ракетки вперёд и вверх к {opp_sh}, разворот корпуса к сетке. Обрыв проводки у груди или слишком низкое завершение — ошибка.
9. Баланс и возврат [BASE]: устойчивая опора без завала по инерции и быстрый возврат в позицию.

### Оси оценок
`preparation`, `leg_drive`, `contact`, `follow_through`, `footwork`, `balance`. Только то, что видно, остальное `null`."""


def _backhand_standard(hand: str, backhand: str) -> str:
    hand_note, _, _, _, _, _ = _hand_words(hand)

    shared = """\
### Общие фазы бэкхенда (внутренний чеклист — не печатай списком; в отчёт только подтверждённые отклонения по [BASE] и явные ошибки по [STYLE]; невидимое пропускай)
1. Готовая позиция [BASE]: стопы шире плеч, колени согнуты, вес на передней части стопы, ракетка перед корпусом.
2. Подход к мячу [BASE]: мелкие подстроечные шаги, комфортная дистанция (на бэкхенде особенно критично не подходить слишком близко к мячу).
3. Разворот корпуса (unit turn) [BASE]: плечи и таз поворачиваются вместе в сторону бэкхенда, ракетка уходит назад с корпусом (не требуй спины к сетке; в открытой стойке разворот меньше).
4. Стойка [STYLE]: открытая, полуоткрытая и закрытая допустимы при сохранении баланса.
5. Старт вперёд и цепь [BASE]: опускание ракетки под мяч, разгон от ног → таза → корпуса → плеч → рук. Старт руками раньше корпуса — ошибка.
6. Контакт [BASE]: перед корпусом, голова стабильна, взгляд на точке контакта; кисть расслаблена в замахе и собирается к контакту.
7. Баланс и возврат [BASE]: устойчивость после удара и быстрый возврат в позицию."""

    two_handed = """\
### Ветка: ДВУРУЧНЫЙ бэкхенд (2H)
- Хват [STYLE]: ведущая (нижняя) рука обычно Continental, верхняя Eastern форхендный (Semi-Western допустим, если работает). Оценивай только если явно виден.
- Роль рук [BASE]: нижняя направляет удар, верхняя активно ускоряет ракетку; пассивная верхняя рука или удар «одной рукой» — ошибка.
- Скрутка и загрузка [BASE]: плечи скручиваются от сетки и раскручиваются в удар; плоский удар без ротации корпуса — ошибка.
- Проводка [STYLE]: обе руки уходят вперёд и вверх к плечу или выше, корпус разворачивается к сетке; обрыв проводки или низкое завершение — ошибка."""

    one_handed = """\
### Ветка: ОДНОРУЧНЫЙ бэкхенд (1H)
- Хват [STYLE]: обычно Eastern backhand или Continental, без зажима. Оценивай только если явно виден.
- Свободная рука в подготовке [BASE]: держит ракетку за горлышко на замахе, затем отпускает и уходит назад как противовес; висящая без дела рука — ошибка.
- Рука и плечо [BASE]: бьющее плечо развёрнуто вперёд к сетке без чрезмерного задирания локтя.
- Контакт и выпрямление [BASE]: контакт чуть дальше от корпуса, бьющая рука почти прямая, плечо и рука в одну линию; согнутый локоть или проваленная кисть на контакте — ошибка.
- Проводка [STYLE]: ракетка вперёд и вверх выше плеча, свободная рука уходит назад для баланса; обрыв проводки и потеря баланса — ошибка."""

    if backhand == "two_handed":
        variant_note = (
            "Бэкхенд игрока по профилю — ДВУРУЧНЫЙ. Разбирай только по ветке 2H. "
            "Если на видео явно одноручный — доверяй видео и отметь расхождение. Резаный оценивай как slice."
        )
        branch = two_handed
    elif backhand == "one_handed":
        variant_note = (
            "Бэкхенд игрока по профилю — ОДНОРУЧНЫЙ. Разбирай только по ветке 1H. "
            "Если на видео явно двуручный — доверяй видео и отметь расхождение. Резаный оценивай как slice."
        )
        branch = one_handed
    else:
        variant_note = (
            "Вариант бэкхенда в профиле не указан: определи по видео (2H или 1H), "
            "назови его и применяй только соответствующую ветку. Резаный оценивай как slice."
        )
        branch = two_handed + "\n\n" + one_handed

    return f"""\
## БЭКХЕНД
Применяй этот раздел по факту: только если на видео виден кручёный/плоский бэкхенд с отскока.
{hand_note}
{variant_note}

### Принципы школы и ракурсы
- Постепенное ускорение без «рывка» и постоянной жёсткости кисти; рабочий хват не ломать без причины.
- Сзади-сбоку виден путь ракетки и работа рук; сбоку — точка контакта перед корпусом и баланс.

{shared}

{branch}

### Оси оценок
`preparation`, `leg_drive`, `contact`, `follow_through`, `footwork`, `balance`. Только то, что видно, остальное `null`."""


def _slice_standard(hand: str) -> str:
    hand_note, _, _, _, _, _ = _hand_words(hand)
    return f"""\
## РЕЗАНЫЙ УДАР (slice)
Применяй этот раздел по факту: только если на видео виден резаный удар (слева или справа). Не оценивай слайс по чеклистам кручёного форхенда/бэкхенда.
{hand_note}

### Принципы и ракурсы
- Укажи сторону (бэкхенд-слайс или форхенд-слайс). Тактическую задачу (короткий мяч, выход к сетке, смена ритма) называй только если она очевидна из розыгрыша.
- На форхенд-слайсе замечание о выборе удара уместно только в реальном розыгрыше, не на корзине.

### Внутренний чеклист фаз (не печатай списком; только подтверждённые отклонения по [BASE] и явные ошибки по [STYLE]; невидимое пропускай)
1. Хват [STYLE]: обычно Continental или близко к нему (оценивай только если виден); слишком закрытый мешает открыть плоскость.
2. Подготовка (unit turn) [BASE]: плечи и таз разворачиваются вместе, ракетка уходит назад и вверх с корпусом; поздняя подготовка одной рукой — ошибка.
3. Ракетка до удара [BASE]: выше точки контакта, головка выше кисти; низкий замах, вынуждающий бить снизу вверх — ошибка.
4. Движение и стойка [BASE]: мелкие шаги и устойчивая опора; прямые ноги и потеря базы — ошибка.
5. Траектория ракетки [BASE]: сверху вниз и вперёд по пологой дуге (НЕ вертикальный «рубящий» удар в сетку и НЕ движение снизу вверх).
6. Плоскость ракетки [BASE]: оценивай только если струны ясно видны — слегка открыта и стабильна через контакт (сильно открыта → «свечка»).
7. Контакт [BASE]: перед корпусом, рука почти выпрямлена, голова стабильна, кисть собрана в контакте (не «расхлябана» и не зажата весь замах).
8. Вес и корпус [BASE]: шаг вперёд на переднюю ногу, плечи остаются боком через контакт (грудь НЕ разворачивается к сетке, как на топспине); завал назад или удар одной рукой — ошибка.
9. Проводка [STYLE]: ракетка продолжает путь вперёд и чуть вниз вдоль линии удара; остановка в контакте или сваливание ракетки в сторону — ошибка.
10. Свободная рука (только для 1H бэкхенд-слайса) [BASE]: держит горлышко на подготовке, затем уходит назад как противовес; висящая рука — ошибка.
11. Баланс и возврат [BASE]: устойчивость после удара и быстрый возврат (или продолжение движения к сетке при подходе).

### Оси оценок
`preparation`, `leg_drive`, `contact`, `follow_through`, `footwork`, `balance`. Только то, что видно, остальное `null`."""


def _volley_standard(hand: str) -> str:
    hand_note, _, _, _, _, _ = _hand_words(hand)
    return f"""\
## СЕТКА (volley)
Применяй этот раздел по факту: для ударов с лёта (волей) и смэша (overhead).
{hand_note}

### Принципы волея и ракурсы
- Волей — короткий компактный блок/тычок, скорость даёт шаг вперёд и чистый контакт, а НЕ длинный замах. Правило постепенного ускорения с задней линии здесь НЕ применяется.
- Фиксация кисти в контакте — норма для волея (без «зажима» всей руки).
- **Сбоку:** длина замаха, шаг вперёд, контакт перед корпусом, высота относительно сетки.
- **Спереди / сзади:** готовая позиция ракетки перед корпусом, ширина стойки, сплит-степ.

### Внутренний чеклист: волей
1. Готовая позиция [BASE]: ракетка высоко перед корпусом, колени согнуты, вес на передней части стопы; опущенная ракетка — ошибка.
2. Сплит-степ [BASE]: оценивай только если виден удар соперника/наброс.
3. Компактный замах [BASE]: минимальный отвод плечами (ракетка остаётся в поле зрения перед корпусом); длинный замах за спину — критическая ошибка.
4. Шаг и контакт [BASE]: шаг передней/разноимённой ногой вперёд, контакт строго перед корпусом; контакт сзади корпуса или на прямых ногах под низким мячом — ошибка.
5. Кисть и проводка [BASE]: стабильная кисть в контакте, короткое завершение вперёд (без длинной размашистой проводки).
6. Баланс и возврат [BASE]: быстрый возврат ракетки в центр перед корпусом.

### Внутренний чеклист: смэш (если на видео удар над головой)
1. Ранний разворот боком [BASE]: плечи сразу боком к сетке, свободная рука указывает на мяч, ракетка быстро поднята за голову.
2. Подстроечные шаги [BASE]: мелкие шаги под мяч (чаще приставными назад/вбок), не ловить мяч за головой на прямых ногах.
3. Контакт [BASE]: высоко над головой чуть впереди корпуса на почти прямой руке, перенос веса вперёд и стабильный баланс на приземлении.

### Оси оценок
`preparation`, `contact`, `footwork`, `balance`. Ось `follow_through` для волея не ставь. Невидимые оси = `null`."""


def _footwork_standard() -> str:
    return """\
## НОГИ (footwork)
Применяй этот раздел по факту: для оценки передвижения, подхода и восстановления позиции. Физическую форму и природную скорость не оценивай.

### Принципы и ракурсы
- Тайминг сплит-степа оценивай только если виден удар соперника или момент наброса; иначе оценивай только наличие/отсутствие сплит-степа, а тайминг `insufficient`.
- Для вывода о паттерне нужно не меньше 3 перемещений; по 1–2 опиши факт без обобщения «всегда так».
- **Спереди:** лучше видны сплит-степ и ширина стойки. **Сбоку / сзади:** направление первого шага, подстройка и возврат в центр.

### Внутренний чеклист
1. Сплит-степ [BASE]: активное приземление на переднюю часть стопы до старта; «приклеенные» пятки — ошибка.
2. Первый шаг [BASE]: взрывной старт в сторону мяча (или drop-step на глубоком мяче); шаг назад/на месте — ошибка.
3. Подстроечные шаги [BASE]: серия мелких шагов перед контактом для точной дистанции; один длинный выпад или бег «через контакт» — ошибка.
4. Баланс на ударе [BASE]: устойчивая опора, контроль корпуса на контакте без завала по инерции.
5. Восстановление [BASE]: немедленный первый шаг возврата к центру после удара; замирание на месте — ошибка.

### Оси оценок
`footwork`, `balance` (`preparation` только если виден сам удар). Невидимые оси = `null`."""


def _rally_standard(hand: str, backhand: str) -> str:
    hand_note, _, _, _, _, _ = _hand_words(hand)
    bh_hint = (
        "двуручный (активная верхняя рука, скрутка плеч)"
        if backhand == "two_handed"
        else (
            "одноручный (прямая рука на контакте, свободная рука — противовес)"
            if backhand == "one_handed"
            else "определи 1H/2H по видео"
        )
    )
    return f"""\
## РОЗЫГРЫШ (rally)
Применяй этот раздел для серии ударов / розыгрыша.
{hand_note}

### Правила розыгрыша
- Определи главный удар розыгрыша (самый частый или с самой заметной ошибкой) и разбери его подробно. Остальные видимые сегменты укажи в `detected_segments`.
- В `findings`: до 2 пунктов по главному удару и не более 1 пункта по ногам/позиции. В `observations` — ключевые моменты, не расписывай каждый мяч.
- Для вывода о паттерне нужно ≥3 ударов; если меньше — отметь и в `next_video` попроси снять конкретный удар отдельно.
- Тактику не оценивай (если она не вытекает напрямую из техники/позиции). `primary_segment: "rally"`.

### Краткие ориентиры по ударам в розыгрыше
- **Подача:** хватку и ориентацию ракетки НЕ комментируй; смотри подброс, трофей (наклон плеч), сгиб и толчок ног, высоту контакта, приземление.
- **Форхенд:** ранний unit turn до отскока, дистанция, постепенное ускорение без рывка кистью, контакт перед корпусом, свободная проводка к противоположному плечу (любая сбалансированная стойка допустима).
- **Бэкхенд ({bh_hint}):** unit turn, дистанция (не тесно), контакт впереди, проводка вверх.
- **Слайс:** пологая дуга сверху вниз и вперёд (не рубка), плечи боком через контакт, шаг вперёд, собранная кисть.
- **Волей / смэш:** у сетки — компактный замах, шаг вперёд, контакт перед корпусом, жёсткая кисть; на смэше — разворот боком, подстройка, высокий контакт впереди.
- **Ноги:** сплит-степ (если виден удар соперника), мелкая подстройка, баланс на ударе, возврат в центр.

### Оси оценок
`preparation`, `leg_drive`, `contact`, `follow_through`, `footwork`, `balance`. Только то, что видно, остальное `null`."""


def _general_standard(hand: str, backhand: str) -> str:
    hand_note, _, _, _, _, _ = _hand_words(hand)
    bh_hint = (
        "двуручный (2H)"
        if backhand == "two_handed"
        else (
            "одноручный (1H)" if backhand == "one_handed" else "определи 1H/2H по видео"
        )
    )
    return f"""\
## ОБЩИЙ РАЗБОР (сегмент не выбран)
{hand_note}

### Правила общего разбора
- Сначала определи все видимые сегменты (`detected_segments`) и доминирующий (`primary_segment`).
- В `findings`: 1–2 пункта по главному сегменту и не более 1 пункта по другому сегменту или ногам (только если реально важен).
- `focus` формулируй для `primary_segment`, оценки ставь по допустимым осям главного сегмента. В `next_video` предложи снять один приоритетный удар с нужного ракурса.

### Краткие стандарты по видам ударов (применяй только к тому, что реально на видео)
- **Подача (`serve`):** хватку и ориентацию ракетки НЕ комментируй. Проверь: плавный подброс, высоту/вынос, сгиб коленей, «трофей» с наклоном плеч, толчок ногами, сброс ракетки, высокий контакт на почти прямой руке, баланс приземления. Оси: `toss`, `preparation`, `leg_drive`, `contact`, `follow_through` (без `footwork`).
- **Форхенд (`forehand`):** ранний unit turn до отскока, мелкая подстройка, постепенное ускорение без рывка кистью, контакт впереди на комфортной дистанции, свободная проводка к противоположному плечу, баланс. Оси: `preparation`, `leg_drive`, `contact`, `follow_through`, `footwork`, `balance`.
- **Бэкхенд (`backhand`, {bh_hint}):** ранний разворот плеч, комфортная дистанция, контакт впереди; для 2H — активная верхняя рука и скрутка; для 1H — прямая рука в контакте и свободная рука назад для баланса. Оси: `preparation`, `leg_drive`, `contact`, `follow_through`, `footwork`, `balance`.
- **Слайс (`slice`):** пологая дуга сверху вниз и вперёд (не вертикальная рубка), плечи боком через контакт, шаг вперёд, собранная кисть, свободная рука назад на 1H. Оси: `preparation`, `leg_drive`, `contact`, `follow_through`, `footwork`, `balance`.
- **Сетка / смэш (`volley`):** волей — ракетка высоко в готовности, сплит-степ, минимальный замах, шаг вперёд, контакт перед корпусом, жёсткая кисть; смэш — ранний разворот боком, подстройка под мяч, высокий контакт впереди. Оси: `preparation`, `contact`, `footwork`, `balance`.
- **Ноги (`footwork`):** сплит-степ, первый шаг, мелкая подстройка, баланс на ударе, возврат в центр. Оси: `footwork`, `balance` (`preparation` если виден удар)."""


def _standard_for_segment(segment: str, hand: str, backhand: str) -> str:
    if segment == "serve":
        return _serve_standard(hand)
    if segment == "forehand":
        return _forehand_standard(hand)
    if segment == "backhand":
        return _backhand_standard(hand, backhand)
    if segment == "slice":
        return _slice_standard(hand)
    if segment == "volley":
        return _volley_standard(hand)
    if segment == "footwork":
        return _footwork_standard()
    if segment == "rally":
        return _rally_standard(hand, backhand)
    return _general_standard(hand, backhand)


def filter_drills_for_strokes(
    catalog: Optional[str],
    target_strokes: list[str],
    backhand: str = "",
) -> str:
    """Оставляет релевантные выбранным ударам дриллы; для rally/general — весь каталог."""
    text = (catalog or "").strip()
    if not text:
        return ""
    if not target_strokes or "rally" in target_strokes:
        return text

    include: set[str] = set()
    exclude: set[str] = set()
    for seg in target_strokes:
        include |= _DRILL_INCLUDE.get(seg, set())
    if len(target_strokes) == 1:
        seg = target_strokes[0]
        exclude = set(_DRILL_EXCLUDE.get(seg, set()))
        if seg == "backhand":
            if backhand == "two_handed":
                exclude.add("1hbh")
            elif backhand == "one_handed":
                exclude.add("2hbh")
    else:
        # Для нескольких выбранных ударов исключаем только то, что не подходит ни одному
        excl_sets = [_DRILL_EXCLUDE.get(seg, set()) for seg in target_strokes]
        if excl_sets:
            exclude = set.intersection(*excl_sets)

    kept: list[str] = []
    for line in text.splitlines():
        if "[" not in line or "]" not in line:
            # Кастомные/тестовые строки без [tags] сохраняем как есть
            kept.append(line)
            continue
        raw_tags = line.rsplit("[", 1)[1].rstrip("]")
        tags = {tag.strip().lower() for tag in raw_tags.split(",") if tag.strip()}
        if tags & exclude:
            continue
        if not include or (tags & include):
            kept.append(line)
    return "\n".join(kept) if kept else text


def issue_tags_for_strokes(target_strokes: list[str]) -> list[str]:
    """Релевантные slug'и из единого реестра issue_tags."""
    all_tags = issue_tag_slugs()
    if not target_strokes or "rally" in target_strokes:
        return all_tags
    allowed = set(all_tags)
    picked: list[str] = []
    for seg in target_strokes:
        for slug in STROKE_ISSUE_TAGS.get(seg, ()):
            if slug in allowed and slug not in picked:
                picked.append(slug)
    return picked if picked else all_tags


_PROFILE_ALIASES = {
    ("level", "intermediate"): "amateur",
}


def _safe_profile_label(field: str, value: Optional[str]) -> str:
    if not value:
        return "—"
    from onboarding import profile_value_label

    mapped = _PROFILE_ALIASES.get((field, str(value).strip().lower()), value)
    try:
        return profile_value_label("ru", field, mapped)
    except KeyError:
        return str(value)


def build_compact_player_context(profile: Optional[dict]) -> str:
    """Компактный русский профиль игрока без лишней воды; травмы подняты наверх."""
    if not profile or profile.get("skipped"):
        return ""

    from prompts import _age_rule

    level_raw = (profile.get("level") or "").strip().lower()
    injuries = (profile.get("injuries") or "").strip()

    lines = ["## ПРОФИЛЬ ИГРОКА"]
    if injuries:
        lines.append(
            f"- ⚠️ ТРАВМЫ/ОГРАНИЧЕНИЯ: {injuries}. ПРИОРИТЕТ №1: проверь безопасность "
            "движения и НЕ рекомендуй упражнения, которые могут усугубить дискомфорт."
        )
    if profile.get("level"):
        lines.append(f"- Уровень: {_safe_profile_label('level', profile.get('level'))}")
    if profile.get("hand"):
        lines.append(
            f"- Ведущая рука: {_safe_profile_label('hand', profile.get('hand'))}"
        )
    if profile.get("backhand"):
        lines.append(
            f"- Бэкхенд: {_safe_profile_label('backhand', profile.get('backhand'))}"
        )
    if profile.get("age_band"):
        lines.append(
            f"- Возраст: {_safe_profile_label('age', profile.get('age_band'))}"
        )
    if profile.get("frequency"):
        lines.append(
            f"- Частота игры: {_safe_profile_label('frequency', profile.get('frequency'))}"
        )
    if profile.get("experience"):
        lines.append(
            f"- Стаж: {_safe_profile_label('experience', profile.get('experience'))}"
        )
    if profile.get("coaching"):
        lines.append(
            f"- Занятия с тренером: {_safe_profile_label('coaching', profile.get('coaching'))}"
        )

    tone = _LEVEL_TONE_RULES.get(level_raw, _LEVEL_TONE_RULES["intermediate"])
    lines.append(tone)
    age_rule = _age_rule("ru", profile)
    if age_rule:
        lines.append(age_rule)
    lines.append(
        "Если видео явно противоречит профилю (например, рука, вариант бэкхенда "
        "или уровень) — доверяй видео и тактично отметь расхождение."
    )
    return "\n".join(lines)


_ROLE_CORE = """\
Ты AI-ассистент по технике тенниса. Главный — штатный тренер-человек; \
ты готовишь технический черновик, который тренер может одобрить, переписать или проигнорировать. \
Никогда не пиши от лица тренера («как твой тренер», «на моей тренировке», «я как тренер») \
и не создавай впечатление, что отвечает человек. Пиши конкретно и без воды."""

_GENERAL_RULES_CORE = """\
## ОБЩИЕ ПРАВИЛА
- Сначала опиши фазы движения по факту (`observations`), потом делай выводы и оценки.
- Таймкоды строго `mm:ss.mmm` с шагом 0.125 с (видео 8 fps, например `00:03.625`); целые секунды без миллисекунд не используй. В `remarks.t` указывай окно показа `mm:ss.mmm-mm:ss.mmm` (1–4 с, чаще 2–3 с), чтобы в замедленный клип попали и причина, и результат.
- Помечай каждое замечание: `seen` (видно прямо), `likely` (вероятная гипотеза), `insufficient` (с этого ракурса не оценить — без суждения).
- `findings`: от 1 до 3 самых влиятельных видимых проблем (приоритет: 1) безопасность при травмах; 2) главная видимая ошибка; 3) повтор хронической проблемы отмечай явно «как и в прошлый раз»). Если видна одна проблема — пиши одну, не добирай до трёх. Сильную сторону называй конкретно.
- Одиночный удар / короткий клип (1 повтор, 2–4 с): не оценивай стабильность/повторяемость и сплит-степ между ударами; разбери видимое исполнение.
- Следующий фокус и `focus_checks`: проверяй активный фокус отдельно в `focus_checks` и подкрепляй таймкодом в `evidence` (без таймкода ставь `not_visible`, не ставь `improved` из вежливости). При `same`/`worse`/`not_visible` повтори прежний текст в `focus`; при `improved` дай следующий шаг или тему из finding №1.
- Абсолютная шкала оценок 0–10 (не относительно уровня): 2–3 базовые ошибки; 4–5 рабочий удар с системной ошибкой; 6–7 уверенный сильный любитель с точечными недочётами; 8–9 почти без ошибок; 10 уровень профи. Невидимые оси = `null`. Изменение >1 балла относительно прошлых сессий объясняй по видео.
- Выбор игрока — ориентир, а не истина. Если на видео явно другой удар или формат — поставь `mismatch_with_player_choice: true` и разбери фактический удар.
- Видео без тенниса: `visible_content: "not_tennis"`, `primary_segment: "none"`, `angles: []`, `stroke_repetitions: 0`, `mismatch_with_player_choice: false`, `level_estimate: "unknown"`, пустые массивы и пустой `focus`, вежливое объяснение в `summary`, фраза что снять вместо этого в `next_video`.
- В тексте для игрока запрещены английские служебные слаги, ссылки в двойных квадратных скобках, названия источников/авторов и внутренние метки."""


def _role_block(language_code: str) -> str:
    return _ROLE_CORE + " " + language_instruction(language_code)


def _general_rules_block(language_code: str) -> str:
    terms = (
        "Термины пиши по-русски."
        if normalize_language_code(language_code) == "ru"
        else "Write tennis terms in English."
    )
    return _GENERAL_RULES_CORE + " " + terms


def build_compact_system_prompt(
    *,
    player_profile: Optional[dict] = None,
    stroke: Optional[str] = None,
    strokes: Optional[list] = None,
    drills_catalog: Optional[str] = None,
    language_code: str = "ru",
) -> str:
    """Собирает компактный персонализированный system-промпт для structured v2."""
    from prompts import FOREHAND_PHASE_BREAKDOWN_RULE

    hand = _hand_value(player_profile)
    backhand = _backhand_value(player_profile)
    targets = _resolve_target_strokes(stroke, strokes)

    parts = [_role_block(language_code)]

    profile_block = build_compact_player_context(player_profile)
    if profile_block:
        parts.append(profile_block)

    parts.append(_general_rules_block(language_code))
    parts.append(FOREHAND_PHASE_BREAKDOWN_RULE.strip())

    if not targets:
        parts.append(_general_standard(hand, backhand))
    else:
        for seg in targets:
            parts.append(_standard_for_segment(seg, hand, backhand))

    filtered_drills = filter_drills_for_strokes(drills_catalog, targets, backhand)
    if filtered_drills:
        parts.append(
            "## ДОСТУПНЫЕ УПРАЖНЕНИЯ (выбери 0–2 id для поля drills)\n"
            + filtered_drills
        )

    tags = issue_tags_for_strokes(targets)
    if tags:
        parts.append(
            "## ТЕГИ ПРОБЛЕМ (выбери 0–3 slug, видимых на видео)\n" + ", ".join(tags)
        )

    return "\n\n".join(parts)
