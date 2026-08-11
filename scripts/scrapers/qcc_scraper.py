# -*- coding: utf-8 -*-
"""
企查查 (qcc.com) 爬虫 — 主要数据源。

提取内容：
- 公司基础信息（工商信息）
- 股东信息及持股比例
- 风险状态（失信、限高、经营异常、严重违法）
- 司法案件
- 终本案件
- 破产信息
"""

import asyncio
import re
import time
from typing import Any, Optional

from playwright.async_api import Page, BrowserContext

from .base_scraper import ScraperResult, ScraperStatus
from ..utils import (
    human_delay,
    safe_extract_text,
    safe_extract_all_texts,
    take_screenshot,
    normalize_company_name,
    parse_amount_wan,
    normalize_case_number,
    now_iso,
    logger,
)


class QCCScraper:
    """企查查爬虫"""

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
        """主入口：搜索公司并提取所有数据。"""
        start_time = time.time()
        result = ScraperResult(
            scraper_name="企查查",
            status=ScraperStatus.SUCCESS,
        )

        page: Optional[Page] = None

        try:
            page = await context.new_page()

            # Step 1: 搜索公司
            search_success = await self._search_company(page, company_name)
            if not search_success:
                result.status = ScraperStatus.NOT_FOUND
                result.errors.append(f"未找到公司: {company_name}")
                result.screenshots.append(
                    await take_screenshot(page, "qcc_not_found")
                )
                return result

            await human_delay(*self.tab_delays)
            result.source_urls.append(page.url)

            # Step 2: 提取基础信息
            basic_info = await self._extract_basic_info(page)
            result.data["company_basic_info"] = basic_info
            await human_delay(*self.delays)

            # Step 3: 提取股东信息
            shareholders = await self._extract_shareholders(page)
            result.data["shareholders"] = shareholders
            await human_delay(*self.tab_delays)

            # Step 4: 提取风险信息
            risk_info = await self._extract_risk_info(page)
            result.data["risk_status"] = risk_info

            # Step 5: 提取司法案件
            court_cases = await self._extract_court_cases(page)
            result.data["court_cases"] = court_cases

            # Step 6: 提取终本案件
            final_closure = await self._extract_final_closure_cases(page)
            result.data["execution_cases"] = final_closure

            # Step 7: 提取破产信息
            bankruptcy = await self._extract_bankruptcy_info(page)
            result.data["bankruptcy_info"] = bankruptcy

            # 检查是否有任何数据被提取
            if not basic_info:
                result.status = ScraperStatus.PARTIAL
                result.warnings.append("基础信息提取为空")

        except Exception as e:
            logger.error("企查查爬取异常: %s", e)
            result.status = ScraperStatus.ERROR
            result.errors.append(str(e))
            if page:
                try:
                    result.screenshots.append(
                        await take_screenshot(page, "qcc_error")
                    )
                except Exception:
                    pass
        finally:
            if page:
                await page.close()
            result.execution_time_s = time.time() - start_time

        return result

    # ── 搜索 ──────────────────────────────────────────────

    async def _search_company(self, page: Page, company_name: str) -> bool:
        """搜索公司并进入详情页。返回是否成功找到。"""
        logger.info("企查查搜索: %s", company_name)

        # 方案 A: 直接 URL 导航（最可靠）
        import urllib.parse
        encoded = urllib.parse.quote(company_name)
        search_url = f"https://www.qcc.com/web/search?key={encoded}"
        logger.info("直接导航到搜索URL: %s", search_url)
        await page.goto(search_url, wait_until="domcontentloaded", timeout=30000)
        await human_delay(2.0, 3.0)

        # 检查验证码
        if await self._check_captcha(page):
            logger.warning("企查查出现验证码")
            return False

        # 检查是否需要登录
        page_text = await page.inner_text("body")
        if "登录" in page_text[:300] or "请登录" in page_text[:300]:
            logger.warning("企查查未登录，等待用户在浏览器中登录...")
            await asyncio.sleep(30)  # 给用户30秒手动登录
            await page.goto(search_url, wait_until="domcontentloaded", timeout=30000)
            await human_delay(2.0, 3.0)

        # 点击第一个匹配的搜索结果
        result_link_sel = self.selectors.get("search_result_first_link", ".search-result-list a")
        try:
            # 尝试多种选择器匹配搜索结果
            link = await page.query_selector(result_link_sel)
            if not link:
                # 备选选择器（按优先级排序）
                alt_selectors = [
                    "a[class*='companyName']",
                    "a[class*='company-name']",
                    "[class*='search-result'] a[class*='name']",
                    "[class*='search-result'] a",
                    "[class*='result-list'] a[class*='name']",
                    ".company-list a",
                    "a[href*='/firm/']",
                    "a[href*='/company_getdetail']",
                ]
                for sel in alt_selectors:
                    links = await page.query_selector_all(sel)
                    for l in links:
                        try:
                            text = (await l.inner_text()).strip()
                            if company_name[:4] in text:
                                link = l
                                logger.info(f"通过选择器 '{sel}' 找到: {text[:30]}")
                                break
                        except Exception:
                            continue
                    if link:
                        break

            if link:
                await link.click()
                await page.wait_for_load_state("networkidle", timeout=30000)
                await human_delay(1.5, 3.0)
                return True
            else:
                # 无法点击进入详情页，但从搜索页也能提取部分数据
                logger.warning("无法点击进入详情页，使用搜索页数据")
                return True  # 返回 True 让后续从搜索页提取

        except Exception as e:
            logger.error("点击搜索结果失败: %s，使用搜索页数据", e)
            return True  # 返回 True 允许从搜索页继续提取

    # ── 基础信息 ──────────────────────────────────────────

    async def _extract_basic_info(self, page: Page) -> dict[str, Any]:
        """提取工商基础信息。"""
        logger.info("提取企查查基础信息...")
        info: dict[str, Any] = {
            "official_name": None,
            "unified_social_credit_code": None,
            "legal_representative": None,
            "registered_capital_wan": None,
            "paid_capital_wan": None,
            "unpaid_capital_wan": None,
            "establishment_date": None,
            "company_type": None,
            "company_type_category": None,
            "registration_authority": None,
            "status": None,
            "registration_address": None,
            "business_scope": None,
            "is_one_person_company": False,
            "data_source": "企查查",
            "data_url": page.url,
            "fetch_time": now_iso(),
        }

        try:
            # 等待页面主要内容加载
            await page.wait_for_load_state("networkidle", timeout=20000)
            await human_delay(1.0, 2.0)

            # 提取页面上的所有文本内容进行分析
            page_text = await page.inner_text("body")

            # 公司名称
            name_patterns = [
                r'公司名称[：:]\s*(.+?)(?:\n|$)',
                r'企业名称[：:]\s*(.+?)(?:\n|$)',
                r'<h1[^>]*>(.+?)</h1>',
            ]
            for pattern in name_patterns:
                m = re.search(pattern, page_text)
                if m:
                    info["official_name"] = m.group(1).strip()
                    break

            # 如果没有从 pattern 匹配到，尝试从 header 提取
            if not info["official_name"]:
                try:
                    header = await page.query_selector("h1, [class*='companyName'], [class*='company-name'], [class*='title']")
                    if header:
                        info["official_name"] = (await header.inner_text()).strip()
                except Exception:
                    pass

            # 统一社会信用代码
            m = re.search(r'统一社会信用代码[：:]\s*([A-Za-z0-9]+)', page_text)
            if m:
                info["unified_social_credit_code"] = m.group(1)

            # 法定代表人
            m = re.search(r'法定代表人[：:]\s*(.+?)(?:\n|$)', page_text)
            if not m:
                m = re.search(r'负责人[：:]\s*(.+?)(?:\n|$)', page_text)
            if m:
                info["legal_representative"] = m.group(1).strip()

            # 注册资本
            m = re.search(r'注册资本[：:]\s*(.+?)(?:\n|$)', page_text)
            if m:
                cap_text = m.group(1).strip()
                info["registered_capital_wan"] = parse_amount_wan(cap_text)

            # 实缴资本
            m = re.search(r'实缴资本[：:]\s*(.+?)(?:\n|$)', page_text)
            if m:
                paid_text = m.group(1).strip()
                info["paid_capital_wan"] = parse_amount_wan(paid_text)

            # 计算未实缴
            if info["registered_capital_wan"] and info["paid_capital_wan"]:
                info["unpaid_capital_wan"] = round(
                    info["registered_capital_wan"] - info["paid_capital_wan"], 2
                )
            elif info["registered_capital_wan"] and info["paid_capital_wan"] is None:
                info["unpaid_capital_wan"] = info["registered_capital_wan"]

            # 成立日期
            m = re.search(r'成立(?:日|时)[期间][：:]\s*(\d{4}-\d{2}-\d{2})', page_text)
            if m:
                info["establishment_date"] = m.group(1)

            # 公司类型
            m = re.search(r'(?:公司)?类型[：:]\s*(.+?)(?:\n|$)', page_text)
            if m:
                type_text = m.group(1).strip()
                info["company_type"] = type_text
                # 分类
                info["company_type_category"] = self._categorize_company_type(type_text)

            # 登记机关
            m = re.search(r'登记机关[：:]\s*(.+?)(?:\n|$)', page_text)
            if m:
                info["registration_authority"] = m.group(1).strip()

            # 经营状态
            m = re.search(r'(?:经营)?状态[：:]\s*(.+?)(?:\n|$)', page_text)
            if m:
                info["status"] = m.group(1).strip()

            # 注册地址
            m = re.search(r'(?:注册)?地址[：:]\s*(.+?)(?:\n|$)', page_text)
            if m:
                info["registration_address"] = m.group(1).strip()

            # 经营范围
            m = re.search(r'经营范围[：:]\s*(.+?)(?:(?:\n(?!.*[：:]))|$)', page_text, re.DOTALL)
            if m:
                scope = m.group(1).strip()
                # 截取前 500 字符
                info["business_scope"] = scope[:500]

            # 判断是否 1 人公司
            if info["company_type"]:
                one_person_keywords = [
                    "一人", "自然人独资", "法人独资", "个人独资",
                    "有限责任公司（自然人独资）", "有限责任公司（法人独资）",
                ]
                info["is_one_person_company"] = any(
                    kw in info["company_type"] for kw in one_person_keywords
                )

            logger.info("基础信息提取完成: %s", info.get("official_name", "未知"))

        except Exception as e:
            logger.error("提取基础信息失败: %s", e)

        return info

    # ── 股东信息 ──────────────────────────────────────────

    async def _extract_shareholders(self, page: Page) -> list[dict[str, Any]]:
        """提取股东信息。"""
        logger.info("提取股东信息...")
        shareholders = []

        try:
            # 尝试点击股东标签页
            tab_selectors = [
                "text=股东信息",
                "text=股东",
                "[class*='tab']:has-text('股东')",
                "a:has-text('股东')",
                "span:has-text('股东')",
            ]
            clicked = False
            for tab_sel in tab_selectors:
                try:
                    tab = await page.query_selector(tab_sel)
                    if tab:
                        await tab.click()
                        await human_delay(*self.tab_delays)
                        await page.wait_for_load_state("networkidle", timeout=15000)
                        clicked = True
                        break
                except Exception:
                    continue

            if not clicked:
                # 可能股东信息已经在页面上（展开式布局）
                pass

            # 提取股东表格
            page_text = await page.inner_text("body")

            # 尝试从页面文本中解析股东信息
            # 企查查的股东信息通常在表格中，包含：股东名称、持股比例、认缴出资额、实缴出资额
            shareholder_pattern = re.compile(
                r'(.+?)\s+(\d+\.?\d*)%\s+(\d+\.?\d*)万\s+(\d+\.?\d*)万',
                re.MULTILINE,
            )

            # 更通用的提取：寻找名称 + 百分比
            # 尝试提取表格行
            table_rows = await page.query_selector_all(
                "table[class*='shareholder'] tr, table[class*='stock'] tr, "
                "[class*='shareholder'] [class*='row'], [class*='partner'] tr"
            )

            for row in table_rows:
                try:
                    cells = await row.query_selector_all("td, th")
                    if len(cells) >= 2:
                        texts = []
                        for cell in cells:
                            t = (await cell.inner_text()).strip()
                            texts.append(t)

                        # 第一列通常是股东名称，第二列是持股比例
                        name = texts[0] if len(texts) > 0 else ""
                        ratio_text = ""
                        for t in texts[1:]:
                            if "%" in t or re.search(r"\d+\.?\d*", t):
                                ratio_text = t
                                break

                        if name and name not in ("股东名称", "股东", "序号", "#"):
                            ratio = None
                            m = re.search(r"(\d+\.?\d*)\s*%", ratio_text)
                            if m:
                                ratio = float(m.group(1))
                            elif re.match(r"^\d+\.?\d*$", ratio_text) and float(ratio_text) <= 100:
                                ratio = float(ratio_text)

                            shareholders.append({
                                "name": name,
                                "share_percentage": ratio,
                                "shareholder_type": "企业法人" if "公司" in name or "有限" in name else "自然人",
                                "is_guarantor_in_this_case": False,
                                "data_source": "企查查",
                            })
                except Exception:
                    continue

            # 如果表格提取失败，尝试从文本解析
            if not shareholders:
                # 查找 "股东名称" 附近的内容
                m = re.search(r'股东名称[：:]\s*(.+?)(?:\n|$)', page_text)
                if m:
                    names = re.split(r'[；;]\s*', m.group(1))
                    for name in names:
                        name = name.strip()
                        if name:
                            shareholders.append({
                                "name": name,
                                "share_percentage": None,
                                "shareholder_type": "未知",
                                "is_guarantor_in_this_case": False,
                                "data_source": "企查查",
                            })

            logger.info("提取到 %d 个股东", len(shareholders))

        except Exception as e:
            logger.error("提取股东信息失败: %s", e)

        return shareholders

    # ── 风险信息 ──────────────────────────────────────────

    async def _extract_risk_info(self, page: Page) -> dict[str, Any]:
        """提取风险状态信息。"""
        logger.info("提取风险信息...")
        risk: dict[str, Any] = {
            "is_dishonest": False,
            "dishonesty_cases": [],
            "is_height_restricted_consumption": False,
            "height_restriction_cases": [],
            "is_abnormal_operation": False,
            "abnormal_operation_records": [],
            "is_serious_illegal": False,
            "administrative_penalties": [],
            "data_source": "企查查",
        }

        try:
            # 尝试点击风险信息标签
            tab_selectors = [
                "text=风险信息",
                "text=风险",
                "[class*='tab']:has-text('风险')",
                "a:has-text('风险')",
            ]
            for tab_sel in tab_selectors:
                try:
                    tab = await page.query_selector(tab_sel)
                    if tab:
                        await tab.click()
                        await human_delay(*self.tab_delays)
                        await page.wait_for_load_state("networkidle", timeout=15000)
                        break
                except Exception:
                    continue

            page_text = await page.inner_text("body")

            # 被执行人
            if re.search(r'被执行人', page_text):
                risk["is_subject_to_execution"] = True

            # 失信被执行人
            if re.search(r'失信被执行人|失信', page_text):
                risk["is_dishonest"] = True
                # 尝试提取失信案件数量
                m = re.search(r'失信[：:]*\s*(\d+)\s*(?:条|案|件)', page_text)
                if m:
                    risk["dishonesty_count"] = int(m.group(1))

            # 限制高消费
            if re.search(r'限制高消费|限高', page_text):
                risk["is_height_restricted_consumption"] = True
                m = re.search(r'限(?:制)?高(?:消费)?[：:]*\s*(\d+)\s*(?:条|案|件)', page_text)
                if m:
                    risk["height_restriction_count"] = int(m.group(1))

            # 经营异常
            if re.search(r'经营异常', page_text):
                risk["is_abnormal_operation"] = True
                m = re.search(r'经营异常[：:]*\s*(\d+)\s*(?:条|次)', page_text)
                if m:
                    risk["abnormal_operation_count"] = int(m.group(1))

            # 严重违法
            if re.search(r'严重违法', page_text):
                risk["is_serious_illegal"] = True

            # 行政处罚
            m = re.search(r'行政处罚[：:]*\s*(\d+)\s*(?:条|次)', page_text)
            if m:
                risk["administrative_penalty_count"] = int(m.group(1))

            logger.info("风险信息提取完成: 失信=%s, 限高=%s, 经营异常=%s",
                        risk["is_dishonest"], risk["is_height_restricted_consumption"],
                        risk["is_abnormal_operation"])

        except Exception as e:
            logger.error("提取风险信息失败: %s", e)

        return risk

    # ── 司法案件 ──────────────────────────────────────────

    async def _extract_court_cases(self, page: Page) -> dict[str, Any]:
        """提取司法案件信息。"""
        logger.info("提取司法案件...")
        cases_data: dict[str, Any] = {
            "total_cases": 0,
            "cases": [],
            "data_source": "企查查",
        }

        try:
            # 尝试点击司法案件标签
            tab_selectors = [
                "text=司法案件",
                "text=裁判文书",
                "[class*='tab']:has-text('司法')",
                "[class*='tab']:has-text('案件')",
                "a:has-text('司法')",
            ]
            for tab_sel in tab_selectors:
                try:
                    tab = await page.query_selector(tab_sel)
                    if tab:
                        await tab.click()
                        await human_delay(*self.tab_delays)
                        await page.wait_for_load_state("networkidle", timeout=15000)
                        break
                except Exception:
                    continue

            page_text = await page.inner_text("body")

            # 提取案件总数
            m = re.search(r'(?:共|合计|约)?\s*(\d+)\s*(?:条|个|件|案)', page_text)
            if m:
                cases_data["total_cases"] = int(m.group(1))

            # 尝试提取案件列表
            case_rows = await page.query_selector_all(
                "[class*='caseItem'], [class*='case-item'], "
                "table[class*='case'] tr, [class*='caseList'] [class*='item']"
            )

            for row in case_rows[:20]:  # 最多提取 20 条
                try:
                    text = (await row.inner_text()).strip()
                    if not text or len(text) < 10:
                        continue

                    case = {"raw_text": text}

                    # 案号
                    case_no_match = re.search(r'[（(]\d{4}[）)][^，,]+?(?:民|刑|行|执|破).+?\d+号', text)
                    if case_no_match:
                        case["case_number"] = normalize_case_number(case_no_match.group(0))

                    # 案由
                    cause_match = re.search(r'(?:案由[：:]?\s*)(.+?(?:纠纷|争议|诉讼))', text)
                    if cause_match:
                        case["cause_of_action"] = cause_match.group(1)

                    # 法院
                    court_match = re.search(r'(.+?法院)', text)
                    if court_match:
                        case["court"] = court_match.group(1)

                    # 日期
                    date_match = re.search(r'(\d{4}-\d{2}-\d{2})', text)
                    if date_match:
                        case["date"] = date_match.group(1)

                    case["data_source"] = "企查查"
                    cases_data["cases"].append(case)

                except Exception:
                    continue

            # 更新总数
            if not cases_data["total_cases"]:
                cases_data["total_cases"] = len(cases_data["cases"])

            logger.info("提取到 %d 个司法案件", cases_data["total_cases"])

        except Exception as e:
            logger.error("提取司法案件失败: %s", e)

        return cases_data

    # ── 终本案件 ──────────────────────────────────────────

    async def _extract_final_closure_cases(self, page: Page) -> dict[str, Any]:
        """提取终本案件（终结本次执行程序案件）。"""
        logger.info("提取终本案件...")
        exec_data: dict[str, Any] = {
            "total_cases": 0,
            "total_subject_wan": None,
            "total_unpaid_wan": None,
            "final_closure_cases": {
                "count": 0,
                "total_unpaid_wan": 0.0,
                "cases": [],
            },
            "data_source": "企查查",
        }

        try:
            # 尝试点击终本案件标签
            tab_selectors = [
                "text=终本案件",
                "text=终本",
                "[class*='tab']:has-text('终本')",
                "a:has-text('终本')",
            ]
            for tab_sel in tab_selectors:
                try:
                    tab = await page.query_selector(tab_sel)
                    if tab:
                        await tab.click()
                        await human_delay(*self.tab_delays)
                        await page.wait_for_load_state("networkidle", timeout=15000)
                        break
                except Exception:
                    continue

            page_text = await page.inner_text("body")

            # 终本案件数
            m = re.search(r'(?:终本|终结本次执行).*?(\d+)\s*(?:件|案)', page_text)
            if m:
                exec_data["final_closure_cases"]["count"] = int(m.group(1))

            # 未履行金额
            m = re.search(r'未履行(?:金额)?[：:]\s*(.+?)(?:\n|$)', page_text)
            if m:
                amount = parse_amount_wan(m.group(1))
                if amount:
                    exec_data["final_closure_cases"]["total_unpaid_wan"] = amount

            # 尝试提取终本案件列表
            case_rows = await page.query_selector_all(
                "[class*='caseItem'], [class*='case-item'], table[class*='case'] tr, "
                "[class*='finalCase'] [class*='item']"
            )

            for row in case_rows[:10]:
                try:
                    text = (await row.inner_text()).strip()
                    if not text or len(text) < 10:
                        continue

                    fc_case = {"raw_text": text}

                    # 案号
                    case_no_match = re.search(r'[（(]\d{4}[）)]执.+?\d+号', text)
                    if case_no_match:
                        fc_case["case_number"] = normalize_case_number(case_no_match.group(0))

                    # 执行法院
                    court_match = re.search(r'(.+?(?:法院|人民法院))', text)
                    if court_match:
                        fc_case["execution_court"] = court_match.group(1)

                    # 执行标的
                    subject_match = re.search(r'执行标的[：:]\s*(.+?)(?:\n|，|,)', text)
                    if subject_match:
                        fc_case["execution_subject_wan"] = parse_amount_wan(subject_match.group(1))

                    # 未履行金额
                    unpaid_match = re.search(r'未履行[：:]\s*(.+?)(?:\n|，|,)', text)
                    if unpaid_match:
                        fc_case["unpaid_amount_wan"] = parse_amount_wan(unpaid_match.group(1))

                    # 终本日期
                    date_match = re.search(r'(\d{4}-\d{2}-\d{2})', text)
                    if date_match:
                        fc_case["closure_date"] = date_match.group(1)

                    fc_case["data_source"] = "企查查"
                    exec_data["final_closure_cases"]["cases"].append(fc_case)

                except Exception:
                    continue

            # 更新计数
            if not exec_data["final_closure_cases"]["count"]:
                exec_data["final_closure_cases"]["count"] = len(
                    exec_data["final_closure_cases"]["cases"]
                )

            # 计算总未履行金额
            if not exec_data["final_closure_cases"]["total_unpaid_wan"]:
                total = 0.0
                for c in exec_data["final_closure_cases"]["cases"]:
                    if c.get("unpaid_amount_wan"):
                        total += c["unpaid_amount_wan"]
                exec_data["final_closure_cases"]["total_unpaid_wan"] = total if total > 0 else None

            logger.info("提取到 %d 个终本案件",
                        exec_data["final_closure_cases"]["count"])

        except Exception as e:
            logger.error("提取终本案件失败: %s", e)

        return exec_data

    # ── 破产信息 ──────────────────────────────────────────

    async def _extract_bankruptcy_info(self, page: Page) -> dict[str, Any]:
        """提取破产相关信息。"""
        logger.info("提取破产信息...")
        bankruptcy: dict[str, Any] = {
            "has_bankruptcy": False,
            "bankruptcy_type": None,
            "bankruptcy_cases": [],
            "data_source": "企查查",
        }

        try:
            page_text = await page.inner_text("body")

            # 检查破产关键词
            bankruptcy_keywords = {
                "破产清算": "破产清算",
                "破产重整": "破产重整",
                "预破产重整": "预破产重整",
                "破产和解": "破产和解",
            }

            for keyword, btype in bankruptcy_keywords.items():
                if keyword in page_text:
                    bankruptcy["has_bankruptcy"] = True
                    bankruptcy["bankruptcy_type"] = btype
                    logger.info("检测到破产状态: %s", btype)
                    break

            # 如果没有在主页找到，尝试点击破产标签
            if not bankruptcy["has_bankruptcy"]:
                tab_selectors = [
                    "text=破产信息",
                    "text=破产",
                    "[class*='tab']:has-text('破产')",
                ]
                for tab_sel in tab_selectors:
                    try:
                        tab = await page.query_selector(tab_sel)
                        if tab:
                            await tab.click()
                            await human_delay(*self.tab_delays)
                            await page.wait_for_load_state("networkidle", timeout=15000)
                            tab_text = await page.inner_text("body")
                            for keyword, btype in bankruptcy_keywords.items():
                                if keyword in tab_text:
                                    bankruptcy["has_bankruptcy"] = True
                                    bankruptcy["bankruptcy_type"] = btype
                                    break
                            break
                    except Exception:
                        continue

        except Exception as e:
            logger.error("提取破产信息失败: %s", e)

        return bankruptcy

    # ── 辅助方法 ──────────────────────────────────────────

    async def _check_captcha(self, page: Page) -> bool:
        """检查页面是否出现验证码。"""
        for selector in self.captcha_indicators:
            try:
                element = await page.query_selector(selector)
                if element:
                    is_visible = await element.is_visible()
                    if is_visible:
                        return True
            except Exception:
                continue
        return False

    @staticmethod
    def _categorize_company_type(type_text: str) -> str:
        """将公司类型归类为模板所需格式。"""
        if not type_text:
            return "非上市公司"

        if any(kw in type_text for kw in ["股份有限", "上市公司"]):
            return "上市公司"
        elif any(kw in type_text for kw in ["全民所有", "国有"]):
            return "全民所有制"
        elif any(kw in type_text for kw in ["集体所有"]):
            return "集体所有制"
        elif any(kw in type_text for kw in ["合伙", "普通合伙", "有限合伙"]):
            return "合伙企业"
        elif any(kw in type_text for kw in ["有限责任", "有限公司"]):
            return "非上市公司"
        elif any(kw in type_text for kw in ["一人", "个人独资", "独资"]):
            return "非上市公司"
        else:
            return "非上市公司"
