"""Словарь значений модели (как в книге и ТЗ). Значения — данные предметной области, по-русски.

Здесь только названия и правила из ТЗ, а не пороги: пороги, доли и нормы — в CalcSettings / Refs.
"""

from __future__ import annotations

from typing import Final

# площадки
OZON: Final = "Ozon"
WB: Final = "WB"
YM: Final = "ЯМ"
FF: Final = "ФФ"
CS: Final = "ЦС"
ONEC: Final = "1С"
MARKETPLACES: Final = (OZON, WB, YM)
CALC_PLATFORMS: Final = (OZON, WB, YM, FF)

# каналы
FBO: Final = "FBO"
FBY: Final = "FBY"
FBS: Final = "FBS"
CH_FF: Final = "ФФ"
CH_CS: Final = "ЦС"
CH_SOH: Final = "СОХ"
CH_UNBOOKED: Final = "Не забронировано"
CH_CLIENT_UNMAPPED: Final = "Клиент не сопоставлен"
CALC_CHANNELS: Final = (FBO, FBY, CH_FF)
# основной канал площадки для очереди FBS
MAIN_CHANNEL: Final = {OZON: FBO, WB: FBO, YM: FBY}

# показатели
AVAILABLE: Final = "Доступно"
REQUESTED: Final = "Заявки"
IN_TRANSIT: Final = "В пути"
TO_SHIP: Final = "К отгрузке"
PUBLISHED_FBS: Final = "Опубликовано FBS"
RESERVE: Final = "Резерв"
EXCLUDED: Final = "Исключено"
CALC_INDICATORS: Final = (AVAILABLE, IN_TRANSIT, REQUESTED, TO_SHIP)

# локации
LOC_TOTAL: Final = "Всего"
LOC_UNMAPPED: Final = "Не сопоставлено"
LOC_RF: Final = "РФ"
LOC_CS_DMD: Final = "ЦС ДМД"
LOC_FF_PREFIX: Final = "ФФ"
WAREHOUSE_UNBOOKED: Final = "Отгрузка с ЦС (без брони)"

# этапы поставок
STAGE_REQUEST: Final = "Заявка"
STAGE_UNKNOWN: Final = "Неизвестно"

# справочник
NOT_IN_REF: Final = "Нет в справочнике"
NO_ABC: Final = "Без ABC"
# стоп-лист пополнения: категория МП (ТЗ, «Расчётное ядро», шаг 7)
STOP_CATEGORIES: Final = ("На вывод", "Закрыт")

# статусы строки расчёта (первое совпадение)
ST_NO_DEMAND: Final = "0. Нет спроса"
ST_LOW_DEMAND: Final = "0. Мало спроса"
ST_OUT: Final = "1. Нет в наличии"
ST_RISK: Final = "2. Риск"
ST_BELOW: Final = "3. Ниже цели"
ST_NORM: Final = "4. Норма"
ST_OVER: Final = "5. Оверсток"

# действия
ACT_STOP: Final = "Не пополнять (вывод)"
ACT_REPLENISH: Final = "Допоставить"
ACT_WAIT: Final = "Ждать поставку"
ACT_SURPLUS: Final = "Излишек"
ACT_NONE: Final = "—"

# статусы ЦС-баланса
CS_NONE: Final = "1. Нет на ЦС"
CS_SHORT: Final = "2. ЦС не хватает"
CS_COVER: Final = "3. Покрываем"
CS_NO_NEED: Final = "4. Потребности нет"

# сигналы очереди FBS
SIG_HAS_CS: Final = "1. Закончился, есть на ЦС"
SIG_NO_CS: Final = "2. Закончился, нет на ЦС"
SIG_PUBLISHED: Final = "3. Опубликован"

# порядок ABC в очереди FBS
ABC_RANK: Final = {"A": 1, "B": 2, "C": 3}
