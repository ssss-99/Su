# -*- coding: utf-8 -*-
"""
拍卖/资产爬虫。

覆盖网站:
- 阿里资产 (sf.taobao.com)
- 京东资产 (auction.jd.com)
- 人民法院诉讼资产网 (rmfysszc.gov.cn)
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


class AuctionScraper:
    """拍卖/资产爬虫"""

    def __init__(self, config: dict):
        self.config = config
        self.selectors = config.get("selectors", {})
        self.timeout_s = config.get("timeout_s", 30)
        self.max_retries = config.get("max_retries", 2)
        self.delays = config.get("delay_between_actions_s", [2.0, 5.0])

    async def scrape(
        self,
        context: BrowserContext,
        company_name: str,
    ) -> ScraperResult:
        """搜索拍卖标的。"""
        start_time = time.time()
        site_name = self.config.get("name", "拍卖平台")
        result = ScraperResult(scraper_name=site_name, status=ScraperStatus.SUCCESS)

        page: Optional[Page] = None

        try:
            page = await context.new_page()
            properties = await self._search_auctions(page, company_name)
            result.data["collateral"] = {
                "mortgaged_properties": properties,
                "pledged_properties": [],
                "chattel_mortgages": [],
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

    async def _search_auctions(
        self,
        page: Page,
        company_name: str,
    ) -> list[dict[str, Any]]:
        """搜索拍卖标的列表。"""
        properties = []

        try:
            url = self.config.get("url", "")
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await human_delay(2.0, 4.0)

            # 查找搜索框
            search_sel = self.selectors.get("search_input", "input[placeholder*='搜索']")
            try:
                search_input = await page.wait_for_selector(search_sel, timeout=10000)
                if search_input:
                    await search_input.fill(company_name)
                    await human_delay(0.5, 1.5)
                    await search_input.press("Enter")
                    await page.wait_for_load_state("networkidle", timeout=30000)
                    await human_delay(2.0, 4.0)
            except Exception:
                logger.info("%s 搜索框未找到", self.config.get("name"))
                return properties

            # 提取拍卖列表
            page_text = await page.inner_text("body")

            # 提取不动产相关信息
            property_keywords = ["房产", "房屋", "住宅", "商业用房", "办公楼", "厂房", "土地",
                                "车位", "车库", "不动产", "抵押物"]

            for keyword in property_keywords:
                if keyword in page_text:
                    # 尝试提取详细信息
                    prop = {
                        "type": "不动产",
                        "keyword_matched": keyword,
                        "data_source": self.config.get("name"),
                    }

                    # 位置
                    loc_m = re.search(r'(?:坐落|位于|地址)[：:]*\s*(.+?)(?:\n|，|。)', page_text)
                    if loc_m:
                        prop["location"] = loc_m.group(1).strip()[:100]

                    # 面积
                    area_m = re.search(r'(\d+\.?\d*)\s*[平㎡平方米方]', page_text)
                    if area_m:
                        prop["area_sqm"] = float(area_m.group(1))

                    # 评估价
                    appraisal_m = re.search(r'评估价[：:]\s*(\d+\.?\d*)\s*(?:万|元)', page_text)
                    if appraisal_m:
                        prop["appraisal_value_wan"] = parse_amount_wan(appraisal_m.group(0))

                    # 起拍价
                    start_price_m = re.search(r'起拍价[：:]\s*(\d+\.?\d*)\s*(?:万|元)', page_text)
                    if start_price_m:
                        prop["auction_starting_price_wan"] = parse_amount_wan(start_price_m.group(0))

                    # 拍卖状态
                    status_m = re.search(r'(?:状态|拍卖状态)[：:]*\s*(.+?)(?:\n|，|。)', page_text)
                    if status_m:
                        prop["auction_status"] = status_m.group(1).strip()

                    # 描述
                    desc_m = re.search(r'(?:标的物|拍卖标的)[：:]?\s*(.+?)(?:\n(?!.*?(?:标的|拍卖|房产))|$)',
                                      page_text, re.DOTALL)
                    if desc_m:
                        prop["description"] = desc_m.group(1).strip()[:200]

                    properties.append(prop)
                    break  # 只取第一个匹配的

            # 如果没有找到具体房产信息，尝试搜索任何拍卖标的
            if not properties:
                auction_items = await page.query_selector_all(
                    "[class*='item'], [class*='auction'], [class*='result']"
                )
                for item in auction_items[:5]:
                    try:
                        text = (await item.inner_text()).strip()
                        if company_name[:2] in text or len(text) > 30:
                            prop = {
                                "type": "未知",
                                "description": text[:200],
                                "data_source": self.config.get("name"),
                            }
                            properties.append(prop)
                    except Exception:
                        continue

            logger.info("%s 找到 %d 个拍卖标的", self.config.get("name"), len(properties))

        except Exception as e:
            logger.error("%s 拍卖搜索失败: %s", self.config.get("name"), e)

        return properties
