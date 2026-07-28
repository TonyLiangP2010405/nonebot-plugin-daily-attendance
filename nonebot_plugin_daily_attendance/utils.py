"""等级、运势、问候语等业务纯函数（移植自 core/utils.js）"""

import json
from datetime import datetime

from nonebot.log import logger

from .paths import CONFIG_DIR

# 常量定义
RANDOM_A = 1664525
RANDOM_C = 1013904223
RANDOM_M = 0x100000000
BETA_ALPHA = 2
BETA_BETA = 2

# 配置文件缓存
_config_cache: dict = {}


def load_config(config_name: str):
    """加载配置文件（带缓存）"""
    if config_name in _config_cache:
        return _config_cache[config_name]

    try:
        config_path = CONFIG_DIR / f"{config_name}.json"
        data = json.loads(config_path.read_text(encoding="utf-8"))
        _config_cache[config_name] = data
        return data
    except Exception as error:
        logger.error(f"加载配置文件失败: {config_name}.json {error}")
        return []


level_data = load_config("levelData")
fortune_data = load_config("fortuneData")
time_greetings = load_config("timeGreetings")
things_data = load_config("Things")


def calculate_level(exp: int) -> dict:
    """根据经验值计算等级"""
    left = 0
    right = len(level_data) - 1
    result = level_data[0]

    while left <= right:
        mid = (left + right) // 2
        current_level = level_data[mid]

        if exp >= current_level["exp"]:
            result = current_level
            left = mid + 1
        else:
            right = mid - 1

    return result


def get_fortune_description(fortune: int) -> str:
    """根据运势值获取运势描述"""
    left = 0
    right = len(fortune_data) - 1

    while left <= right:
        mid = (left + right) // 2
        data = fortune_data[mid]

        if data["range"][0] <= fortune <= data["range"][1]:
            return data["description"]
        elif fortune < data["range"][0]:
            right = mid - 1
        else:
            left = mid + 1

    return "未知运势"


def get_time_greeting() -> str:
    """根据当前时间获取问候语"""
    hour = datetime.now().hour
    greeting = next(
        (g for g in time_greetings if g["range"][0] <= hour < g["range"][1]), None
    )
    return greeting["message"] if greeting else "你好"


def seeded_random(seed) -> float:
    """基于种子的伪随机数生成器（与 JS 版本逐位一致）"""
    hash_ = 0
    seed_str = str(seed)

    for char in seed_str:
        hash_ = ((hash_ << 5) - hash_) + ord(char)
        hash_ = hash_ & 0xFFFFFFFF

    random_seed = hash_ & 0xFFFFFFFF
    result = (RANDOM_A * random_seed + RANDOM_C) % RANDOM_M

    return result / RANDOM_M


def get_almanac(user_id, date: str) -> dict:
    """根据用户ID和日期生成黄历"""
    good_seed = f"{user_id}_{date}_good_v3"
    bad_seed = f"{user_id}_{date}_bad_v3"

    if len(things_data) == 1:
        event = things_data[0]
        return {
            "good": f"{event['name']}——{event['good']}",
            "bad": f"{event['name']}——{event['bad']}",
        }

    good_index = int(seeded_random(good_seed) * len(things_data))
    available_indices = [i for i in range(len(things_data)) if i != good_index]

    bad_index = available_indices[int(seeded_random(bad_seed) * len(available_indices))]
    fallback = {"name": "未知事件", "good": "未知宜事", "bad": "未知忌事"}
    good_event = things_data[good_index] if good_index < len(things_data) else fallback
    bad_event = things_data[bad_index] if bad_index < len(things_data) else fallback

    return {
        "good": f"{good_event['name']}——{good_event['good']}",
        "bad": f"{bad_event['name']}——{bad_event['bad']}",
    }


def get_next_level_exp(exp: int) -> int:
    """根据当前经验值计算下一级所需经验值"""
    current_level = calculate_level(exp)
    next_level = next(
        (level for level in level_data if level["exp"] > current_level["exp"]), None
    )
    return next_level["exp"] if next_level else current_level["exp"]


def generate_normal_fortune(seed) -> int:
    """生成改进的运势值（使用Beta分布）"""
    count = 0
    beta_value = 0.0

    while True:
        u1 = seeded_random(f"{seed}_beta_u1_{count}")
        u2 = seeded_random(f"{seed}_beta_u2_{count}")

        x = u1 ** (1 / BETA_ALPHA)
        y = u2 ** (1 / BETA_BETA)
        total = x + y

        if total > 0.0001:
            beta_value = x / total
            break

        count += 1
        if count > 100:
            beta_value = seeded_random(f"{seed}_beta_fallback")
            break

    # Math.round 为四舍五入（half up），与 Python round 的银行家舍入不同
    fortune = int(beta_value * 100 + 0.5)
    return max(0, min(100, fortune))
