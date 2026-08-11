# -*- coding: utf-8 -*-
"""
天眼查 (tianyancha.com) 爬虫 — 辅助数据源。

用于交叉验证和补充企查查数据。
"""

import asyncio
import re
import time
from typing import Any, Optional

from playwright.async_api import Page, BrowserContext

from .base_scraper import ScraperResult, ScraperStatus
from ..utils import (
    human_delay,
    take_screenshot,
    parse_amount_wan,
    now_iso,
    logger,
)


class TianyanchaScraper:
    """天眼查爬虫 — 辅助验证"""

    def __init__(self, config: dict):
        self.config = config
        self.selectors = config.get("selectors", {})
        self.captcha_indicators = config.get("captcha_indicators", [])
        self.timeout_s = config.get("timeout_s", 30)
        self.max_retries = config.get("max_retries", 3)
        self.delays = config.get("delay_between_actions_s", [1.5, 3.5])
        self.tab_delays = config.get("delay_between_tabs_s", [2.0, 4.0])

    async def scrape(
        self,
        context: BrowserContext,
        company_name: str,
    ) -> ScraperResult:
        """搜索公司并提取基本信息用于交叉验证。"""
        start_time = time.time()
        result = ScraperResult(scraper_name="天眼查", status=ScraperStatus.SUCCESS)

        page: Optional[Page] = None

        try:
            page = await context.new_page()

            # 搜索公司
            await page.goto("https://www.tianyancha.com", wait_until="domcontentloaded", timeout=30000)
            await human_delay(1.5, 3.0)

            if await self._check_captcha(page):
                result.status = ScraperStatus.CAPTCHA_BLOCKED
                result.errors.append("天眼查验证码拦截")
                return result

            # 输入搜索
            search_sel = self.selectors.get("search_input", "#header-company-search")
            try:
                await page.wait_for_selector(search_sel, timeout=10000)
                await page.fill(search_sel, company_name)
                await human_delay(0.5, 1.5)
                await page.press(search_sel, "Enter")
                await page.wait_for_load_state("networkidle", timeout=30000)
                await human_delay(2.0, 3.0)
            except Exception as e:
                result.status = ScraperStatus.NOT_FOUND
                result.errors.append(f"搜索失败: {e}")
                return result

            # 点击第一个结果
            try:
                link = await page.query_selector(".search-result-item a, .company-name a, [class*='name'] a")
                if link:
                    await link.click()
                    await page.wait_for_load_state("networkidle", timeout=30000)
                    await human_delay(1.5, 3.0)
                    result.source_urls.append(page.url)
            except Exception:
                pass

            # 提取数据
            result.data["company_basic_info"] = await self._extract_basic_info(page)
            result.data["shareholders"] = await self._extract_shareholders(page)
            result.data["risk_status"] = await self._extract_risk(page)

        except Exception as e:
            logger.error("天眼查爬取异常: %s", e)
            result.status = ScraperStatus.ERROR
            result.errors.append(str(e))
        finally:
            if page:
                await page.close()
            result.execution_time_s = time.time() - start_time

        return result

    async def _extract_basic_info(self, page: Page) -> dict[str, Any]:
        """提取基础信息。"""
        info: dict[str, Any] = {}
        try:
            page_text = await page.inner_text("body")

            m = re.search(r'法定代表人[：:]\s*(.+?)(?:\n|$)', page_text)
            if m:
                info["legal_representative"] = m.group(1).strip()

            m = re.search(r'注册资本[：:]\s*(.+?)(?:\n|$)', page_text)
            if m:
                info["registered_capital_wan"] = parse_amount_wan(m.group(1))

            m = re.search(r'实缴资本[：:]\s*(.+?)(?:\n|$)', page_text)
            if m:
                info["paid_capital_wan"] = parse_amount_wan(m.group(1))

            m = re.search(r'成立(?:日|时)[期间][：:]\s*(\d{4}-\d{2}-\d{2})', page_text)
            if m:
                info["establishment_date"] = m.group(1)

            m = re.search(r'(?:工商)?注册号[：:]\s*([A-Za-z0-9]+)', page_text)
            if m:
                info["unified_social_credit_code"] = m.group(1)

            m = re.search(r'(?:经营)?状态[：:]\s*(.+?)(?:\n|$)', page_text)
            if m:
                info["status"] = m.group(1).strip()

            info["data_source"] = "天眼查"
            info["fetch_time"] = now_iso()
        except Exception as e:
            logger.error("天眼查基础信息提取失败: %s", e)

        return info

    async def _extract_shareholders(self, page: Page) -> list[dict[str, Any]]:
        """提取股东信息。"""
        shareholders = []
        try:
            # 尝试点击股东标签
            tab = await page.query_selector("text=股东信息")
            if tab:
                await tab.click()
                await human_delay(*self.tab_delays)
                await page.wait_for_load_state("networkidle", timeout=15000)

            page_text = await page.inner_text("body")

            # 简单解析：查找包含百分比的股东行
            lines = page_text.split("\n")
            for line in lines:
                m = re.search(r'(.+?)\s+(\d+\.?\d*)\s*%', line)
                if m and len(m.group(1)) > 1:
                    shareholders.append({
                        "name": m.group(1).strip(),
                        "share_percentage": float(m.group(2)),
                        "shareholder_type": "企业法人" if "公司" in m.group(1) or "有限" in m.group(1) else "自然人",
                        "is_guarantor_in_this_case": False,
                        "data_source": "天眼查",
                    })
        except Exception as e:
            logger.error("天眼查股东提取失败: %s", e)

        return shareholders

    async def _extract_risk(self, page: Page) -> dict[str, Any]:
        """提取风险信息。"""
        risk = {
            "is_dishonest": False,
            "is_height_restricted_consumption": False,
            "is_abnormal_operation": False,
            "is_serious_illegal": False,
            "data_source": "天眼查",
        }
        try:
            page_text = await page.inner_text("body")
            if "失信" in page_text:
                risk["is_dishonest"] = True
            if "限制高消费" in page_text or "限高" in page_text:
                risk["is_height_restricted_consumption"] = True
            if "经营异常" in page_text:
                risk["is_abnormal_operation"] = True
            if "严重违法" in page_text:
                risk["is_serious_illegal"] = True
        except Exception:
            pass
        return risk

    async def _check_captcha(self, page: Page) -> bool:
        for selector in self.captcha_indicators:
            try:
                element = await page.query_selector(selector)
                if element and await element.is_visible():
                    return True
            except Exception:
                continue
        return False
