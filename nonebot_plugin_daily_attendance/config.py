"""插件配置"""

from pydantic import BaseModel

from .paths import DATA_DIR


class Config(BaseModel):
    """每日运势插件配置，全部有默认值，零配置可用"""

    daily_attendance_data_dir: str = str(DATA_DIR)
    """用户数据存储目录（包含 user_signs / snapshot / expired / hitokotoBackup.json）"""

    daily_attendance_font: str = ""
    """绘图字体，可填字体文件路径，多个用分号分隔；留空则自动搜索系统中文字体"""
