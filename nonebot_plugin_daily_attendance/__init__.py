"""每日运势插件主入口（移植自 controllers/fortuneController.js）"""

import time
from datetime import date, timedelta
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as pkg_version
from typing import Optional

from nonebot import get_driver, get_plugin_config, on_regex, require
from nonebot.log import logger
from nonebot.plugin import PluginMetadata, get_plugin_by_module_name

require("nonebot_plugin_apscheduler")

from nonebot_plugin_apscheduler import scheduler  # noqa: E402

from . import data_manager  # noqa: E402
from .config import Config  # noqa: E402
from .data_manager import (  # noqa: E402
    check_and_restore_expired_user,
    cleanup_snapshot_dir,
    file_exists,
    get_all_today_snapshots,
    get_all_user_data,
    get_sign_snapshot,
    get_user_data,
    get_user_data_path,
    move_expired_files,
    save_sign_snapshot,
    save_user_data,
)
from .hitokoto import (  # noqa: E402
    BG_API,
    get_random_quote,
    get_special_date_config,
    load_hitokoto_backup,
)
from .render import generate_image, init_font_config  # noqa: E402
from .utils import (  # noqa: E402
    calculate_level,
    generate_normal_fortune,
    get_almanac,
    get_fortune_description,
    get_next_level_exp,
    get_time_greeting,
)

try:
    __version__ = pkg_version("nonebot-plugin-daily-attendance")
except PackageNotFoundError:
    __version__ = "0.1.0"

__plugin_meta__ = PluginMetadata(
    name="每日运势",
    description="每日运势签到插件：运势生成、等级系统、随机一言、搞怪黄历",
    usage=(
        "#今日运势 / #jrys —— 获取今日运势\n"
        "#运势统计 / #ystj —— 查看个人统计信息\n"
        "#运势数据 / #yssj —— 查询当前群聊今日签到情况\n"
        "#运势总数据 / #yszsj —— 查询总的今日签到情况\n"
        "#运势排行榜 / #ysphb —— 查看全局运势排行榜\n"
        "#一言统计 / #yytj —— 查看备用一言库统计信息\n"
        "#运势帮助 / #ysbz —— 查看帮助"
    ),
    type="application",
    homepage="https://github.com/TonyLiangP2010405/nonebot-plugin-daily-attendance",
    config=Config,
    supported_adapters={"~onebot.v11"},
)

driver = get_driver()
plugin_config = get_plugin_config(Config)
data_manager.init_data_dir(plugin_config.daily_attendance_data_dir)
init_font_config(plugin_config.daily_attendance_font)

from nonebot.adapters.onebot.v11 import (  # noqa: E402
    Bot,
    GroupMessageEvent,
    MessageEvent,
    MessageSegment,
)

# 常量定义
EXP_GAIN_BASE = 100
EXP_GAIN_MAX = 200
CONSECUTIVE_BONUS_RATE = 0.05


@driver.on_startup
async def _register_jobs() -> None:
    """注册每日 00:00 定时任务：清理快照、移动过期文件"""
    scheduler.add_job(
        cleanup_snapshot_dir, "cron", hour=0, minute=0, id="daily_attendance_snapshot_cleanup", replace_existing=True
    )
    scheduler.add_job(
        move_expired_files, "cron", hour=0, minute=1, id="daily_attendance_move_expired", replace_existing=True
    )
    logger.info(f"每日运势插件 v{__version__} 初始化成功~ 支持功能：运势生成、等级系统、随机一言、搞怪黄历")


def calculate_exp_gain(fortune: int, is_consecutive: bool, bonus_exp: int = 0) -> int:
    """计算经验值增益"""
    exp_gain = int(fortune * 1.0) + EXP_GAIN_BASE
    if exp_gain > EXP_GAIN_MAX:
        exp_gain = EXP_GAIN_MAX

    if is_consecutive:
        exp_gain += int(exp_gain * CONSECUTIVE_BONUS_RATE)

    return exp_gain + bonus_exp


def _progress_percent(exp: int, level_exp: int, next_exp: int) -> str:
    """计算等级进度百分比（满级时为 100%）"""
    if next_exp == level_exp:
        return "100.0%"
    percent = (exp - level_exp) / (next_exp - level_exp) * 100
    return f"{min(100, max(0, percent)):.1f}%"


def create_snapshot_data(
    user_data: dict,
    fortune: int,
    fortune_desc: str,
    almanac: dict,
    exp_gain: int,
    quote: dict,
    user_id,
    user_name: str,
) -> dict:
    """创建快照数据"""
    level = calculate_level(user_data["exp"])
    next_exp = get_next_level_exp(user_data["exp"])
    progress_percent = _progress_percent(user_data["exp"], level["exp"], next_exp)

    return {
        "fortune": fortune,
        "fortuneDesc": fortune_desc,
        "level": str(level["level"]),
        "levelName": level["name"],
        "exp": user_data["exp"],
        "nextExp": next_exp,
        "progress": progress_percent,
        "almanac": almanac,
        "date": date.today().strftime("%m/%d"),
        "backgroundUrl": BG_API,
        "expGain": exp_gain,
        "signDays": user_data["signDays"],
        "avatarUrl": f"http://q.qlogo.cn/headimg_dl?dst_uin={user_id}&spec=640&img_type=jpg",
        "user_name": user_name,
        "expToNext": str(next_exp - user_data["exp"]),
        "hitokoto": quote["text"],
        "hitokotoAuthor": quote["author"],
        "almanacGood": almanac["good"],
        "almanacBad": almanac["bad"],
    }


async def generate_fortune_image(snapshot_data: dict, user_id, date_str: str) -> Optional[bytes]:
    """生成运势图片"""
    # 检查是否为特殊日期，从 date_str 参数中提取 MM-DD 格式
    month_day = date_str[5:]  # YYYY-MM-DD -> MM-DD
    is_special = await get_special_date_config(month_day) is not None

    html_data = {**snapshot_data, "greeting": get_time_greeting()}

    return await generate_image(
        html_data, user_id, f"{date_str}_{int(time.time() * 1000)}", is_special
    )


async def get_user_name(bot: Bot, event: MessageEvent, user_id) -> str:
    """获取用户昵称（优先陌生人信息，其次群成员信息）"""
    try:
        stranger_info = await bot.get_stranger_info(user_id=int(user_id))
        if stranger_info and stranger_info.get("nickname"):
            return stranger_info["nickname"]
    except Exception:
        pass
    try:
        if isinstance(event, GroupMessageEvent):
            member_info = await bot.get_group_member_info(
                group_id=event.group_id, user_id=int(user_id)
            )
            if member_info:
                return member_info.get("card") or member_info.get("nickname") or f"用户{user_id}"
    except Exception:
        pass
    return f"用户{user_id}"


def _sender_name(event: MessageEvent) -> str:
    """获取发送者名片或昵称"""
    return event.sender.card or event.sender.nickname or f"用户{event.user_id}"


async def _apply_mantou_affection(snapshot_data: dict, event: MessageEvent) -> dict:
    """按当前好感度改写运势短句；好感插件未加载时保持原样。"""
    if not isinstance(event, GroupMessageEvent):
        return snapshot_data
    if get_plugin_by_module_name("nonebot_plugin_mantou_affection") is None:
        return snapshot_data
    try:
        from nonebot_plugin_mantou_affection import get_affection_response

        response = await get_affection_response(
            "daily_attendance.fortune",
            event.group_id,
            event.user_id,
            seed=date.today().isoformat(),
        )
    except Exception as error:
        logger.debug(f"[daily-attendance] 读取馒头好感度失败: {error}")
        return snapshot_data

    if not response.text:
        return snapshot_data
    return {**snapshot_data, "fortuneDesc": response.text}


# ============ 命令注册 ============

fortune_matcher = on_regex(r"^#?(今日运势|jrys|孑然一身)$", priority=10, block=True)
stats_matcher = on_regex(r"^#?(运势统计|ystj)$", priority=10, block=True)
group_today_matcher = on_regex(r"^#?(运势数据|yssj)$", priority=10, block=True)
all_today_matcher = on_regex(r"^#?(运势总数据|yszsj)$", priority=10, block=True)
ranking_matcher = on_regex(r"^#?(运势排行榜|ysphb)$", priority=10, block=True)
hitokoto_stats_matcher = on_regex(r"^#?(一言统计|yytj)$", priority=10, block=True)
help_matcher = on_regex(r"^#?(运势帮助|ysbz)$", priority=10, block=True)


@fortune_matcher.handle()
async def handle_fortune(bot: Bot, event: MessageEvent):
    """获取今日运势"""
    user_id = event.user_id
    today = date.today().isoformat()
    snapshot = await get_sign_snapshot(user_id, today)
    if snapshot:
        await _send_fortune_view(bot, event)
        return

    # 初始化用户数据
    user_data_path = get_user_data_path(user_id)
    has_user_data = await file_exists(user_data_path)
    if not has_user_data:
        restored_data = await check_and_restore_expired_user(user_id)
        if restored_data:
            user_data = restored_data
            logger.info(f"用户 {user_id} 从过期文件夹中恢复数据并签到")
        else:
            user_data = {"exp": 0, "signDays": 0, "lastSign": None, "consecutiveDays": 0}
            logger.info(f"用户 {user_id} 首次签到")
    else:
        user_data = await get_user_data(user_id)

    # 生成运势数据
    month_day = today[5:]  # MM-DD
    special_config = await get_special_date_config(month_day)
    if special_config and special_config.get("fortune") is not None:
        fortune = special_config["fortune"]
    else:
        fortune = generate_normal_fortune(f"{user_id}_{today}_fortune")
    fortune_desc = get_fortune_description(fortune)
    quote = (special_config or {}).get("hitokoto") or await get_random_quote()
    almanac = (special_config or {}).get("almanac") or get_almanac(user_id, today)
    exp_bonus = (special_config or {}).get("expBonus") or 0

    # 计算经验值增益
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    is_consecutive = user_data.get("lastSign") == yesterday
    exp_gain = calculate_exp_gain(fortune, is_consecutive, exp_bonus)

    # 更新用户数据
    user_data["consecutiveDays"] = user_data.get("consecutiveDays", 0) + 1 if is_consecutive else 1
    user_data["exp"] = user_data.get("exp", 0) + exp_gain
    user_data["signDays"] = user_data.get("signDays", 0) + 1
    user_data["lastSign"] = today

    # 创建快照数据
    snapshot_data = create_snapshot_data(
        user_data, fortune, fortune_desc, almanac, exp_gain, quote, user_id, _sender_name(event)
    )

    # 保存数据
    await save_sign_snapshot(user_id, today, snapshot_data)
    await save_user_data(user_id, user_data)

    # 生成并发送图片
    view_data = await _apply_mantou_affection(snapshot_data, event)
    image = await generate_fortune_image(view_data, user_id, today)
    if image:
        await fortune_matcher.finish(MessageSegment.image(image))
    else:
        await fortune_matcher.finish("图片生成失败，请稍后再试")


async def _send_fortune_view(bot: Bot, event: MessageEvent) -> None:
    """获取运势视图（已签到时重复查看）"""
    user_id = event.user_id
    today = date.today().isoformat()
    snapshot_data = await get_sign_snapshot(user_id, today)
    if not snapshot_data:
        await fortune_matcher.finish("你今天还没有签到，请先签到！")
        return

    # 获取一言（特殊日期优先）
    month_day = today[5:]
    special_config = await get_special_date_config(month_day)
    quote = (special_config or {}).get("hitokoto") or await get_random_quote()
    snapshot_data["hitokoto"] = quote["text"]
    snapshot_data["hitokotoAuthor"] = quote["author"]

    # 生成并发送图片
    view_data = await _apply_mantou_affection(snapshot_data, event)
    image = await generate_fortune_image(view_data, user_id, today)
    if image:
        await fortune_matcher.finish(MessageSegment.image(image))
    else:
        await fortune_matcher.finish("图片生成失败，请稍后再试")


@stats_matcher.handle()
async def handle_stats(bot: Bot, event: MessageEvent):
    """获取个人统计信息"""
    user_id = event.user_id
    user_data = await get_user_data(user_id)
    level = calculate_level(user_data.get("exp", 0))
    next_exp = get_next_level_exp(user_data.get("exp", 0))
    progress = _progress_percent(user_data.get("exp", 0), level["exp"], next_exp)
    stats_text = (
        f"📊 个人统计信息\n\n"
        f"👤 用户：{_sender_name(event)}\n"
        f"🏆 等级：{level['name']} ({level['level']}级)\n"
        f"📈 经验：{user_data.get('exp', 0)}/{next_exp} ({progress})\n"
        f"📅 签到天数：{user_data.get('signDays', 0)}天\n"
        f"🕐 最后签到：{user_data.get('lastSign') or '从未签到'}\n\n"
        f"💡 提示：发送 今日运势 或 jrys 获取今日运势"
    )
    await stats_matcher.finish(stats_text)


@group_today_matcher.handle()
async def handle_group_today_stats(bot: Bot, event: MessageEvent):
    """获取当前群聊今日签到情况"""
    if not isinstance(event, GroupMessageEvent):
        await group_today_matcher.finish("该命令仅在群聊中使用")
        return

    today = date.today().isoformat()
    all_snapshots = await get_all_today_snapshots(today)

    # 获取当前群聊的成员列表并过滤
    group_member_ids = set()
    try:
        member_list = await bot.get_group_member_list(group_id=event.group_id)
        for member in member_list:
            if member.get("user_id"):
                group_member_ids.add(str(member["user_id"]))
    except Exception as error:
        logger.error(f"获取群成员列表失败: {error}")

    group_snapshots = [
        item for item in all_snapshots if str(item["userId"]) in group_member_ids
    ]

    group_info = await _safe_group_name(bot, event)
    date_text = _chinese_date()

    if not group_snapshots:
        await group_today_matcher.finish(
            f"📊 {group_info}今日签到情况\n\n"
            f"📅 日期：{date_text}\n\n"
            f"❌ 今日暂无签到数据\n\n"
            f"💡 提示：发送 今日运势 或 jrys 进行签到"
        )
        return

    # 统计信息（仅本群成员）
    fortunes = [item["snapshot"].get("fortune", 0) for item in group_snapshots]
    avg_fortune = round(sum(fortunes) / len(group_snapshots))

    stats_text = (
        f"📊 {group_info} - 今日签到情况\n"
        f"📅 日期：{date_text}\n"
        f"👥 签到人数：{len(group_snapshots)}人\n"
        f"📈 平均运势：{avg_fortune}分\n"
        f"🔝 最高运势：{max(fortunes)}分\n"
        f"🔻 最低运势：{min(fortunes)}分\n"
        f"\n💡 提示：发送 今日运势 或 jrys 进行签到"
    )
    await group_today_matcher.finish(stats_text)


async def _safe_group_name(bot: Bot, event: GroupMessageEvent) -> str:
    """获取群名称"""
    try:
        group_info = await bot.get_group_info(group_id=event.group_id)
        return group_info.get("group_name") or "本群"
    except Exception:
        return "本群"


def _chinese_date() -> str:
    today = date.today()
    return f"{today.year}年{today.month:02d}月{today.day:02d}日"


@all_today_matcher.handle()
async def handle_all_today_stats(bot: Bot, event: MessageEvent):
    """获取总的今日签到情况（仅统计当日数据）"""
    today = date.today().isoformat()
    snapshots = await get_all_today_snapshots(today)

    if not snapshots:
        await all_today_matcher.finish(
            f"📊 今日总签到数据\n\n"
            f"📅 日期：{_chinese_date()}\n\n"
            f"❌ 今日暂无签到数据\n\n"
            f"💡 提示：发送 今日运势 或 jrys 进行签到"
        )
        return

    # 统计信息（包含经验统计）
    fortunes = [item["snapshot"].get("fortune", 0) for item in snapshots]
    exp_gains = [item["snapshot"].get("expGain", 0) for item in snapshots]
    avg_fortune = round(sum(fortunes) / len(snapshots))
    avg_exp_gain = round(sum(exp_gains) / len(snapshots))

    stats_text = (
        f"📊 今日总签到数据\n"
        f"📅 日期：{_chinese_date()}\n"
        f"━━━━━━━━━━━━━━━━\n"
        f"👥 签到人数：{len(snapshots)}人\n"
        f"📈 平均运势：{avg_fortune}分\n"
        f"🔝 最高运势：{max(fortunes)}分\n"
        f"🔻 最低运势：{min(fortunes)}分\n"
        f"━━━━━━━━━━━━━━━━\n"
        f"💎 平均获得经验：{avg_exp_gain}点\n"
        f"\n💡 提示：发送 今日运势 或 jrys 进行签到"
    )
    await all_today_matcher.finish(stats_text)


@ranking_matcher.handle()
async def handle_ranking(bot: Bot, event: MessageEvent):
    """获取运势排行榜"""
    all_user_data = await get_all_user_data()

    if not all_user_data:
        await ranking_matcher.finish(
            "📊 运势排行榜\n\n❌ 暂无排行榜数据\n\n💡 提示：发送 今日运势 或 jrys 进行签到"
        )
        return

    # 按经验值排序，然后按签到天数排序
    sorted_users = sorted(
        (
            {
                "userId": item["userId"],
                "userData": item["userData"],
                "level": calculate_level(item["userData"].get("exp", 0)),
            }
            for item in all_user_data
        ),
        key=lambda u: (u["userData"].get("exp", 0), u["userData"].get("signDays", 0)),
        reverse=True,
    )

    # 获取当前用户的数据和排名
    current_user_id = str(event.user_id)
    user_rank = -1
    user_data = None
    user_level = None

    for i, user in enumerate(sorted_users):
        if str(user["userId"]) == current_user_id:
            user_rank = i + 1
            user_data = user["userData"]
            user_level = user["level"]
            break

    # 只显示前10名
    top_users = sorted_users[:10]

    ranking_content = "📊 运势排行榜（全局）\n━━━━━━━━━━━━━━━━"

    for i, user in enumerate(top_users):
        rank = i + 1
        rank_icon = {1: "🥇", 2: "🥈", 3: "🥉"}.get(rank, f"{rank}.")
        u_data = user["userData"]
        level = user["level"]

        user_name = await get_user_name(bot, event, user["userId"])

        consecutive = u_data.get("consecutiveDays", 0)
        consecutive_text = f" | 连续{consecutive}天" if consecutive > 1 else ""
        ranking_content += f"\n{rank_icon} {user_name}\n"
        ranking_content += (
            f"   {level['name']} ({level['level']}级) | "
            f"{u_data.get('exp', 0)}经验 | {u_data.get('signDays', 0)}天{consecutive_text}"
        )

    # 显示个人排名（如果不在前10名中）
    if user_rank > 10:
        ranking_content += "\n━━━━━━━━━━━━━━━━"
        ranking_content += "\n📌 我的排名"

        user_name = _sender_name(event)
        consecutive = (user_data or {}).get("consecutiveDays", 0)
        consecutive_text = f" | 连续{consecutive}天" if consecutive > 1 else ""
        ranking_content += f"\n第{user_rank}名 {user_name}"
        ranking_content += (
            f"\n{(user_level or {}).get('name', '未知')} ({(user_level or {}).get('level', 0)}级) | "
            f"{(user_data or {}).get('exp', 0)}经验 | {(user_data or {}).get('signDays', 0)}天{consecutive_text}"
        )

    ranking_content += "\n━━━━━━━━━━━━━━━━"
    ranking_content += "\n💡 提示：发送 今日运势 或 jrys 进行签到"

    # 群聊中尝试发送合并转发消息，失败则回退为普通文本
    if isinstance(event, GroupMessageEvent):
        try:
            node = {
                "type": "node",
                "data": {
                    "name": "运势排行榜",
                    "uin": str(event.self_id),
                    "content": ranking_content,
                },
            }
            await bot.send_group_forward_msg(group_id=event.group_id, messages=[node])
            await ranking_matcher.finish()
        except Exception as error:
            logger.error(f"发送合并转发消息失败，回退为普通文本: {error}")

    await ranking_matcher.finish(ranking_content)


@hitokoto_stats_matcher.handle()
async def handle_hitokoto_stats(bot: Bot, event: MessageEvent):
    """获取一言统计信息"""
    try:
        backup_list = await load_hitokoto_backup()
        count = len(backup_list)

        stats_text = (
            "📊 一言统计信息\n"
            "━━━━━━━━━━━━━━━━\n"
            f"📝 备用一言库总数：{count} 条\n"
            "━━━━━━━━━━━━━━━━\n"
            "💡 提示：发送 #今日运势 或 #jrys 进行签到"
        )
        await hitokoto_stats_matcher.finish(stats_text)
    except Exception as error:
        logger.error(f"获取一言统计失败: {error}")
        await hitokoto_stats_matcher.finish("❌ 获取一言统计信息失败，请稍后再试")


@help_matcher.handle()
async def handle_help(bot: Bot, event: MessageEvent):
    """获取帮助信息"""
    help_text = """━━━━━
【每日运势插件帮助】
━━━━━

【基础功能】
#今日运势 / #jrys / #孑然一身
  获取今日运势和签到

#运势统计 / #ystj
  查看个人统计信息

#运势数据 / #yssj
  查询当前群聊今日签到情况

#运势总数据 / #yszsj
  查询总的今日签到情况（仅当日数据）

#运势排行榜 / #ysphb
  查看全局运势排行榜

#运势帮助 / #ysbz
  查看本帮助

#一言统计 / #yytj
  查看备用一言库统计信息"""

    await help_matcher.finish(help_text)
