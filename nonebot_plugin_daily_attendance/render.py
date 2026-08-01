"""图片渲染调度模块（Skia 绘图已隔离到 render_worker 子进程）。

本模块只负责：下载背景图/头像（httpx）+ 唤起渲染子进程。
主进程不 import skia/PIL——skia-python 的原生代码在 bot 主进程
多原生库共存环境下有崩溃前科（drawImageRect 野指针，堆被踩后的受害者），
绘图全部交给一次性的 render_worker 子进程执行：子进程即使原生崩溃，
主进程也只是拿到"图片生成失败"，bot 本体不受影响。

布局说明见 render_worker.py。
"""

import asyncio
import base64
import json
import subprocess
import sys
from contextlib import suppress
from pathlib import Path
from typing import Optional

import httpx
from nonebot.log import logger

HTTP_TIMEOUT = 10
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

# 渲染子进程超时（秒）：含解释器启动 + skia 导入 + 绘图，正常应在数秒内完成
WORKER_TIMEOUT = 60

_WORKER_PATH = Path(__file__).resolve().parent / "render_worker.py"

_http_client: Optional[httpx.AsyncClient] = None

# 字体配置（由 __init__.py 根据配置初始化，随载荷传给 worker）
_font_config = ""


def init_font_config(font_config: str) -> None:
    global _font_config
    _font_config = font_config or ""


async def _client() -> httpx.AsyncClient:
    global _http_client
    if _http_client is None or _http_client.is_closed:
        _http_client = httpx.AsyncClient(
            timeout=HTTP_TIMEOUT,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
        )
    return _http_client


async def _download_image(url: str) -> Optional[bytes]:
    if not url:
        return None
    try:
        client = await _client()
        resp = await client.get(url)
        if resp.status_code == 200 and resp.content:
            return resp.content
    except Exception as error:
        logger.warning(f"[daily-attendance] 下载图片失败 {url[:60]}: {error}")
    return None


def _run_worker(payload: dict, tag: str) -> Optional[bytes]:
    """同步唤起渲染子进程，返回 PNG 字节；失败（含原生崩溃）返回 None。

    用 subprocess.run 而不是 asyncio 子进程 API，是为了不依赖事件循环策略
    （Windows 的 SelectorEventLoop 不支持 asyncio 子进程）。
    """
    try:
        proc = subprocess.run(
            [sys.executable, str(_WORKER_PATH)],
            input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            capture_output=True,
            timeout=WORKER_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        logger.error(f"[imageService] 渲染子进程超时({WORKER_TIMEOUT}s)已终止({tag})")
        return None
    except Exception as error:
        logger.error(f"[imageService] 启动渲染子进程失败({tag}): {error}")
        return None

    if proc.returncode != 0:
        stderr = proc.stderr.decode("utf-8", "ignore")[-500:] if proc.stderr else ""
        logger.error(
            f"[imageService] 渲染子进程异常退出({tag}), code={proc.returncode}: {stderr}"
        )
        return None
    return proc.stdout or None


async def generate_image(
    data: dict, user_id, tag: str, is_special: bool = False
) -> Optional[bytes]:
    """生成运势图片，失败返回 None

    :param data: 快照数据（含 greeting 等模板字段）
    :param user_id: 用户ID（用于日志）
    :param tag: 标识（用于日志）
    :param is_special: 是否特殊日期（只绘制“宜”板块）
    """
    try:
        bg_bytes, avatar_bytes = None, None
        with suppress(Exception):
            bg_bytes = await _download_image(str(data.get("backgroundUrl", "")))
        with suppress(Exception):
            avatar_bytes = await _download_image(str(data.get("avatarUrl", "")))

        payload = {
            "data": data,
            "is_special": is_special,
            "font_config": _font_config,
            "bg": base64.b64encode(bg_bytes).decode("ascii") if bg_bytes else None,
            "avatar": base64.b64encode(avatar_bytes).decode("ascii") if avatar_bytes else None,
        }
        return await asyncio.to_thread(_run_worker, payload, f"{user_id}/{tag}")
    except Exception as error:
        logger.error(f"[imageService] 生成图片时出错({user_id}/{tag}): {error}")
        return None
