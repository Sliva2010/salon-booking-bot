from datetime import date, datetime, time

from salon_bot.catalog import Master
from salon_bot.slots import free_slots

MONDAY = date(2026, 11, 30)
MASTER = Master("m", "Мастер", "", frozenset({"cut"}), {0: (time(10), time(14))})
EARLY = datetime(2026, 11, 29, 9, 0)


def hhmm(slots: list[datetime]) -> list[str]:
    return [f"{s:%H:%M}" for s in slots]


def test_whole_shift_with_step():
    assert hhmm(free_slots(MONDAY, MASTER, 60, [], EARLY)) == [
        "10:00", "10:30", "11:00", "11:30", "12:00", "12:30", "13:00",
    ]  # fmt: skip


def test_service_must_fit_before_shift_end():
    assert hhmm(free_slots(MONDAY, MASTER, 90, [], EARLY))[-1] == "12:30"


def test_day_off_has_no_slots():
    assert free_slots(date(2026, 12, 1), MASTER, 30, [], EARLY) == []


def test_busy_interval_blocks_overlaps_but_not_touching_edges():
    busy = [(datetime(2026, 11, 30, 11, 0), datetime(2026, 11, 30, 12, 0))]
    assert hhmm(free_slots(MONDAY, MASTER, 60, busy, EARLY)) == ["10:00", "12:00", "12:30", "13:00"]


def test_lead_time_hides_slots_too_close_to_now():
    now = datetime(2026, 11, 30, 10, 40)
    assert hhmm(free_slots(MONDAY, MASTER, 30, [], now, lead_min=60))[0] == "12:00"


def test_site_catalog_in_sync():
    """Сайт и Mini App читают site/src/data/salon.json — он должен совпадать с salon.toml."""
    import importlib.util
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("export_catalog", root / "scripts" / "export_catalog.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert (root / "site" / "src" / "data" / "salon.json").read_text(encoding="utf-8") == module.render()
