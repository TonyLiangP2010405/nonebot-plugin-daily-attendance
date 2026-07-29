"""路径管理（移植自 core/path.js）"""

from pathlib import Path

# 插件根目录
PLUGIN_ROOT = Path(__file__).resolve().parent

# 配置目录
CONFIG_DIR = PLUGIN_ROOT / "config_data"

# 数据目录（默认值，可在 .env 中通过 daily_attendance_data_dir 覆盖）
DATA_DIR = PLUGIN_ROOT / "data"

# 配置文件
APIS_CONFIG = CONFIG_DIR / "apis.json"
SPECIAL_DATES_CONFIG = CONFIG_DIR / "specialDates.json"
