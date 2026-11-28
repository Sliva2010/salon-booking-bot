"""Экспорт salon.toml в JSON для сайта и Mini App: один источник правды для бота и фронтенда.

Запуск: python scripts/export_catalog.py  (тест test_site_catalog_in_sync проверяет, что файл актуален)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from salon_bot.catalog import WEEKDAYS, load_catalog  # noqa: E402

TARGET = ROOT / "site" / "src" / "data" / "salon.json"


def build() -> dict:
    c = load_catalog(ROOT / "salon.toml")
    s = c.salon
    return {
        "salon": {
            "name": s.name,
            "address": s.address,
            "phone": s.phone,
            "timezone": s.timezone.key,
            "step": s.slot_step_minutes,
            "horizon": s.booking_horizon_days,
            "lead": s.min_lead_minutes,
            "cancelHours": s.cancel_until_hours,
        },
        "services": [
            {"id": v.id, "name": v.name, "duration": v.duration, "price": v.price} for v in c.services.values()
        ],
        "masters": [
            {
                "id": m.id,
                "name": m.name,
                "title": m.title,
                "services": sorted(m.services),
                "schedule": {
                    WEEKDAYS[d]: [start.strftime("%H:%M"), end.strftime("%H:%M")]
                    for d, (start, end) in m.schedule.items()
                },
            }
            for m in c.masters.values()
        ],
    }


def render() -> str:
    return json.dumps(build(), ensure_ascii=False, indent=2) + "\n"


if __name__ == "__main__":
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(render(), encoding="utf-8")
    print(f"→ {TARGET.relative_to(ROOT)}")
