# -*- coding: utf-8 -*-
"""
裁判文书/司法案例爬虫。

覆盖网站:
- 中国裁判文书网 (wenshu.court.gov.cn)
- 北大法宝 (pkulaw.com)
- 无讼案例 (itslaw.com)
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
    normalize_case_number,
    parse_amount_wan,
    now_iso,
    logger,
)


class CourtScraper:
    """裁判文书/案例爬虫"""

    def __init__(self, config: dict, all_sites: dict):
        self.config = config
        self.all_sites = all_sites
        self.selectors = config.get("selectors", {})
        self.captcha_indicators = config.get("captcha_indicators", [])
        self.timeout_s = config.get("timeout_s", 45)
        self.max_retries = config.get("max_retries", 2)
        self.delays = config.get("delay_between_actions_s", [3.0, 6.0])

    async def scrape(
        self,
        context: BrowserContext,
        company_name: str,
    ) -> ScraperResult:
        """主入口。尝试多个法院网站。"""
        start_time = time.time()
        site_name = self.config.get("name", "裁判文书网")
        result = ScraperResult(scraper_name=site_name, status=ScraperStatus.SUCCESS)

        page: Optional[Page] = None

        try:
            page = await context.new_page()
            cases = await self._scrape_court_site(page, company_name)

            if not cases.get("cases"):
                # 尝试北大法宝作为备选
                pkulaw_config = self.all_sites.get("pkulaw")
                if pkulaw_config:
                    logger.info("裁判文书网无结果，尝试北大法宝...")
                    pkulaw_result = await self._scrape_pkulaw(
                        page, company_name, pkulaw_config
                    )
                    if pkulaw_result.get("cases"):
                        cases = pkulaw_result
                        result.warnings.append("裁判文书网无数据，使用北大法宝替代")

            result.data["court_cases"] = cases

        except Exception as e:
            logger.error("%s 爬取异常: %s", site_name, e)
            result.status = ScraperStatus.ERROR
            result.errors.append(str(e))
            if page:
                try:
                    result.screenshots.append(
                        await take_screenshot(page, f"{site_name}_error")
                    )
                except Exception:
                    pass
        finally:
            if page:
                await page.close()
            result.execution_time_s = time.time() - start_time

        return result

    async def _scrape_court_site(
        self,
        page: Page,
        company_name: str,
    ) -> dict[str, Any]:
        """爬取裁判文书网。"""
        cases_data: dict[str, Any] = {
            "total_cases": 0,
            "cases": [],
            "data_source": self.config.get("name", "裁判文书网"),
        }

        try:
            url = self.config.get("url", "")
            await page.goto(url, wait_until="domcontentloaded", timeout=60000)
            await human_delay(3.0, 6.0)

            # 检查验证码
            if await self._check_captcha(page):
                logger.warning("裁判文书网出现验证码")
                cases_data["data_source"] += " (被验证码拦截)"
                return cases_data

            # 查找搜索框
            search_input = await page.query_selector(
                "input[placeholder*='搜索'], input[type='text'], #searchKey, input"
            )
            if search_input:
                await search_input.fill(company_name)
                await human_delay(1.0, 2.0)

                # 点击搜索
                btn = await page.query_selector(
                    "button[type='submit'], button:has-text('搜索'), input[type='submit'], .search-btn"
                )
                if btn:
                    await btn.click()
                else:
                    await search_input.press("Enter")

                await page.wait_for_load_state("networkidle", timeout=30000)
                await human_delay(3.0, 6.0)

                if await self._check_captcha(page):
                    logger.warning("搜索后出现验证码")
                    return cases_data

                # 提取结果
                page_text = await page.inner_text("body")

                # 提取案件列表
                result_items = await page.query_selector_all(
                    "tr, [class*='item'], [class*='result'], [class*='case']"
                )

                for item in result_items[:20]:
                    try:
                        text = (await item.inner_text()).strip()
                        if len(text) < 20:
                            continue

                        case = {"raw_text": text}

                        # 案号
                        cn = re.search(r'[（(]\d{4}[）)][^号]*?\d+号', text)
                        if cn:
                            case["case_number"] = normalize_case_number(cn.group(0))

                        # 案件类型/案由
                        cause_patterns = [
                            r'(?:案由[：:]?\s*)(.+?(?:纠纷|争议|诉讼|犯罪|案))',
                            r'(.+?(?:纠纷|争议|诉讼|犯罪|案))\s+[（(]',
                        ]
                        for pat in cause_patterns:
                            m = re.search(pat, text)
                            if m and len(m.group(1)) < 30:
                                case["cause_of_action"] = m.group(1).strip()
                                break

                        # 法院
                        court = re.search(r'(.+?(?:法院|人民法院|法庭))', text)
                        if court:
                            case["court"] = court.group(1)

                        # 判决类型
                        judgment_types = ["民事判决书", "民事调解书", "刑事判决书",
                                         "行政判决书", "裁决书", "执行裁定书"]
                        for jt in judgment_types:
                            if jt in text:
                                case["judgment_type"] = jt
                                break

                        # 日期
                        date_m = re.search(r'(\d{4}-\d{2}-\d{2})', text)
                        if date_m:
                            case["judgment_date"] = date_m.group(1)

                        # 金额
                        amount_m = re.search(r'(\d+\.?\d*)\s*(?:万|元)', text)
                        if amount_m:
                            case["case_amount_wan"] = parse_amount_wan(amount_m.group(0))

                        case["data_source"] = self.config.get("name")
                        cases_data["cases"].append(case)

                    except Exception:
                        continue

            cases_data["total_cases"] = len(cases_data["cases"])
            logger.info("裁判文书网提取到 %d 个案件", cases_data["total_cases"])

        except Exception as e:
            logger.error("裁判文书网提取失败: %s", e)

        return cases_data

    async def _scrape_pkulaw(
        self,
        page: Page,
        company_name: str,
        pkulaw_config: dict,
    ) -> dict[str, Any]:
        """爬取北大法宝作为备选。"""
        cases_data: dict[str, Any] = {
            "total_cases": 0,
            "cases": [],
            "data_source": "北大法宝",
        }

        try:
            url = pkulaw_config.get("url", "https://www.pkulaw.com")
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await human_delay(2.0, 4.0)

            search_input = await page.query_selector("input[placeholder*='搜索'], input[type='text']")
            if search_input:
                await search_input.fill(company_name)
                await human_delay(0.5, 1.5)
                await search_input.press("Enter")
                await page.wait_for_load_state("networkidle", timeout=30000)
                await human_delay(2.0, 4.0)

                page_text = await page.inner_text("body")

                # 提取案号
                case_numbers = re.findall(r'[（(]\d{4}[）)][^号]*?\d+号', page_text)
                for cn in set(case_numbers[:15]):
                    cases_data["cases"].append({
                        "case_number": normalize_case_number(cn),
                        "data_source": "北大法宝",
                    })

            cases_data["total_cases"] = len(cases_data["cases"])

        except Exception as e:
            logger.error("北大法宝提取失败: %s", e)

        return cases_data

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
            if any(kw in text for kw in ["验证码", "滑块验证", "请输入图中", "安全验证"]):
                return True
        except Exception:
            pass

        return False
