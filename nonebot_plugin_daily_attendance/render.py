"""图片生成服务（移植自 services/imageService.js，puppeteer 替换为 nonebot-plugin-htmlrender）"""

import asyncio
from pathlib import Path
from typing import Optional

from nonebot.log import logger

from .paths import ATTENDANCE_SPECIAL_TEMPLATE, ATTENDANCE_TEMPLATE


def render_template(template_path: Path, data: dict) -> str:
    """使用 {{key}} 占位符填充 HTML 模板"""
    html = template_path.read_text(encoding="utf-8")
    for key, value in data.items():
        html = html.replace("{{" + key + "}}", str(value))
    return html


async def generate_image(html: str, user_id, tag: str) -> Optional[bytes]:
    """生成图片，失败返回 None

    :param html: HTML 内容
    :param user_id: 用户ID（用于日志）
    :param tag: 标识（用于日志）
    """
    try:
        from nonebot_plugin_htmlrender import html_to_pic

        return await html_to_pic(
            html=html,
            viewport={"width": 600, "height": 800},
            type="png",
        )
    except Exception as error:
        logger.error(f"[imageService] 生成图片时出错({user_id}/{tag}): {error}")
        return None


async def cleanup_dir(dir_path: Path, ext: str) -> None:
    """清理指定目录中的文件"""

    def _cleanup() -> None:
        dir_path.mkdir(parents=True, exist_ok=True)
        for file in dir_path.iterdir():
            if file.name.endswith(ext):
                try:
                    file.unlink()
                    logger.info(f"清理文件: {file}")
                except Exception as error:
                    logger.error(f"删除文件失败: {file} {error}")

    await asyncio.to_thread(_cleanup)


__all__ = [
    "ATTENDANCE_SPECIAL_TEMPLATE",
    "ATTENDANCE_TEMPLATE",
    "cleanup_dir",
    "generate_image",
    "render_template",
]
