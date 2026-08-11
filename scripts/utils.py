# -*- coding: utf-8 -*-
"""
共享工具函数：金额解析、案号标准化、公司名标准化、日志等。
"""

import re
import asyncio
import random
import logging
from pathlib import Path
from datetime import datetime
from typing import Optional

# ── 模块级 logger ──────────────────────────────────────────

logger = logging.getLogger("debt_analysis")

# ── 日志配置 ──────────────────────────────────────────────

def setup_logging(log_level: str = "INFO", log_dir: str = "logs") -> logging.Logger:
    """配置结构化日志，同时输出到文件和控制台。"""
    Path(log_dir).mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = Path(log_dir) / f"debt_analysis_{timestamp}.log"

    logger = logging.getLogger("debt_analysis")
    logger.setLevel(getattr(logging, log_level.upper(), logging.INFO))

    # 文件 handler
    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    ))
    logger.addHandler(fh)

    # 控制台 handler
    ch = logging.StreamHandler()
    ch.setLevel(logging.INFO)
    ch.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))
    logger.addHandler(ch)

    return logger


# ── 公司名标准化 ──────────────────────────────────────────

def normalize_company_name(name: str) -> str:
    """标准化公司名称：去除空格、统一括号格式。"""
    if not name:
        return ""
    name = name.strip()
    # 统一全角/半角括号
    name = name.replace("（", "(").replace("）", ")")
    # 去除多余空格
    name = re.sub(r"\s+", "", name)
    return name


# ── 金额解析 ──────────────────────────────────────────────

def parse_amount_wan(text: str) -> Optional[float]:
    """
    将中文金额文本解析为「万元」单位的浮点数。
    支持格式：
      - "500万元" → 500.0
      - "5,000,000元" → 500.0
      - "5000000" → 500.0
      - "500万" → 500.0
    """
    if not text:
        return None

    text = text.strip().replace(",", "").replace("，", "")

    # 尝试匹配 "X万元" 或 "X万"
    m = re.search(r"([\d.]+)\s*万\s*(元)?", text)
    if m:
        return float(m.group(1))

    # 尝试匹配纯数字（元）
    m = re.search(r"([\d.]+)\s*元?", text)
    if m:
        yuan = float(m.group(1))
        # 如果数字很大（> 100000），可能已经是万元单位
        if yuan > 100000:
            return yuan  # 假设已经是万元
        return yuan / 10000.0

    return None


def format_amount_wan(amount: Optional[float]) -> str:
    """格式化金额为万元文本。"""
    if amount is None:
        return "未知"
    if amount >= 10000:
        yi = amount / 10000
        return f"{yi:.2f}亿元"
    return f"{amount:.2f}万元"


# ── 案号标准化 ────────────────────────────────────────────

CASE_NUMBER_PATTERN = re.compile(
    r"\((\d{4})\)\s*([一-龥0-9]+?)\s*([一-龥]+?)(\d+)号"
)

def normalize_case_number(case_no: str) -> str:
    """标准化案号格式: (YYYY)XXXX民初XXXX号"""
    if not case_no:
        return ""
    case_no = case_no.strip()
    # 统一括号
    case_no = case_no.replace("（", "(").replace("）", ")")
    # 去除多余空格
    case_no = re.sub(r"\s+", "", case_no)
    return case_no


def parse_case_number(case_no: str) -> Optional[dict]:
    """解析案号，提取年份、法院代号、案件类型、序号。"""
    normalized = normalize_case_number(case_no)
    m = CASE_NUMBER_PATTERN.search(normalized)
    if m:
        return {
            "year": m.group(1),
            "court_code": m.group(2),
            "case_type": m.group(3),
            "serial": m.group(4),
            "full": normalized,
        }
    return {"full": normalized}


# ── 随机延迟 ──────────────────────────────────────────────

async def human_delay(min_s: float = 0.5, max_s: float = 3.0):
    """模拟人类操作的随机延迟。"""
    delay = random.uniform(min_s, max_s)
    await asyncio.sleep(delay)


def human_delay_sync(min_s: float = 0.5, max_s: float = 3.0):
    """同步版本的随机延迟。"""
    delay = random.uniform(min_s, max_s)
    import time
    time.sleep(delay)


# ── 安全提取 ──────────────────────────────────────────────

async def safe_extract_text(page, selector: str, timeout: float = 10.0) -> Optional[str]:
    """安全提取元素文本，超时返回 None。"""
    try:
        element = await page.wait_for_selector(selector, timeout=timeout * 1000)
        if element:
            return await element.inner_text()
        return None
    except Exception:
        return None


async def safe_extract_all_texts(page, selector: str, timeout: float = 10.0) -> list[str]:
    """安全提取所有匹配元素的文本列表。"""
    try:
        await page.wait_for_selector(selector, timeout=timeout * 1000)
        elements = await page.query_selector_all(selector)
        texts = []
        for el in elements:
            try:
                t = await el.inner_text()
                texts.append(t.strip())
            except Exception:
                continue
        return texts
    except Exception:
        return []


async def safe_extract_table(page, row_selector: str, timeout: float = 10.0) -> list[dict]:
    """
    安全提取表格数据，返回 key-value 字典列表。
    假设每行包含两个单元格：key 和 value。
    """
    try:
        await page.wait_for_selector(row_selector, timeout=timeout * 1000)
        rows = await page.query_selector_all(row_selector)
        result = {}
        for row in rows:
            cells = await row.query_selector_all("td, th")
            if len(cells) >= 2:
                key = (await cells[0].inner_text()).strip()
                value = (await cells[1].inner_text()).strip()
                result[key] = value
        return [result] if result else []
    except Exception:
        return []


# ── 截图 ──────────────────────────────────────────────────

async def take_screenshot(page, name: str, dir: str = "logs/screenshots") -> str:
    """保存全页截图，返回文件路径。"""
    Path(dir).mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%H%M%S")
    filename = f"{name}_{timestamp}.png"
    filepath = Path(dir) / filename
    await page.screenshot(path=str(filepath), full_page=True)
    return str(filepath)


# ── 时间戳 ────────────────────────────────────────────────

def now_iso() -> str:
    """返回当前 ISO 格式时间戳。"""
    return datetime.now().isoformat()


def today_str() -> str:
    """返回当前日期字符串 (YYYY-MM-DD)。"""
    return datetime.now().strftime("%Y-%m-%d")
