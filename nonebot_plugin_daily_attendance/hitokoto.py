"""随机一言与特殊日期配置（移植自 controllers/fortuneController.js 中的相关方法）"""

import asyncio
import json
import random
import time
from typing import Optional

import httpx
from nonebot.log import logger

from .data_manager import hitokoto_backup_path
from .paths import APIS_CONFIG, SPECIAL_DATES_CONFIG

_apis_config = json.loads(APIS_CONFIG.read_text(encoding="utf-8"))
HITOKOTO_API = _apis_config["HITOKOTO_API"]
BG_API = _apis_config["BG_API"]

# 默认一言备选列表
DEFAULT_QUOTES = [
    {"text": "这是一句一言", "author": "QingYingX"},
    {"text": "不知道说什么", "author": "QingYingX"},
    {"text": "神秘！", "author": "QingYingX"},
    {"text": "啊？？？", "author": "QingYingX"},
]

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

# 特殊日期配置缓存
_special_dates_cache: Optional[list] = None
_special_dates_cache_time = 0.0
CACHE_DURATION = 5 * 60  # 秒


async def load_hitokoto_backup() -> list:
    """读取备用一言库"""

    def _read() -> list:
        return json.loads(hitokoto_backup_path().read_text(encoding="utf-8"))

    try:
        return await asyncio.to_thread(_read)
    except FileNotFoundError:
        return []
    except Exception as error:
        logger.error(f"读取备用一言库失败: {error}")
        return []


async def save_hitokoto_to_backup(text: str, author: str) -> None:
    """保存一言到备用库"""
    try:
        # 排除作者为 QingYingX 的
        if author == "QingYingX":
            return

        backup_list = await load_hitokoto_backup()

        # 检查是否已存在相同的一言
        exists = any(
            item["text"] == text and item["author"] == author for item in backup_list
        )
        if exists:
            return

        backup_list.append({"text": text, "author": author})

        def _write() -> None:
            path = hitokoto_backup_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(backup_list, ensure_ascii=False, indent=2), encoding="utf-8"
            )

        await asyncio.to_thread(_write)
    except Exception as error:
        logger.error(f"保存一言到备用库失败: {error}")


async def get_random_quote() -> dict:
    """获取随机一言"""
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(
                HITOKOTO_API, headers={"User-Agent": USER_AGENT}
            )
            response.raise_for_status()
            data = response.json()

        if not data.get("hitokoto"):
            raise ValueError("一言API返回数据格式错误")

        quote = {"text": data["hitokoto"], "author": data.get("from") or "未知"}

        # 保存到备用库（排除作者为 QingYingX 的）
        if quote["author"] != "QingYingX":
            await save_hitokoto_to_backup(quote["text"], quote["author"])

        return quote
    except Exception as error:
        logger.error(f"获取一言失败: {error}")

        # 尝试从备用库中随机选择
        backup_list = await load_hitokoto_backup()
        if backup_list:
            return random.choice(backup_list)

        # 如果备用库也没有，使用默认一言
        return random.choice(DEFAULT_QUOTES)


async def load_special_dates_config() -> list:
    """加载特殊日期配置（带缓存）"""
    global _special_dates_cache, _special_dates_cache_time

    now = time.time()
    # 如果缓存有效，直接返回
    if _special_dates_cache is not None and (now - _special_dates_cache_time) < CACHE_DURATION:
        return _special_dates_cache

    def _read() -> list:
        return json.loads(SPECIAL_DATES_CONFIG.read_text(encoding="utf-8"))

    try:
        special_dates = await asyncio.to_thread(_read)
        _special_dates_cache = special_dates
        _special_dates_cache_time = now
        return special_dates
    except FileNotFoundError:
        _special_dates_cache = []
        _special_dates_cache_time = now
        return []
    except Exception as error:
        logger.error(f"读取特殊日期配置失败: {error}")
        return []


async def get_special_date_config(date_str: str) -> Optional[dict]:
    """获取特殊日期配置，如果不是特殊日期则返回 None"""
    special_dates = await load_special_dates_config()

    # 查找匹配的特殊日期配置
    config = next(
        (
            item
            for item in special_dates
            if (item if isinstance(item, str) else item.get("date")) == date_str
        ),
        None,
    )

    if config and isinstance(config, dict) and config.get("date"):
        # 新格式：返回完整配置
        return config

    return None
