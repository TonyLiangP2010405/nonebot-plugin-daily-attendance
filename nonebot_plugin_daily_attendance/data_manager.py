"""用户数据管理（移植自 services/dataManager.js）"""

import asyncio
import json
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

from nonebot.log import logger

from .paths import DATA_DIR

# 数据目录（由 __init__.py 根据配置初始化）
_data_dir: Path = DATA_DIR


def init_data_dir(data_dir: str) -> None:
    global _data_dir
    _data_dir = Path(data_dir)


def _user_signs_dir() -> Path:
    return _data_dir / "user_signs"


def _snapshot_dir() -> Path:
    return _data_dir / "snapshot"


def _expired_dir() -> Path:
    return _data_dir / "expired"


def hitokoto_backup_path() -> Path:
    return _data_dir / "hitokotoBackup.json"


def get_user_data_path(user_id) -> Path:
    """获取用户数据文件路径"""
    return _user_signs_dir() / f"{user_id}.json"


def get_snapshot_path(user_id, date_str: str) -> Path:
    """获取快照文件路径"""
    return _snapshot_dir() / f"{user_id}_{date_str}.json"


def normalize_date(date_str: Optional[str]) -> Optional[str]:
    """标准化日期格式"""
    if not date_str:
        return None

    for sep in ("/", "-"):
        if sep in date_str:
            parts = date_str.split(sep)
            if len(parts) >= 3:
                year = parts[0]
                month = parts[1].zfill(2)
                day = parts[2].split(" ")[0].zfill(2)
                return f"{year}-{month}-{day}"

    return None


def calculate_consecutive_days(last_sign: Optional[str]) -> int:
    """计算连续签到天数"""
    if not last_sign:
        return 0

    normalized_date = normalize_date(last_sign)
    if not normalized_date:
        return 0

    try:
        today_str = date.today().isoformat()
        yesterday_str = (date.today() - timedelta(days=1)).isoformat()

        if normalized_date in (today_str, yesterday_str):
            return 1
        return 0
    except Exception as error:
        logger.error(f"日期解析错误: {error}")
        return 0


def _ensure_dir(dir_path: Path) -> None:
    dir_path.mkdir(parents=True, exist_ok=True)


def _normalize_user_data(user_id, user_data: dict) -> dict:
    """补全缺失字段并标准化日期"""
    if "consecutiveDays" not in user_data:
        user_data["consecutiveDays"] = calculate_consecutive_days(user_data.get("lastSign"))

    if user_data.get("lastSign"):
        normalized_date = normalize_date(user_data["lastSign"])
        if normalized_date and normalized_date != user_data["lastSign"]:
            user_data["lastSign"] = normalized_date

    return user_data


def _read_user_data(user_id) -> dict:
    _ensure_dir(_user_signs_dir())
    file_path = get_user_data_path(user_id)
    user_data = json.loads(file_path.read_text(encoding="utf-8"))
    return _normalize_user_data(user_id, user_data)


async def get_user_data(user_id) -> dict:
    """获取用户数据"""
    file_path = get_user_data_path(user_id)

    try:
        return await asyncio.to_thread(_read_user_data, user_id)
    except FileNotFoundError:
        restored_data = await check_and_restore_expired_user(user_id)
        if restored_data:
            return restored_data
        return {"exp": 0, "signDays": 0, "lastSign": None, "consecutiveDays": 0}
    except Exception:
        if not file_path.exists():
            restored_data = await check_and_restore_expired_user(user_id)
            if restored_data:
                return restored_data
            return {"exp": 0, "signDays": 0, "lastSign": None, "consecutiveDays": 0}
        raise


def _write_json(file_path: Path, data) -> None:
    file_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )


async def save_user_data(user_id, data: dict) -> None:
    """保存用户数据"""
    await asyncio.to_thread(_ensure_dir, _user_signs_dir())
    await asyncio.to_thread(_write_json, get_user_data_path(user_id), data)


async def save_sign_snapshot(user_id, date_str: str, data: dict) -> None:
    """保存签到快照"""
    await asyncio.to_thread(_ensure_dir, _snapshot_dir())
    await asyncio.to_thread(_write_json, get_snapshot_path(user_id, date_str), data)


async def get_sign_snapshot(user_id, date_str: str) -> Optional[dict]:
    """获取签到快照"""
    await asyncio.to_thread(_ensure_dir, _snapshot_dir())
    file_path = get_snapshot_path(user_id, date_str)

    def _read():
        return json.loads(file_path.read_text(encoding="utf-8"))

    try:
        return await asyncio.to_thread(_read)
    except FileNotFoundError:
        return None


async def file_exists(file_path: Path) -> bool:
    """检查文件是否存在"""
    return await asyncio.to_thread(file_path.exists)


async def check_and_restore_expired_user(user_id) -> Optional[dict]:
    """检查并恢复过期文件夹中的用户数据"""
    try:
        await asyncio.to_thread(_ensure_dir, _expired_dir())
        expired_file_path = _expired_dir() / f"{user_id}.json"

        if not await asyncio.to_thread(expired_file_path.exists):
            return None

        def _restore() -> dict:
            user_data = json.loads(expired_file_path.read_text(encoding="utf-8"))
            user_data = _normalize_user_data(user_id, user_data)
            _ensure_dir(_user_signs_dir())
            shutil.move(str(expired_file_path), str(get_user_data_path(user_id)))
            _write_json(get_user_data_path(user_id), user_data)
            return user_data

        user_data = await asyncio.to_thread(_restore)
        logger.info(f"恢复过期用户数据: {user_id}")
        return user_data
    except Exception as error:
        logger.error(f"恢复过期用户数据失败 {user_id}: {error}")
        return None


async def get_all_today_snapshots(date_str: str) -> list:
    """获取指定日期的所有签到快照"""
    await asyncio.to_thread(_ensure_dir, _snapshot_dir())

    def _read_all() -> list:
        snapshots = []
        date_suffix = f"_{date_str}.json"

        for file in _snapshot_dir().iterdir():
            if not file.name.endswith(date_suffix):
                continue
            try:
                snapshot = json.loads(file.read_text(encoding="utf-8"))
                user_id = file.name[: -len(date_suffix)]
                snapshots.append({"userId": user_id, "snapshot": snapshot})
            except Exception as error:
                logger.error(f"读取快照文件失败: {file.name} {error}")

        return snapshots

    try:
        return await asyncio.to_thread(_read_all)
    except Exception as error:
        logger.error(f"读取快照目录失败: {error}")
        return []


async def get_all_user_data() -> list:
    """获取所有用户数据"""
    await asyncio.to_thread(_ensure_dir, _user_signs_dir())

    def _list_files() -> list:
        return [f.stem for f in _user_signs_dir().iterdir() if f.suffix == ".json"]

    try:
        user_ids = await asyncio.to_thread(_list_files)
    except Exception as error:
        logger.error(f"读取用户数据目录失败: {error}")
        return []

    results = []
    for user_id in user_ids:
        try:
            user_data = await get_user_data(user_id)
            results.append({"userId": user_id, "userData": user_data})
        except Exception as error:
            logger.error(f"读取用户数据失败: {user_id}.json {error}")

    return results


async def cleanup_snapshot_dir() -> None:
    """清空快照目录（每日 00:00 定时任务）"""

    def _cleanup() -> int:
        _ensure_dir(_snapshot_dir())
        count = 0
        for file in _snapshot_dir().iterdir():
            if file.suffix == ".json":
                try:
                    file.unlink()
                    count += 1
                except Exception as error:
                    logger.error(f"删除文件失败: {file} {error}")
        return count

    count = await asyncio.to_thread(_cleanup)
    logger.info(f"清理快照文件: {count} 个")


async def move_expired_files(expired_days: int = 60) -> None:
    """将超过指定天数未签到的用户数据移动到过期文件夹（移植自 scripts/moveExpiredFiles.js）"""

    def _move() -> tuple:
        _ensure_dir(_user_signs_dir())
        _ensure_dir(_expired_dir())
        moved = 0
        skipped = 0
        errors = 0
        today = datetime.now().date()

        for file in _user_signs_dir().iterdir():
            if file.suffix != ".json":
                continue
            try:
                user_data = json.loads(file.read_text(encoding="utf-8"))
                last_sign = normalize_date(user_data.get("lastSign"))
                if not last_sign:
                    skipped += 1
                    continue
                days_diff = (today - datetime.strptime(last_sign, "%Y-%m-%d").date()).days
                if days_diff > expired_days:
                    shutil.move(str(file), str(_expired_dir() / file.name))
                    moved += 1
                else:
                    skipped += 1
            except Exception as error:
                logger.error(f"移动过期文件失败 {file.name}: {error}")
                errors += 1

        return moved, skipped, errors

    moved, skipped, errors = await asyncio.to_thread(_move)
    if moved or errors:
        logger.info(f"过期文件移动: 移动 {moved} 个, 跳过 {skipped} 个, 错误 {errors} 个")
