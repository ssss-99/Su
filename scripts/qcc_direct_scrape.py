#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
直接通过 Playwright + Edge 搜索企查查公司页面，提取数据。
复用 browser_profiles/qcc 中的登录状态。
"""

import asyncio
import re
import json
import sys
import time
from pathlib import Path

# 添加项目路径
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.browser_manager import BrowserManager
from scripts.utils import (
    parse_amount_wan, normalize_case_number, human_delay,
    take_screenshot, setup_logging, now_iso,
)

logger = setup_logging("INFO")

COMPANY_NAME = "深圳市澜海创思系统有限公司"


async def main():
    manager = BrowserManager(
        headless=False,  # 可见模式，你可以看到浏览器操作
        profile_root="browser_profiles",
        channel="msedge",
    )
    await manager.start()

    result = {
        "company_basic_info": {},
        "shareholders": [],
        "risk_status": {},
        "execution_cases": {},
        "court_cases": {},
        "bankruptcy_info": {},
    }

    page = None
    try:
        # 获取企查查上下文
        context = await manager.get_or_create_context(
            site_name="qcc_direct",
            user_data_dir="qcc",
        )
        page = await context.new_page()

        # 方案1: 直接导航到搜索URL
        search_url = f"https://www.qcc.com/web/search?key={COMPANY_NAME}"
        logger.info(f"导航到: {search_url}")
        await page.goto(search_url, wait_until="domcontentloaded", timeout=30000)
        await human_delay(2.0, 4.0)

        # 截图看看当前页面
        await take_screenshot(page, "qcc_step1_search")

        # 获取页面文本
        page_text = await page.inner_text("body")
        logger.info(f"页面文本长度: {len(page_text)}")

        # 检查是否登录
        if "登录" in page_text[:500] or "请登录" in page_text[:500]:
            logger.warning("企查查未登录，请在浏览器中登录...")
            print("\n[!] 请在打开的Edge浏览器中登录企查查，等待30秒...")
            await asyncio.sleep(30)  # 给用户30秒在浏览器中手动操作
            await page.goto(search_url, wait_until="domcontentloaded", timeout=30000)
            await human_delay(2.0, 4.0)

        # 尝试点击第一个搜索结果
        selectors_to_try = [
            "a[class*='companyName']",
            "[class*='search-result'] a[class*='name']",
            "[class*='result-list'] a",
            ".company-list a",
            "a[href*='/firm/']",
            "a[href*='/company_getdetail']",
        ]

        clicked = False
        for sel in selectors_to_try:
            try:
                links = await page.query_selector_all(sel)
                logger.info(f"选择器 '{sel}': 找到 {len(links)} 个链接")
                for link in links:
                    text = (await link.inner_text()).strip()
                    href = await link.get_attribute("href") or ""
                    logger.info(f"  链接: '{text[:40]}' -> {href[:60]}")
                    if COMPANY_NAME[:4] in text or "澜海" in text or "创思" in text:
                        await link.click()
                        await page.wait_for_load_state("networkidle", timeout=30000)
                        await human_delay(2.0, 4.0)
                        clicked = True
                        logger.info(f"已点击: {text}")
                        break
                if clicked:
                    break
            except Exception as e:
                logger.info(f"选择器 '{sel}' 失败: {e}")

        if clicked:
            await take_screenshot(page, "qcc_step2_company_page")
            page_text = await page.inner_text("body")

            # ── 提取公司基础信息 ──
            info = {}
            patterns = {
                "official_name": r'(?:公司名称|企业名称)[：:]\s*(.+?)(?:\n|$)',
                "legal_representative": r'法定代表人[：:]\s*(.+?)(?:\n|$)',
                "registered_capital": r'注册资本[：:]\s*(.+?)(?:\n|$)',
                "paid_capital": r'实缴资本[：:]\s*(.+?)(?:\n|$)',
                "establishment_date": r'成立(?:日|时)[期间][：:]\s*(\d{4}-\d{2}-\d{2})',
                "unified_social_credit_code": r'统一社会信用代码[：:]\s*([A-Za-z0-9]+)',
                "status": r'(?:经营)?状态[：:]\s*(.+?)(?:\n|$)',
                "company_type": r'(?:公司)?类型[：:]\s*(.+?)(?:\n|$)',
                "registration_authority": r'登记机关[：:]\s*(.+?)(?:\n|$)',
                "address": r'(?:注册)?地址[：:]\s*(.+?)(?:\n|$)',
                "business_scope": r'经营范围[：:]\s*(.+?)(?:\n(?!\S+[：:])|$)',
            }
            for key, pat in patterns.items():
                m = re.search(pat, page_text)
                if m:
                    info[key] = m.group(1).strip()[:200]

            if info.get("registered_capital"):
                info["registered_capital_wan"] = parse_amount_wan(info["registered_capital"])
            if info.get("paid_capital"):
                info["paid_capital_wan"] = parse_amount_wan(info["paid_capital"])

            info["data_source"] = "企查查"
            info["fetch_time"] = now_iso()
            info["page_url"] = page.url
            result["company_basic_info"] = info

            # ── 提取风险信息 ──
            risk = {
                "is_dishonest": "失信" in page_text,
                "is_height_restricted_consumption": "限高" in page_text or "限制高消费" in page_text,
                "is_abnormal_operation": "经营异常" in page_text,
                "is_serious_illegal": "严重违法" in page_text,
                "data_source": "企查查",
            }
            result["risk_status"] = risk

            # 破产
            bankruptcy = {"has_bankruptcy": False, "bankruptcy_type": None}
            for kw, bt in [("破产清算", "破产清算"), ("破产重整", "破产重整"),
                           ("预重整", "预破产重整"), ("破产和解", "破产和解")]:
                if kw in page_text:
                    bankruptcy["has_bankruptcy"] = True
                    bankruptcy["bankruptcy_type"] = bt
                    break
            result["bankruptcy_info"] = bankruptcy

            # ── 提取股东信息 ──
            shareholders = []
            # 查找包含百分比的股东行
            for line in page_text.split("\n"):
                line = line.strip()
                m = re.search(r'(.+?)\s+(\d+\.?\d*)\s*%', line)
                if m and len(m.group(1)) > 1 and m.group(1) not in ("", "比例", "占比"):
                    name = m.group(1).strip()
                    if "股东" not in name and "序号" not in name:
                        shareholders.append({
                            "name": name,
                            "share_percentage": float(m.group(2)),
                            "data_source": "企查查",
                        })
            result["shareholders"] = shareholders[:10]

            # ── 尝试提取终本案件 ──
            fc_cases = []
            # 终本案件数
            fc_count = 0
            fc_unpaid = None

            # 尝试点击终本案件标签
            fc_tabs = ["text=终本案件", "text=终本", "a:has-text('终本')", "span:has-text('终本')"]
            for tab_sel in fc_tabs:
                try:
                    tab = await page.query_selector(tab_sel)
                    if tab:
                        await tab.click()
                        await human_delay(2.0, 3.0)
                        await page.wait_for_load_state("networkidle", timeout=15000)
                        break
                except Exception:
                    continue

            fc_text = await page.inner_text("body")
            m = re.search(r'终本.*?(\d+)\s*(?:件|案)', fc_text)
            if m:
                fc_count = int(m.group(1))
            m = re.search(r'未履行(?:金额)?[：:]\s*(\d+\.?\d*)\s*(?:万|元)', fc_text)
            if m:
                fc_unpaid = parse_amount_wan(m.group(0))

            result["execution_cases"] = {
                "total_cases": fc_count,
                "final_closure_cases": {
                    "count": fc_count,
                    "total_unpaid_wan": fc_unpaid,
                    "cases": fc_cases,
                },
                "data_source": "企查查",
            }

            logger.info(f"\n{'='*60}")
            logger.info(f"公司: {info.get('official_name', COMPANY_NAME)}")
            logger.info(f"法人: {info.get('legal_representative', '?')}")
            logger.info(f"注册资本: {info.get('registered_capital', '?')}")
            logger.info(f"状态: {info.get('status', '?')}")
            logger.info(f"类型: {info.get('company_type', '?')}")
            logger.info(f"失信: {risk['is_dishonest']} | 限高: {risk['is_height_restricted_consumption']}")
            logger.info(f"经营异常: {risk['is_abnormal_operation']} | 严重违法: {risk['is_serious_illegal']}")
            logger.info(f"破产: {bankruptcy['bankruptcy_type'] or '无'}")
            logger.info(f"股东: {len(shareholders)} 个")
            logger.info(f"终本案件: {fc_count} 件, 未履行: {fc_unpaid or '?'}万元")
            logger.info(f"{'='*60}")

        else:
            logger.error("未找到公司链接，请手动在浏览器中点击公司名称")
            await take_screenshot(page, "qcc_need_manual")
            print("\n[!] 未找到公司链接。请在浏览器中手动点击公司，然后按 Enter 继续...")
            asyncio.sleep(30)  # 给用户30秒在浏览器中手动操作
            page_text = await page.inner_text("body")
            # 简化提取
            result["company_basic_info"] = {"page_text_snippet": page_text[:2000], "page_url": page.url}

    except Exception as e:
        logger.error(f"错误: {e}")
        if page:
            await take_screenshot(page, "qcc_error")
    finally:
        # 保存提取结果
        output_path = Path("output") / f"{COMPANY_NAME}_qcc_direct_{time.strftime('%Y%m%d_%H%M%S')}.json"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        logger.info(f"结果已保存: {output_path}")
        print(f"\nDATA_FILE={output_path}")

        await manager.close()


if __name__ == "__main__":
    asyncio.run(main())
