"""让测试找到 toolbox 文件夹里的代码，每个测试先导入它。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "toolbox"))
