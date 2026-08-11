# -*- coding: utf-8 -*-
"""
国家企业信用信息公示系统 (gsxt.gov.cn) 爬虫 — 权威数据源。

用于验证企查查/天眼查数据。注意：该网站反爬极严，通常需要处理复杂的验证码。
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
    logger,
)


class GSXTScraper:
    """国家企业信用信息公示系统爬虫"""

    def __init__(self, config: dict):
        self.config = config
        self.selectors = config.get("selectors", {})
        self.captcha_indicators = config.get("captcha_indicators", [])
        self.timeout_s = config.get("timeout_s", 60)
        self.max_retries = config.get("max_retries", 2)
        self.delays = config.get("delay_between_actions_s", [3.0, 6.0])

    async def scrape(
        self,
        context: BrowserContext,
        company_name: str,
    ) -> ScraperResult:
        """尝试从 GSXT 获取权威数据。"""
        start_time = time.time()
        result = ScraperResult(scraper_name="国家企业信用信息公示系统", status=ScraperStatus.SUCCESS)

        page: Optional[Page] = None

        try:
            page = await context.new_page()

            await page.goto("https://www.gsxt.gov.cn", wait_until="domcontentloaded", timeout=60000)
            await human_delay(3.0, 6.0)

            # GSXT 几乎100%会有验证码
            if await self._check_captcha(page):
                result.status = ScraperStatus.CAPTCHA_BLOCKED
                result.errors.append("国家企业信用信息公示系统需要手动输入验证码")
                result.screenshots.append(
                    await take_screenshot(page, "gsxt_captcha")
                )
                result.warnings.append(
                    "GSXT 被验证码拦截，建议使用企查查数据作为替代。"
                    "如果需要权威数据，请手动访问 https://www.gsxt.gov.cn 查询。"
                )
                return result

            # 搜索
            search_input = await page.query_selector("#keyword")
            if not search_input:
                search_input = await page.query_selector("input[type='text']")

            if search_input:
                await search_input.fill(company_name)
                await human_delay(1.0, 2.0)

                btn = await page.query_selector("#btn_query")
                if btn:
                    await btn.click()
                else:
                    await search_input.press("Enter")

                await page.wait_for_load_state("networkidle", timeout=60000)
                await human_delay(3.0, 6.0)

                if await self._check_captcha(page):
                    result.status = ScraperStatus.CAPTCHA_BLOCKED
                    result.errors.append("搜索后验证码拦截")
                    return result

                # 提取数据
                page_text = await page.inner_text("body")

                info = {}
                m = re.search(r'统一社会信用代码[：:]\s*([A-Za-z0-9]+)', page_text)
                if m:
                    info["unified_social_credit_code"] = m.group(1)

                m = re.search(r'法定代表人[：:]\s*(.+?)(?:\n|$)', page_text)
                if m:
                    info["legal_representative"] = m.group(1).strip()

                m = re.search(r'注册资本[：:]\s*(.+?)(?:\n|$)', page_text)
                if m:
                    info["registered_capital_wan"] = parse_amount_wan(m.group(1))

                m = re.search(r'登记状态[：:]\s*(.+?)(?:\n|$)', page_text)
                if m:
                    info["status"] = m.group(1).strip()

                info["data_source"] = "国家企业信用信息公示系统"
                result.data["company_basic_info"] = info

            else:
                result.status = ScraperStatus.PARTIAL
                result.errors.append("未找到搜索框")

        except Exception as e:
            logger.error("GSXT 爬取异常: %s", e)
            result.status = ScraperStatus.ERROR
            result.errors.append(str(e))
        finally:
            if page:
                await page.close()
            result.execution_time_s = time.time() - start_time

        return result

    async def _check_captcha(self, page: Page) -> bool:
        """检查验证码。"""
        for selector in self.captcha_indicators:
            try:
                element = await page.query_selector(selector)
                if element and await element.is_visible():
                    return True
            except Exception:
                continue

        try:
            text = await page.inner_text("body")
            if any(kw in text for kw in ["验证码", "请输入", "滑块"]):
                return True
        except Exception:
            pass

        return False
