import nonebot


def test_plugin_load():
    # conftest.py 中已完成 nonebot.init() 与插件加载
    plugin = nonebot.get_plugin("nonebot_plugin_daily_attendance")
    assert plugin is not None
    assert plugin.metadata is not None
    assert plugin.metadata.name == "每日运势"
