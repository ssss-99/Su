# -*- coding: utf-8 -*-
"""
AMC 资产管理公司爬虫。

覆盖网站:
- 东方资产 (coamc.com.cn)
- 长城资产 (gwamcc.com)
- 信达资产 (cinda.com.cn)
- 中信金融资产 (famc.citic)
"""

import asyncio
import re
import time
from typing import Any, Optional

from playwright.async_api import Page, BrowserContext

from .base_scraper import ScraperResult, ScraperStatus
from ..utils import human_delay, logger


class AMCScraper:
    """AMC 资产管理公司爬虫"""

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
        """搜索 AMC 网站的资产处置公告。"""
        start_time = time.time()
        site_name = self.config.get("name", "AMC")
        result = ScraperResult(scraper_name=site_name, status=ScraperStatus.SUCCESS)

        page: Optional[Page] = None

        try:
            page = await context.new_page()
            records = await self._search_amc_announcements(page, company_name)
            result.data["amc_records"] = {
                "has_amc_involvement": len(records) > 0,
                "records": records,
                "data_source": site_name,
            }

        except Exception as e:
            logger.error("%s 爬取异常: %s", site_name, e)
            result.status = ScraperStatus.ERROR
            result.errors.append(str(e))
        finally:
            if page:
                await page.close()
            result.execution_time_s = time.time() - start_time

        return result

    async def _search_amc_announcements(
        self,
        page: Page,
        company_name: str,
    ) -> list[dict[str, Any]]:
        """搜索 AMC 资产处置公告。"""
        records = []

        try:
            url = self.config.get("url", "")
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await human_delay(2.0, 4.0)

            # 尝试找搜索功能
            search_sel = self.selectors.get("search_input", "input[placeholder*='搜索']")
            try:
                search_input = await page.wait_for_selector(search_sel, timeout=8000)
                if search_input:
                    await search_input.fill(company_name)
                    await human_delay(0.5, 1.5)
                    await search_input.press("Enter")
                    await page.wait_for_load_state("networkidle", timeout=30000)
                    await human_delay(2.0, 4.0)
            except Exception:
                # 没有搜索框，尝试直接查看资产处置公告列表
                logger.info("%s 无搜索框，浏览公告列表", self.config.get("name"))

                # 尝试点击资产处置相关导航
                nav_keywords = ["资产处置", "资产转让", "债权转让", "公告", "招商"]
                for kw in nav_keywords:
                    try:
                        link = await page.query_selector(f"a:has-text('{kw}')")
                        if link:
                            await link.click()
                            await human_delay(2.0, 3.0)
                            await page.wait_for_load_state("networkidle", timeout=15000)
                            break
                    except Exception:
                        continue

            # 提取页面文本，查找包含目标公司的内容
            page_text = await page.inner_text("body")

            if company_name[:4] in page_text:
                # 找到相关记录
                lines = page_text.split("\n")
                for i, line in enumerate(lines):
                    if company_name[:4] in line:
                        record = {
                            "text": line.strip()[:200],
                            "data_source": self.config.get("name"),
                            "url": page.url,
                        }
                        # 尝试提取日期
                        date_m = re.search(r'(\d{4}-\d{2}-\d{2})', line)
                        if date_m:
                            record["date"] = date_m.group(1)
                        records.append(record)

            logger.info("%s 找到 %d 条相关记录", self.config.get("name"), len(records))

        except Exception as e:
            logger.error("%s 搜索失败: %s", self.config.get("name"), e)

        return records
