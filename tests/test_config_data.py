"""内置 JSON 文案库的结构与覆盖范围测试。"""

import json
from datetime import datetime

from nonebot_plugin_daily_attendance.paths import CONFIG_DIR


def _load(name: str):
    return json.loads((CONFIG_DIR / name).read_text(encoding="utf-8"))


def test_things_are_complete_and_unique():
    things = _load("Things.json")
    assert len(things) >= 250
    assert len({item["name"] for item in things}) == len(things)
    assert all(item["name"] and item["good"] and item["bad"] for item in things)


def test_fortune_ranges_cover_every_score_once():
    fortune_data = _load("fortuneData.json")
    covered_scores = [
        score
        for item in fortune_data
        for score in range(item["range"][0], item["range"][1] + 1)
    ]
    assert covered_scores == list(range(101))
    assert all(item["description"] for item in fortune_data)


def test_time_greetings_cover_every_hour_once():
    greetings = _load("timeGreetings.json")
    covered_hours = [
        hour
        for item in greetings
        for hour in range(item["range"][0], item["range"][1])
    ]
    assert covered_hours == list(range(24))
    assert all(item["message"] for item in greetings)


def test_levels_are_ordered_and_unique():
    levels = _load("levelData.json")
    assert [item["level"] for item in levels] == list(range(81))
    assert all(
        levels[index]["exp"] < levels[index + 1]["exp"]
        for index in range(len(levels) - 1)
    )
    assert len({item["name"] for item in levels}) == len(levels)


def test_special_dates_are_valid_and_unique():
    special_dates = _load("specialDates.json")
    dates = [item["date"] for item in special_dates]
    assert len(special_dates) >= 60
    assert len(set(dates)) == len(dates)
    assert "12-15" in dates
    assert all(datetime.strptime(f"2000-{value}", "%Y-%m-%d") for value in dates)
    assert all(
        item["almanac"]["good"]
        and item["almanac"]["bad"]
        and item["hitokoto"]["text"]
        and item["hitokoto"]["author"]
        for item in special_dates
    )


def test_api_config_keeps_required_endpoints():
    api_config = _load("apis.json")
    assert set(api_config) == {"HITOKOTO_API", "BG_API"}
    assert all(value.startswith("https://") for value in api_config.values())
