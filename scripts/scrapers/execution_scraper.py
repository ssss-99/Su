# -*- coding: utf-8 -*-
"""
执行/破产信息爬虫。

覆盖网站:
- 中国执行信息公开网 (zxgk.court.gov.cn)
- 全国企业破产重整案件信息网 (pccz.court.gov.cn)
- 人民法院公告网 (rmfygg.court.gov.cn)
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


class ExecutionScraper:
    """执行/破产信息爬虫"""

    def __init__(self, config: dict):
        self.config = config
        self.selectors = config.get("selectors", {})
        self.captcha_indicators = config.get("captcha_indicators", [])
        self.timeout_s = config.get("timeout_s", 45)
        self.max_retries = config.get("max_retries", 3)
        self.delays = config.get("delay_between_actions_s", [3.0, 6.0])

    async def scrape(
        self,
        context: BrowserContext,
        company_name: str,
    ) -> ScraperResult:
        """主入口。"""
        start_time = time.time()
        site_name = self.config.get("name", "执行信息网")
        result = ScraperResult(scraper_name=site_name, status=ScraperStatus.SUCCESS)

        page: Optional[Page] = None

        try:
            page = await context.new_page()

            # 根据配置的 URL 判断是哪个网站
            url = self.config.get("url", "")

            if "zxgk" in url:
                data = await self._scrape_execution_info(page, company_name)
                result.data["execution_cases"] = data
            elif "pccz" in url:
                data = await self._scrape_bankruptcy_info(page, company_name)
                result.data["bankruptcy_info"] = data
            elif "rmfygg" in url:
                data = await self._scrape_announcements(page, company_name)
                result.data["court_announcements"] = data
            else:
                # 通用：尝试提取所有可用信息
                data = await self._scrape_execution_info(page, company_name)
                result.data["execution_cases"] = data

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

    async def _scrape_execution_info(
        self,
        page: Page,
        company_name: str,
    ) -> dict[str, Any]:
        """爬取执行信息（被执行人、失信、限高）。"""
        exec_data: dict[str, Any] = {
            "total_cases": 0,
            "total_subject_wan": None,
            "total_unpaid_wan": None,
            "final_closure_cases": {
                "count": 0,
                "total_unpaid_wan": 0.0,
                "cases": [],
            },
            "data_source": self.config.get("name", "执行信息网"),
        }

        try:
            url = self.config.get("url", "")
            await page.goto(url, wait_until="domcontentloaded", timeout=60000)
            await human_delay(*self.delays)

            # 检查验证码
            if await self._check_captcha(page):
                logger.warning("%s 出现验证码", self.config.get("name"))
                raise Exception("验证码拦截")

            # 查找搜索框
            search_selectors = [
                self.selectors.get("search_input", ""),
                "input[type='text']",
                "input[name*='search']",
                "input[placeholder*='搜索']",
                "input",
            ]

            search_input = None
            for sel in search_selectors:
                if not sel:
                    continue
                try:
                    search_input = await page.wait_for_selector(sel, timeout=5000)
                    if search_input:
                        break
                except Exception:
                    continue

            if search_input:
                await search_input.fill(company_name)
                await human_delay(0.5, 1.5)

                # 查找搜索按钮
                btn_sels = [
                    self.selectors.get("search_button", ""),
                    "button[type='submit']",
                    "input[type='submit']",
                    "button:has-text('搜索')",
                    "button:has-text('查询')",
                ]
                for btn_sel in btn_sels:
                    if not btn_sel:
                        continue
                    try:
                        btn = await page.query_selector(btn_sel)
                        if btn:
                            await btn.click()
                            break
                    except Exception:
                        continue
                else:
                    # 如果没有找到按钮，按回车
                    await search_input.press("Enter")

                await page.wait_for_load_state("networkidle", timeout=30000)
                await human_delay(2.0, 4.0)

                # 检查验证码
                if await self._check_captcha(page):
                    logger.warning("搜索后出现验证码")
                    raise Exception("搜索后验证码拦截")

                # 提取结果
                page_text = await page.inner_text("body")

                # 被执行人信息
                if "被执行人" in page_text or "执行" in page_text:
                    # 尝试提取案件列表
                    result_sel = self.selectors.get("result_rows", "tr, [class*='item'], [class*='result']")
                    rows = await page.query_selector_all(result_sel)

                    for row in rows[:20]:
                        try:
                            text = (await row.inner_text()).strip()
                            if len(text) < 10 or "被执行人" in text:
                                continue

                            case = {"raw_text": text}

                            # 案号 (执行案号)
                            cn = re.search(r'[（(]\d{4}[）)].*?执.*?\d+号', text)
                            if cn:
                                case["case_number"] = normalize_case_number(cn.group(0))

                            # 执行法院
                            court = re.search(r'(.+?(?:法院|人民法院))', text)
                            if court:
                                case["execution_court"] = court.group(1)

                            # 金额
                            amounts = re.findall(r'(\d+\.?\d*)\s*(?:万|元)', text)
                            if amounts:
                                case["raw_amounts"] = amounts

                            # 日期
                            date_m = re.search(r'(\d{4}-\d{2}-\d{2})', text)
                            if date_m:
                                case["date"] = date_m.group(1)

                            case["data_source"] = self.config.get("name")
                            exec_data["final_closure_cases"]["cases"].append(case)

                        except Exception:
                            continue

                    exec_data["total_cases"] = len(exec_data["final_closure_cases"]["cases"])
                    exec_data["final_closure_cases"]["count"] = exec_data["total_cases"]

                    # 尝试提取总金额
                    amount_patterns = [
                        r'执行标的[：:]\s*(.+?)(?:\n|，|,)',
                        r'未履行[：:]\s*(.+?)(?:\n|，|,)',
                        r'总(?:标的|金额)[：:]\s*(.+?)(?:\n|，|,)',
                    ]
                    for pat in amount_patterns:
                        m = re.search(pat, page_text)
                        if m:
                            amt = parse_amount_wan(m.group(1))
                            if amt:
                                if "标的" in pat:
                                    exec_data["total_subject_wan"] = amt
                                else:
                                    exec_data["total_unpaid_wan"] = amt
                                break

            logger.info("%s 提取到 %d 条执行记录",
                        self.config.get("name"), exec_data["total_cases"])

        except Exception as e:
            logger.error("执行信息提取失败: %s", e)

        return exec_data

    async def _scrape_bankruptcy_info(
        self,
        page: Page,
        company_name: str,
    ) -> dict[str, Any]:
        """爬取破产重整信息。"""
        bankruptcy: dict[str, Any] = {
            "has_bankruptcy": False,
            "bankruptcy_type": None,
            "bankruptcy_cases": [],
            "data_source": self.config.get("name", "破产重整信息网"),
        }

        try:
            url = self.config.get("url", "")
            await page.goto(url, wait_until="domcontentloaded", timeout=60000)
            await human_delay(*self.delays)

            # 搜索
            search_input = await page.query_selector("input[type='text'], input")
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

                # 检查破产类型关键词
                bankruptcy_types = {
                    "破产清算": "破产清算",
                    "破产重整": "破产重整",
                    "预重整": "预破产重整",
                    "破产和解": "破产和解",
                }
                for keyword, btype in bankruptcy_types.items():
                    if keyword in page_text:
                        bankruptcy["has_bankruptcy"] = True
                        bankruptcy["bankruptcy_type"] = btype
                        # 提取案号
                        cn = re.search(r'[（(]\d{4}[）)].*?破.*?\d+号', page_text)
                        if cn:
                            bankruptcy["bankruptcy_cases"].append({
                                "case_number": normalize_case_number(cn.group(0)),
                                "type": btype,
                                "data_source": self.config.get("name"),
                            })
                        break

        except Exception as e:
            logger.error("破产信息提取失败: %s", e)

        return bankruptcy

    async def _scrape_announcements(
        self,
        page: Page,
        company_name: str,
    ) -> dict[str, Any]:
        """爬取法院公告。"""
        return {
            "announcements": [],
            "data_source": self.config.get("name", "人民法院公告网"),
        }

    async def _check_captcha(self, page: Page) -> bool:
        """检查验证码。"""
        for selector in self.captcha_indicators:
            try:
                element = await page.query_selector(selector)
                if element and await element.is_visible():
                    return True
            except Exception:
                continue

        # 也检查页面文本
        try:
            text = await page.inner_text("body")
            if any(kw in text for kw in ["请输入验证码", "滑块验证", "点击完成验证"]):
                return True
        except Exception:
            pass

        return False
