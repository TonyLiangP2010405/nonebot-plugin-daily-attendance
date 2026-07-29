"""Skia 渲染冒烟测试（不依赖网络，背景图与头像走占位路径）"""

from nonebot_plugin_daily_attendance.render import _draw_card

SAMPLE_DATA = {
    "fortune": 63,
    "fortuneDesc": "抽卡保底必歪",
    "level": "3",
    "levelName": "冒险家",
    "exp": 1500,
    "nextExp": 2000,
    "progress": "0.0%",
    "date": "01/01",
    "expGain": 163,
    "signDays": 10,
    "user_name": "测试用户",
    "hitokoto": "这是一句一言",
    "hitokotoAuthor": "QingYingX",
    "almanacGood": "背单词——过目不忘，今日词汇量+10086",
    "almanacBad": "赶DDL——死线前一秒极限提交",
    "greeting": "早上好，愿你今日诸事顺遂",
}


def test_draw_card_normal():
    png = _draw_card(SAMPLE_DATA, None, None, is_special=False)
    assert png[:4] == b"\x89PNG"
    assert len(png) > 10_000


def test_draw_card_special():
    png = _draw_card(SAMPLE_DATA, None, None, is_special=True)
    assert png[:4] == b"\x89PNG"
    assert len(png) > 10_000


def test_draw_card_long_text_truncation():
    data = {
        **SAMPLE_DATA,
        "user_name": "这是一个超级超级长的用户昵称需要被截断处理才行",
        "hitokoto": "这是一条特别特别长的一言内容，" * 20,
        "almanacGood": "超长事项——" + "很长的描述" * 30,
    }
    png = _draw_card(data, None, None, is_special=False)
    assert png[:4] == b"\x89PNG"
