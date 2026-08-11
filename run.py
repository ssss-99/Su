#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
债权分析报告 — 顶层入口脚本。

简化调用方式，无需使用 `python -m` 即可运行。

用法:
    python run.py --company "华为技术有限公司"
    python run.py --company "XX公司" --sources qcc
    python run.py --setup-profile qcc
"""

import sys
import os

# 确保项目根目录在 sys.path 中
project_root = os.path.dirname(os.path.abspath(__file__))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

# 直接导入并运行
from scripts.orchestrator import main

if __name__ == "__main__":
    main()
