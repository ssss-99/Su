# -*- coding: utf-8 -*-
"""
补充数据源爬虫。

覆盖网站:
- 动产融资统一登记公示系统 (zhongdengwang.org.cn)
- 深圳联合产权交易所 (sotcbb.com)
- 南方联合产权交易中心 (csuaee.com.cn)
- 深圳个人破产案件信息网 (birp.szcourt.gov.cn)
- 房产评估价格查询系统 (szpgzx.com)
"""

import asyncio
import re
import time
from typing import Any, Optional

from playwright.async_api import Page, BrowserContext

from .base_scraper import ScraperResult, ScraperStatus
from ..utils import human_delay, logger


class SupplementaryScraper:
    """补充数据源爬虫"""

    def __init__(self, config: dict):
        self.config = config
        self.selectors = config.get("selectors", {})
        self.timeout_s = config.get("timeout_s", 30)
        self.max_retries = config.get("max_retries", 2)
        self.delays = config.get("delay_between_actions_s", [2.0, 4.0])

    async def scrape(
        self,
        context: BrowserContext,
        company_name: str,
    ) -> ScraperResult:
        """搜索补充信息。"""
        start_time = time.time()
        site_name = self.config.get("name", "补充来源")
        result = ScraperResult(scraper_name=site_name, status=ScraperStatus.SUCCESS)

        page: Optional[Page] = None

        try:
            page = await context.new_page()
            data = await self._scrape_site(page, company_name)
            result.data.update(data)

        except Exception as e:
            logger.error("%s 爬取异常: %s", site_name, e)
            result.status = ScraperStatus.ERROR
            result.errors.append(str(e))
        finally:
            if page:
                await page.close()
            result.execution_time_s = time.time() - start_time

        return result

    async def _scrape_site(
        self,
        page: Page,
        company_name: str,
    ) -> dict[str, Any]:
        """通用搜索。"""
        data: dict[str, Any] = {}

        try:
            url = self.config.get("url", "")
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await human_delay(2.0, 4.0)

            # 尝试搜索
            search_input = await page.query_selector(
                "input[placeholder*='搜索'], input[type='text'], input[name*='search']"
            )
            if search_input:
                await search_input.fill(company_name)
                await human_delay(0.5, 1.5)

                btn = await page.query_selector("button")
                if btn:
                    await btn.click()
                else:
                    await search_input.press("Enter")

                await page.wait_for_load_state("networkidle", timeout=30000)
                await human_delay(2.0, 4.0)

                page_text = await page.inner_text("body")

                # 检查是否有相关记录
                if company_name[:4] in page_text:
                    data["has_records"] = True
                    # 提取相关文本片段
                    idx = page_text.find(company_name[:4])
                    if idx >= 0:
                        snippet = page_text[max(0, idx - 50): idx + 200]
                        data["snippet"] = snippet.strip()
                else:
                    data["has_records"] = False

            data["data_source"] = self.config.get("name")
            data["url_checked"] = url

        except Exception as e:
            logger.error("%s 搜索失败: %s", self.config.get("name"), e)
            data["error"] = str(e)

        return data
