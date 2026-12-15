"""核心纯函数单元测试，参考值由 JS 原版实现计算得出（确保移植逐位一致）"""

import pytest

from nonebot_plugin_daily_attendance.data_manager import (
    calculate_consecutive_days,
    normalize_date,
)
from nonebot_plugin_daily_attendance.utils import (
    calculate_level,
    generate_normal_fortune,
    get_almanac,
    get_fortune_description,
    get_next_level_exp,
    get_time_greeting,
    seeded_random,
)


class TestSeededRandom:
    """与 JS 版 seededRandom 输出逐位一致"""

    @pytest.mark.parametrize(
        ("seed", "expected"),
        [
            ("123456_2024-01-01_fortune", 0.7866031762678176),
            ("999999999_2024-06-15_fortune", 0.7467139468062669),
            ("42_2025-12-31_good_v3", 0.10943948896601796),
        ],
    )
    def test_matches_js(self, seed, expected):
        assert seeded_random(seed) == pytest.approx(expected, abs=1e-12)

    def test_deterministic(self):
        assert seeded_random("abc") == seeded_random("abc")

    def test_range(self):
        for seed in ["a", "测试", "12345"]:
            assert 0 <= seeded_random(seed) < 1


class TestFortune:
    @pytest.mark.parametrize(
        ("seed", "expected"),
        [
            ("123456_2024-01-01_fortune", 63),
            ("999999999_2024-06-15_fortune", 27),
            ("777_2025-01-01_fortune", 19),
        ],
    )
    def test_matches_js(self, seed, expected):
        assert generate_normal_fortune(seed) == expected

    def test_range(self):
        for i in range(20):
            assert 0 <= generate_normal_fortune(f"user{i}_2024-01-01_fortune") <= 100


class TestLevel:
    def test_matches_js(self):
        assert calculate_level(0) == {"level": 0, "exp": 0, "name": "迷途学徒"}
        assert calculate_level(1500) == {"level": 3, "exp": 1500, "name": "冒险家"}
        assert calculate_level(499) == {"level": 0, "exp": 0, "name": "迷途学徒"}

    def test_next_level_exp(self):
        assert get_next_level_exp(0) == 500
        assert get_next_level_exp(500) == 1000


class TestFortuneDescription:
    def test_matches_copy_pool(self):
        assert get_fortune_description(0) == "开局先中过期攻略"
        assert get_fortune_description(50) == "焚诀一开，效率翻倍"
        assert get_fortune_description(100) == "五冠王附体，大出货"


class TestAlmanac:
    def test_matches_expanded_copy_pool(self):
        almanac = get_almanac("123456", "2024-01-01")
        assert almanac == {
            "good": "拧瓶盖——轻松拧开，毫不费力",
            "bad": "肝活动——爆肝到最后还是差一点",
        }

    def test_deterministic(self):
        assert get_almanac("1", "2024-01-01") == get_almanac("1", "2024-01-01")

    def test_good_bad_differ(self):
        almanac = get_almanac("123", "2024-05-20")
        assert almanac["good"] != almanac["bad"]


class TestTimeGreeting:
    def test_returns_string(self):
        assert isinstance(get_time_greeting(), str)


class TestDateUtils:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("2024/1/5", "2024-01-05"),
            ("2024-1-5", "2024-01-05"),
            ("2024/01/05 12:00:00", "2024-01-05"),
            (None, None),
            ("", None),
            ("invalid", None),
        ],
    )
    def test_normalize_date(self, raw, expected):
        assert normalize_date(raw) == expected

    def test_consecutive_days(self):
        from datetime import date, timedelta

        assert calculate_consecutive_days(None) == 0
        assert calculate_consecutive_days("invalid") == 0
        assert calculate_consecutive_days(date.today().isoformat()) == 1
        assert calculate_consecutive_days((date.today() - timedelta(days=1)).isoformat()) == 1
        assert calculate_consecutive_days((date.today() - timedelta(days=5)).isoformat()) == 0


class TestExpGain:
    def test_exp_gain(self):
        from nonebot_plugin_daily_attendance import calculate_exp_gain

        # 基础：floor(fortune) + 100，上限 200
        assert calculate_exp_gain(63, False) == 163
        assert calculate_exp_gain(100, False) == 200
        assert calculate_exp_gain(0, False) == 100
        # 连续签到加成 5%
        assert calculate_exp_gain(63, True) == 163 + int(163 * 0.05)
        # 额外经验加成
        assert calculate_exp_gain(100, True, 101) == 200 + int(200 * 0.05) + 101
