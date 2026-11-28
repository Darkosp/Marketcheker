"""Демонстрациски ценовник: мал, но вистински, за тестови и за приказ.

Зошто постои: неколку тестови ја проверуваат СОДРЖИНАТА на страниците -
„толку вредеа попустите" на почетната, зборовите за стеснување на
`/najdi`, нивоата на `/izbor`. Без ниту еден прочитан ценовник тие паѓаат,
а CI не смее да чита живи сајтови (тестовите тоа никогаш не го прават).

Ова не е фикстура што глуми база: податоците одат низ истиот пат како
вистинското читање - `ensure_categories` → `ingest_store` → `save_result` -
па ако тој пат се скрши, скршен е и тестот.

    PYTHONPATH=/app python scripts/seed_demo_data.py           # ако е празна
    PYTHONPATH=/app python scripts/seed_demo_data.py --force   # пак

Името на синџирот е „Демо маркет" намерно: во `/sostojba` мора да се види
што е пример, а што вистинско читање.
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import delete, select

from app.catalog import default_grouper
from app.catalog.groups import GROUPS, SUBCATEGORIES
from app.core.logging import setup_logging
from app.db.session import SessionLocal, dispose_engine
from app.models import PricelistRun
from app.readers.base import PricelistReader, RawPriceRow, ReaderResult, StoreRef
from app.services.ingest import (
    ensure_categories,
    ensure_chain,
    ingest_store,
    today_local,
)

DEMO_CODE = "demo"
DEMO_NAME = "Демо маркет"
DEMO_WEBSITE = "https://primer.mk/"

STORES: tuple[StoreRef, ...] = (
    StoreRef(
        external_id="demo-1",
        name="ДЕМО 1 ЦЕНТАР",
        city="Скопје",
        address="Ул. Македонија 1",
        source_url="https://primer.mk/demo-1",
    ),
    StoreRef(
        external_id="demo-2",
        name="ДЕМО 2 АЕРОДРОМ",
        city="Скопје",
        address="Бул. Јане Сандански 2",
        source_url="https://primer.mk/demo-2",
    ),
)

SHELF_KAFE = "КАФЕ - ИНСТАНТ КАФЕ"
SHELF_MASLA = "МАСЛА ЗА ЈАДЕЊЕ - МАСЛИНОВО"
SHELF_MLECNI = "МЛЕКО И МЛЕЧНИ ПРОИЗВОДИ"

# Сто кафиња намерно: „кафе" во /najdi мора да биде ШИРОКО (над 60
# производа), за да има што да се стесни. Три бренда, за да не фати еден
# бренд целата категорија (терминот се вади само ако не е над 90%).
KAFE_BRANDS: tuple[tuple[str, int, int], ...] = (
    ("НЕСКАФЕ КЛАСИК", 30, 50),
    ("ГРАНД КАФЕ", 20, 75),
    ("ЛАВАЦА КАФЕ", 20, 85),
    ("БРАВО КАФЕ", 30, 100),
)

# (назив, опис-полица, редовна цена, цена со попуст или None)
# Редоследот е како во ценовник: непречено, без празни места.
SHELF: tuple[tuple[str, str, str, str | None], ...] = (
    # ---- Масла (и најголемиот пример: „масло" за почетната) ----
    ("МАСЛО ЗА ЈАДЕЊЕ СОНЧОГЛЕДОВО 1Л", "МАСЛА ЗА ЈАДЕЊЕ - СОНЧОГЛЕДОВО", "149", "99"),
    ("ЗЕЈТИН БРИЛИЈАНТ 1Л", SHELF_MASLA, "279", "199"),
    ("ЗЕЈТИН БРИЛИЈАНТ 2Л", SHELF_MASLA, "519", None),
    ("ЗЕЈТИН БРИЛИЈАНТ 0.5Л", SHELF_MASLA, "149", None),
    # ---- Млечни ----
    ("МЛЕКО 2.8% 1Л", SHELF_MLECNI, "69", "49"),
    ("МЛЕКО 3.2% 1Л", SHELF_MLECNI, "79", None),
    ("СИРЕЊЕ БЕЛО 400ГР", "МЛЕКО И МЛЕЧНИ - СИРЕЊЕ", "199", "149"),
    ("ЈОГУРТ 1.5% 1КГ", SHELF_MLECNI, "129", None),
    # ---- Месо, леб, основни ----
    ("ПИЛЕШКО ФИЛЕ 1КГ", "МЕСО И СУВОМЕСНАТИ", "399", "299"),
    ("ЛЕБ БЕЛ 500ГР", "ЛЕБ И ПЕЧИВА", "45", None),
    ("ЈАЈЦА 10КОМ", "ОСНОВНИ НАМИРНИЦИ", "119", "89"),
    ("ШЕЌЕР КРИСТАЛ 1КГ", "ОСНОВНИ НАМИРНИЦИ", "79", None),
    ("БРАШНО ПШЕНИЧНО 1КГ", "ОСНОВНИ НАМИРНИЦИ", "49", None),
    # ---- Пијалоци ----
    ("СОК ОД ПОРТОКАЛ 1Л", "СОКОВИ - НЕГАЗИРАНИ", "99", "69"),
    ("ВОДА НЕГАЗИРАНА 6x1.5Л", "ВОДА - НЕГАЗИРАНА", "129", None),
    ("ПИВО СВЕТЛО 0.5Л", "ПИВО", "59", None),
    # ---- Слатки, грицки, тестенини ----
    ("ЧОКОЛАДО 100ГР", "КОНДИТОРСКИ ПРОИЗВОДИ", "129", "89"),
    ("КИКИРИКИ 200ГР", "ГРИЦКИ И ЈАТКИ", "89", "59"),
    ("ТЕСТЕНИНИ 500ГР", "ТЕСТЕНИНИ И ЖИТАРКИ", "55", None),
    # ---- Козметика ----
    ("ШАМПОН 400МЛ", "КОЗМЕТИКА ЗА ГЛАВА - НЕГА НА КОСА", "249", "169"),
    ("ПАСТА ЗА ЗАБИ 100МЛ", "КОЗМЕТИКА ЗА ЗАБИ", "139", None),
    # ---- Дом ----
    ("ДЕТЕРГЕНТ ЗА АЛИШТА 3Л", "СРЕДСТВА ЗА ПЕРЕЊЕ - ЗА АЛИШТА", "699", "499"),
    ("САПУН ЗА САДОВИ 1Л", "СРЕДСТВА ЗА САДОВИ", "119", None),
    ("ТОАЛЕТНА ХАРТИЈА 8РУЛО", "ХАРТИЈА И САЛФЕТИ", "249", "189"),
    # ---- Бебе, миленици, техника, облека, училиште ----
    ("ПЕЛЕНИ 3 44КОМ", "ПЕЛЕНИ И МАРАМИЦИ", "699", "549"),
    ("ХРАНА ЗА КУЧИЊА 3КГ", "ХРАНА ЗА МИЛЕНИЦИ - ЗА КУЧИЊА", "899", "699"),
    ("БАТЕРИИ АА 4КОМ", "ТЕХНИКА И ЕЛЕКТРИКА", "199", "149"),
    ("МАИЦА ПАМУЧНА", "ОБЛЕКА И ОБУВКИ", "399", None),
    ("ТЕТРАТКА А4", "КАНЦЕЛАРИЈА, КНИГИ И УЧИЛИШТЕ", "59", None),
)

# Еден попуст важи само денес - филтерот „само еднодневни" има што да покаже.
SINGLE_DAY = "БАТЕРИИ АА 4КОМ"


def _kafe_rows(today: date) -> list[RawPriceRow]:
    """Сто кафиња, со цени по грамажа.

    Првите две грамажи од секој бренд се на попуст: листата „следиш кафе"
    мора да има што да прикаже, инаку тестот не проверува ништо.
    """
    rows: list[RawPriceRow] = []
    for brand, count, start in KAFE_BRANDS:
        for step in range(count):
            grams = start + step * 10
            name = f"{brand} {grams}ГР"
            regular = Decimal("199")
            if step < 2:
                rows.append(
                    RawPriceRow(
                        name=name,
                        description=SHELF_KAFE,
                        sale_price=Decimal("149"),
                        regular_price=regular,
                        discount_price=Decimal("149"),
                        promo_type_raw="Акциска цена",
                        valid_from=today - timedelta(days=1),
                        valid_to=today + timedelta(days=6),
                        availability="Да",
                    )
                )
                continue
            rows.append(
                RawPriceRow(
                    name=name,
                    description=SHELF_KAFE,
                    sale_price=regular,
                    regular_price=regular,
                )
            )
    return rows


def _shelf_rows(today: date) -> list[RawPriceRow]:
    """Останатиот асортиман: редовни цени и денешни попусти."""
    rows: list[RawPriceRow] = []
    for name, description, regular_raw, discount_raw in SHELF:
        regular = Decimal(regular_raw)
        if discount_raw is None:
            rows.append(
                RawPriceRow(
                    name=name,
                    description=description,
                    sale_price=regular,
                    regular_price=regular,
                )
            )
            continue

        discounted = Decimal(discount_raw)
        single = name == SINGLE_DAY
        rows.append(
            RawPriceRow(
                name=name,
                description=description,
                sale_price=discounted,
                regular_price=regular,
                discount_price=discounted,
                promo_type_raw="Акциска цена",
                valid_from=today if single else today - timedelta(days=1),
                valid_to=today if single else today + timedelta(days=6),
                availability="Да",
            )
        )
    return rows


def _rows(today: date) -> list[RawPriceRow]:
    """Целиот ценовник, како што би го вратил читач."""
    return [*_kafe_rows(today), *_shelf_rows(today)]


class _DemoReader(PricelistReader):
    """Читач што не оди на интернет: враќа подготвен ценовник.

    Мора да е вистински читач, а не рачно полнење на табелите: така
    податоците поминуваат низ `save_result` - категоризација, количини,
    цени по единица, промени, статистика.
    """

    chain_code = DEMO_CODE
    chain_name = DEMO_NAME
    website = DEMO_WEBSITE

    def __init__(self, rows: list[RawPriceRow]) -> None:
        self._rows = rows

    async def discover_stores(self) -> list[StoreRef]:
        return list(STORES)

    async def read_store(self, store: StoreRef) -> ReaderResult:
        return ReaderResult(
            store=store,
            rows=list(self._rows),
            source_url=store.source_url or DEMO_WEBSITE,
        )


async def seed(force: bool) -> int:
    today = today_local()

    async with SessionLocal() as session:
        chain = await ensure_chain(session, _DemoReader)
        if not force:
            existing = await session.scalar(
                select(PricelistRun.id)
                .where(
                    PricelistRun.chain_id == chain.id,
                    PricelistRun.run_date == today,
                )
                .limit(1)
            )
            if existing is not None:
                print("Демонстрациските податоци веќе постојат за денес.")
                print("За повторно полнење: --force")
                return 0
        else:
            # Повторното полнење не смее да остави две копии од истите
            # редови за ист ден: price_row се врзани за читањето со
            # ON DELETE CASCADE, па се брише само читањето.
            await session.execute(
                delete(PricelistRun).where(
                    PricelistRun.chain_id == chain.id,
                    PricelistRun.run_date == today,
                )
            )
            await session.commit()

        categories = await ensure_categories(session, GROUPS, SUBCATEGORIES)
        grouper = default_grouper()
        rows = _rows(today)
        reader = _DemoReader(rows)

        for ref in STORES:
            run = await ingest_store(
                session,
                reader,
                chain,
                ref,
                run_date=today,
                grouper=grouper,
                categories=categories,
            )
            await session.commit()
            print(
                f"{ref.name}: {run.rows_discount} попусти од "
                f"{run.rows_total} реда ({run.status.value})"
            )

    print(f"Готово: {len(STORES)} продавници, {len(rows)} реда за {today}.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="seed_demo_data", description=__doc__)
    parser.add_argument(
        "--force",
        action="store_true",
        help="полни пак, дури и ако денес веќе има демонстрациско читање",
    )
    args = parser.parse_args(argv)

    setup_logging("INFO")

    async def run() -> int:
        try:
            return await seed(args.force)
        finally:
            await dispose_engine()

    return asyncio.run(run())


if __name__ == "__main__":
    raise SystemExit(main())
