"""运势卡片渲染worker（独立子进程运行，也可作为包内模块导入）。

主进程通过 `python render_worker.py` 启动本模块：从 stdin 读取 JSON 载荷
（{"data": 快照数据, "is_special": bool, "font_config": str,
  "bg": base64 或 null, "avatar": base64 或 null}），
绘制完成后将 PNG 字节写入 stdout，退出码 0；任何异常打印 traceback 到 stderr 并以 1 退出。

设计目的：skia-python 的原生代码在多原生库共存的 bot 主进程中有崩溃前科
（drawImageRect 野指针），把全部 skia/PIL 绘图隔离到一次性子进程后，
即使原生崩溃也只损失一张图片，bot 主进程不受影响。
注意：本文件必须可直接以脚本路径执行，不得使用相对导入，也不得导入包 __init__。

整体布局复刻原 HTML 模板 attendance.html（600x800）：
顶部背景图 + 问候卡（头像/问候语/昵称/日期）+ 一言 + 等级进度条
+ 运势卡片（四叶草/运势值/描述/经验）+ 宜忌事项。
特殊日期使用 attendance_special.html 的布局：只绘制"宜"板块。
"""

import base64
import io
import json
import os
import sys
import traceback
from typing import Optional

import skia

# ==================== 布局常量（对应 attendance.html 的 CSS） ====================
WIDTH = 600
HEIGHT = 800

BG_H = 309  # 背景图高度

CARD_X, CARD_Y, CARD_W, CARD_H, CARD_R = 25, 180, 550, 160, 20  # 问候卡
AVATAR_SIZE, AVATAR_R = 120, 16  # 头像

QUOTE_Y = 360  # 一言
PROGRESS_Y = 435  # 等级进度
COIN_X, COIN_Y, COIN_W, COIN_H, COIN_R = 25, 515, 550, 110, 25  # 运势卡
ACT_Y = 635  # 宜忌事项
ACT_GAP = 20

COLOR_BAR_BG = "#D8D8D8"
COLOR_BAR_FILL = "#66C990"
COLOR_COIN_BG = "#E6F5EF"
COLOR_DIVIDER = "#AEB2B0"
COLOR_GOOD = "#E77E74"
COLOR_BAD = "#525252"
COLOR_SUB = "#929292"
COLOR_QUOTE_SOURCE = "#666666"
COLOR_BLACK = "#000000"

_TYPEFACES: dict[str, "skia.Typeface"] = {}

# 字体配置（由 init_font_config 或 stdin 载荷初始化）
_font_config = ""


def _log(message: str) -> None:
    """worker 日志，一律写 stderr（stdout 只留给 PNG 输出）"""
    print(f"[daily-attendance-worker] {message}", file=sys.stderr)


def init_font_config(font_config: str) -> None:
    global _font_config
    _font_config = font_config or ""


def _color(hex_color: str) -> int:
    hex_color = (hex_color or "#000000").strip().lstrip("#")
    if len(hex_color) == 8:
        return skia.ColorSetARGB(
            int(hex_color[0:2], 16),
            int(hex_color[2:4], 16),
            int(hex_color[4:6], 16),
            int(hex_color[6:8], 16),
        )
    return skia.ColorSetARGB(
        255, int(hex_color[0:2], 16), int(hex_color[2:4], 16), int(hex_color[4:6], 16)
    )


def _find_font() -> "skia.Typeface":
    cache_key = _font_config or "__default__"
    if cache_key in _TYPEFACES:
        return _TYPEFACES[cache_key]

    configured = [x.strip() for x in _font_config.split(";") if x.strip()]
    candidates = configured + [
        # Windows
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "C:/Windows/Fonts/simsun.ttc",
        # Linux
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        # macOS
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
    ]
    for path in candidates:
        try:
            if os.path.exists(path):
                tf = skia.Typeface.MakeFromFile(path, 0)
                if tf:
                    _TYPEFACES[cache_key] = tf
                    _log(f"加载绘图字体: {os.path.basename(path)}")
                    return tf
        except Exception:
            continue

    for family in (
        "Microsoft YaHei",
        "Noto Sans CJK SC",
        "PingFang SC",
        "WenQuanYi Micro Hei",
        "SimHei",
        "sans-serif",
    ):
        try:
            tf = skia.FontMgr().matchFamilyStyle(family, skia.FontStyle.Normal())
            if tf:
                _TYPEFACES[cache_key] = tf
                return tf
        except Exception:
            continue

    _log("未找到中文字体，使用 Skia 默认字体")
    tf = skia.Typeface(None)
    _TYPEFACES[cache_key] = tf
    return tf


def _font(size: float) -> "skia.Font":
    return skia.Font(_find_font(), float(size))


def _measure(text: str, font: "skia.Font") -> float:
    if not text:
        return 0.0
    return font.measureText(text, skia.TextEncoding.kUTF8)


def _baseline_for_rect(y: float, height: float, font: "skia.Font") -> float:
    metrics = font.getMetrics()
    text_h = metrics.fDescent - metrics.fAscent
    return y + (height - text_h) / 2 - metrics.fAscent


def _truncate(text: str, font: "skia.Font", max_width: float) -> str:
    """超出宽度时截断并追加省略号"""
    text = str(text or "")
    if _measure(text, font) <= max_width:
        return text
    ellipsis = "…"
    while text and _measure(text + ellipsis, font) > max_width:
        text = text[:-1]
    return text + ellipsis


def _draw_text(
    canvas: "skia.Canvas",
    text: str,
    x: float,
    baseline: float,
    size: float,
    color: int,
    max_width: Optional[float] = None,
) -> None:
    font = _font(size)
    if max_width is not None:
        text = _truncate(text, font, max_width)
    canvas.drawString(text, x, baseline, font, skia.Paint(AntiAlias=True, Color=color))


def _draw_text_right(
    canvas: "skia.Canvas",
    text: str,
    right_x: float,
    baseline: float,
    size: float,
    color: int,
    max_width: Optional[float] = None,
) -> None:
    font = _font(size)
    if max_width is not None:
        text = _truncate(text, font, max_width)
    canvas.drawString(
        text, right_x - _measure(text, font), baseline, font, skia.Paint(AntiAlias=True, Color=color)
    )


def _draw_text_center(
    canvas: "skia.Canvas",
    text: str,
    center_x: float,
    baseline: float,
    size: float,
    color: int,
    max_width: Optional[float] = None,
) -> None:
    font = _font(size)
    if max_width is not None:
        text = _truncate(text, font, max_width)
    canvas.drawString(
        text,
        center_x - _measure(text, font) / 2,
        baseline,
        font,
        skia.Paint(AntiAlias=True, Color=color),
    )


def _process_image(
    data: bytes, width: int, height: int, radius: int = 0
) -> "Optional[skia.Image]":
    """用 Pillow 做 cover 裁剪与圆角（避开 skia-python 的 BGRA 采样问题）"""
    try:
        from PIL import Image as PILImage
        from PIL import ImageDraw

        pil = PILImage.open(io.BytesIO(data)).convert("RGBA")
        scale = max(width / pil.width, height / pil.height)
        scaled_w = max(1, int(pil.width * scale))
        scaled_h = max(1, int(pil.height * scale))
        pil = pil.resize((scaled_w, scaled_h), PILImage.Resampling.LANCZOS)
        left = max(0, (scaled_w - width) // 2)
        top = max(0, (scaled_h - height) // 2)
        pil = pil.crop((left, top, left + width, top + height))
        if radius > 0:
            mask = PILImage.new("L", pil.size, 0)
            draw = ImageDraw.Draw(mask)
            draw.rounded_rectangle((0, 0, pil.size[0], pil.size[1]), radius=radius, fill=255)
            bg = PILImage.new("RGBA", pil.size, (255, 255, 255, 255))
            bg.paste(pil, (0, 0), mask)
            pil = bg
        pil = pil.convert("RGB")
        buf = io.BytesIO()
        pil.save(buf, format="PNG")
        # MakeFromEncoded 零拷贝只存指针，必须用 MakeWithCopy 让 skia 持有数据副本，
        # 否则临时字节对象被 GC 后 skia 内部即成悬垂指针（drawImageRect 野指针崩溃根因）
        return skia.Image.MakeFromEncoded(skia.Data.MakeWithCopy(buf.getvalue()))
    except Exception as error:
        _log(f"图片预处理失败: {error}")
        return None


def _draw_clover(canvas: "skia.Canvas", center_x: float, center_y: float) -> None:
    """绘制四叶草图标（对应原模板的 SVG clover-icon）"""
    paint = skia.Paint(AntiAlias=True, Color=_color(COLOR_BAR_FILL))
    radius = 15.0
    offset = 13.0
    for dx, dy in ((0, -offset), (0, offset), (-offset, 0), (offset, 0)):
        canvas.drawCircle(center_x + dx, center_y + dy, radius, paint)
    # 茎
    stem = skia.Paint(AntiAlias=True, Color=_color(COLOR_BAR_FILL))
    stem.setStrokeWidth(4.0)
    canvas.drawLine(center_x, center_y + offset, center_x - 4, center_y + offset + 16, stem)


def _draw_activity_group(
    canvas: "skia.Canvas",
    y: float,
    indicator: str,
    indicator_bg: str,
    main_text: str,
    sub_text: str,
) -> float:
    """绘制一组宜忌事项，返回该组底部 y 坐标"""
    # 圆形指示器
    circle_paint = skia.Paint(AntiAlias=True, Color=_color(indicator_bg))
    canvas.drawCircle(CARD_X + 20, y + 20, 20, circle_paint)
    font = _font(25)
    # “忌”为深色底，使用白色文字保证可读
    text_color = skia.ColorWHITE if indicator_bg == COLOR_BAD else _color(COLOR_BLACK)
    canvas.drawString(
        indicator,
        CARD_X + 20 - _measure(indicator, font) / 2,
        _baseline_for_rect(y, 40, font),
        font,
        skia.Paint(AntiAlias=True, Color=text_color),
    )
    # 文本
    text_x = CARD_X + 40 + 10
    _draw_text(canvas, main_text, text_x, y + 30, 25, _color(COLOR_BLACK), max_width=WIDTH - text_x - 25)
    _draw_text(canvas, sub_text, text_x, y + 62, 25, _color(COLOR_BLACK), max_width=WIDTH - text_x - 25)
    return y + 70


def _draw_card(
    data: dict,
    bg_bytes: Optional[bytes],
    avatar_bytes: Optional[bytes],
    is_special: bool = False,
) -> bytes:
    """同步绘制运势卡片，返回 PNG 字节"""
    surface = skia.Surface(WIDTH, HEIGHT)
    canvas = surface.getCanvas()

    # 白色画布底色
    canvas.drawRect(
        skia.Rect.MakeWH(WIDTH, HEIGHT), skia.Paint(AntiAlias=True, Color=skia.ColorWHITE)
    )

    # ---- 背景图（600x309 cover），失败时绘制柔和渐变 ----
    if bg_bytes:
        bg_img = _process_image(bg_bytes, WIDTH, BG_H)
        if bg_img:
            canvas.drawImageRect(
                bg_img,
                skia.Rect.MakeWH(WIDTH, BG_H),
                skia.SamplingOptions(),
                skia.Paint(AntiAlias=True),
            )
        else:
            bg_bytes = None
    if not bg_bytes:
        gradient = skia.GradientShader.MakeLinear(
            [(0, 0), (WIDTH, BG_H)],
            [_color("#B2F1D4"), _color("#AEE2F7")],
            None,
            skia.TileMode.kClamp,
        )
        paint = skia.Paint(AntiAlias=True)
        paint.setShader(gradient)
        canvas.drawRect(skia.Rect.MakeWH(WIDTH, BG_H), paint)

    # ---- 问候卡 ----
    card_rect = skia.RRect.MakeRectXY(
        skia.Rect.MakeXYWH(CARD_X, CARD_Y, CARD_W, CARD_H), CARD_R, CARD_R
    )
    canvas.drawRRect(
        card_rect, skia.Paint(AntiAlias=True, Color=_color("#26D9D9D9"))
    )

    # 头像
    avatar_x, avatar_y = CARD_X + 20, CARD_Y + 20
    avatar_rect = skia.RRect.MakeRectXY(
        skia.Rect.MakeXYWH(avatar_x, avatar_y, AVATAR_SIZE, AVATAR_SIZE),
        AVATAR_R,
        AVATAR_R,
    )
    avatar_img = (
        _process_image(avatar_bytes, AVATAR_SIZE, AVATAR_SIZE, AVATAR_R) if avatar_bytes else None
    )
    if avatar_img:
        canvas.save()
        canvas.clipRRect(avatar_rect, skia.ClipOp.kIntersect, True)
        canvas.drawImageRect(
            avatar_img,
            skia.Rect.MakeXYWH(avatar_x, avatar_y, AVATAR_SIZE, AVATAR_SIZE),
            skia.SamplingOptions(),
            skia.Paint(AntiAlias=True),
        )
        canvas.restore()
    else:
        canvas.drawRRect(
            avatar_rect, skia.Paint(AntiAlias=True, Color=_color("#E6E6E6"))
        )

    # 问候语 / 昵称 / 日期
    text_x = avatar_x + AVATAR_SIZE + 15
    text_max_w = CARD_X + CARD_W - 20 - text_x
    _draw_text(
        canvas,
        str(data.get("greeting", "你好")),
        text_x,
        CARD_Y + 20 + 38,
        32,
        _color(COLOR_BLACK),
        max_width=text_max_w,
    )
    _draw_text(
        canvas,
        str(data.get("user_name", "")),
        text_x,
        CARD_Y + 20 + 38 + 40,
        24,
        _color(COLOR_BLACK),
        max_width=text_max_w,
    )
    _draw_text_right(
        canvas,
        str(data.get("date", "")),
        CARD_X + CARD_W - 20,
        CARD_Y + CARD_H - 18,
        18,
        _color(COLOR_BLACK),
    )

    # ---- 一言 ----
    _draw_text_center(
        canvas,
        f"「{data.get('hitokoto', '')}」",
        WIDTH / 2,
        QUOTE_Y + 25,
        18,
        _color(COLOR_BLACK),
        max_width=CARD_W,
    )
    _draw_text_right(
        canvas,
        f"-「{data.get('hitokotoAuthor', '')}」",
        CARD_X + CARD_W,
        QUOTE_Y + 50,
        18,
        _color(COLOR_QUOTE_SOURCE),
        max_width=CARD_W,
    )

    # ---- 等级进度 ----
    _draw_text(
        canvas,
        f"Lv.{data.get('level', '0')} {data.get('levelName', '')}",
        CARD_X,
        PROGRESS_Y + 35,
        35,
        _color(COLOR_BLACK),
        max_width=330,
    )
    _draw_text_right(
        canvas,
        f"{data.get('exp', 0)} / {data.get('nextExp', 0)}",
        CARD_X + CARD_W,
        PROGRESS_Y + 33,
        25,
        _color(COLOR_SUB),
    )
    bar_y = PROGRESS_Y + 50
    bar_rect = skia.RRect.MakeRectXY(
        skia.Rect.MakeXYWH(CARD_X, bar_y, CARD_W, 18), 9, 9
    )
    canvas.drawRRect(bar_rect, skia.Paint(AntiAlias=True, Color=_color(COLOR_BAR_BG)))
    try:
        percent = float(str(data.get("progress", "0")).rstrip("%")) / 100.0
    except (TypeError, ValueError):
        percent = 0.0
    percent = min(1.0, max(0.0, percent))
    if percent > 0:
        canvas.save()
        canvas.clipRRect(bar_rect, skia.ClipOp.kIntersect, True)
        canvas.drawRect(
            skia.Rect.MakeXYWH(CARD_X, bar_y, CARD_W * percent, 18),
            skia.Paint(AntiAlias=True, Color=_color(COLOR_BAR_FILL)),
        )
        canvas.restore()

    # ---- 运势卡 ----
    coin_rect = skia.RRect.MakeRectXY(
        skia.Rect.MakeXYWH(COIN_X, COIN_Y, COIN_W, COIN_H), COIN_R, COIN_R
    )
    canvas.drawRRect(coin_rect, skia.Paint(AntiAlias=True, Color=_color(COLOR_COIN_BG)))

    # 四叶草图标
    _draw_clover(canvas, COIN_X + 25 + 27, COIN_Y + COIN_H / 2 - 5)

    # 运势值
    _draw_text(
        canvas,
        str(data.get("fortune", 0)),
        COIN_X + 25 + 55 + 15,
        _baseline_for_rect(COIN_Y, COIN_H, _font(60)),
        60,
        _color(COLOR_BLACK),
        max_width=110,
    )

    # 分隔线
    divider_x = COIN_X + 25 + 55 + 15 + 120 + 20
    canvas.drawRRect(
        skia.RRect.MakeRectXY(
            skia.Rect.MakeXYWH(divider_x, COIN_Y + (COIN_H - 70) / 2, 5, 70), 2.5, 2.5
        ),
        skia.Paint(AntiAlias=True, Color=_color(COLOR_DIVIDER)),
    )

    # 运势描述 / 经验
    exp_x = divider_x + 20
    _draw_text(
        canvas,
        str(data.get("fortuneDesc", "")),
        exp_x,
        COIN_Y + 47,
        25,
        _color(COLOR_BLACK),
        max_width=COIN_X + COIN_W - exp_x - 15,
    )
    _draw_text(
        canvas,
        f"Exp+ {data.get('expGain', 0)}",
        exp_x,
        COIN_Y + 47 + 35,
        25,
        _color(COLOR_BLACK),
        max_width=COIN_X + COIN_W - exp_x - 15,
    )

    # ---- 宜忌事项（特殊日期只绘制“宜”） ----
    bottom = _draw_activity_group(
        canvas,
        ACT_Y,
        "宜",
        COLOR_GOOD,
        str(data.get("almanacGood", "")),
        "今天适合做这件事",
    )
    if not is_special:
        _draw_activity_group(
            canvas,
            bottom + ACT_GAP,
            "忌",
            COLOR_BAD,
            str(data.get("almanacBad", "")),
            "今天最好不要做这件事",
        )

    image = surface.makeImageSnapshot()
    encoded = image.encodeToData(skia.EncodedImageFormat.kPNG, 100) or image.encodeToData()
    return bytes(encoded)


def main() -> int:
    """worker 入口：stdin 读 JSON 载荷，stdout 写 PNG 字节"""
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        init_font_config(payload.get("font_config") or "")
        bg_b64 = payload.get("bg")
        avatar_b64 = payload.get("avatar")
        bg_bytes = base64.b64decode(bg_b64) if bg_b64 else None
        avatar_bytes = base64.b64decode(avatar_b64) if avatar_b64 else None
        png = _draw_card(
            payload.get("data") or {},
            bg_bytes,
            avatar_bytes,
            bool(payload.get("is_special")),
        )
        sys.stdout.buffer.write(png)
        sys.stdout.buffer.flush()
        return 0
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
