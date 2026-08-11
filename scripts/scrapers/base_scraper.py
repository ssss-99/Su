# -*- coding: utf-8 -*-
"""
ScraperResult 数据类和各种爬虫状态枚举。
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class ScraperStatus(Enum):
    """爬虫执行状态"""
    SUCCESS = "success"
    PARTIAL = "partial"        # 部分数据提取成功
    CAPTCHA_BLOCKED = "captcha_blocked"
    LOGIN_REQUIRED = "login_required"
    TIMEOUT = "timeout"
    BLOCKED = "blocked"        # IP 被封或访问被拒
    NOT_FOUND = "not_found"    # 未找到目标公司
    ERROR = "error"


@dataclass
class ScraperResult:
    """爬虫返回结果"""
    scraper_name: str                          # 爬虫名称 (如 "企查查")
    status: ScraperStatus                      # 执行状态
    data: dict[str, Any] = field(default_factory=dict)  # 提取的结构化数据
    errors: list[str] = field(default_factory=list)     # 错误信息
    warnings: list[str] = field(default_factory=list)   # 警告信息
    screenshots: list[str] = field(default_factory=list) # 截图路径
    source_urls: list[str] = field(default_factory=list) # 数据来源 URL
    execution_time_s: float = 0.0              # 执行耗时（秒）

    @property
    def is_success(self) -> bool:
        return self.status in (ScraperStatus.SUCCESS, ScraperStatus.PARTIAL)

    @property
    def has_data(self) -> bool:
        return len(self.data) > 0

    def to_summary(self) -> str:
        """生成简要摘要。"""
        status_cn = {
            ScraperStatus.SUCCESS: "成功",
            ScraperStatus.PARTIAL: "部分成功",
            ScraperStatus.CAPTCHA_BLOCKED: "验证码拦截",
            ScraperStatus.LOGIN_REQUIRED: "需要登录",
            ScraperStatus.TIMEOUT: "超时",
            ScraperStatus.BLOCKED: "访问被拒",
            ScraperStatus.NOT_FOUND: "未找到",
            ScraperStatus.ERROR: "错误",
        }
        s = status_cn.get(self.status, "未知")
        fields = len(self.data)
        return f"[{s}] {self.scraper_name} (提取 {fields} 个字段, 耗时 {self.execution_time_s:.1f}s)"
