#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
直连搜索三个司法/拍卖网站：
1. 中国执行信息公开网 - 搜索庞晰的失信/限高/被执行人信息
2. 中国裁判文书网 - 搜索 (2025)粤0303执6957号 判决详情
3. 阿里资产 - 搜索世纪春城6栋A座2单元203 拍卖成交价
"""

import asyncio
import re
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.browser_manager import BrowserManager
from scripts.utils import human_delay, take_screenshot, setup_logging

logger = setup_logging("INFO")


async def search_zxgk(page, name="庞晰"):
    """搜索中国执行信息公开网"""
    logger.info("=== [1/3] 中国执行信息公开网 ===")
    result = {"被执行人": [], "失信": [], "限高": []}

    try:
        await page.goto("https://zxgk.court.gov.cn/", wait_until="domcontentloaded", timeout=60000)
        await human_delay(3.0, 5.0)

        # Take screenshot
        await take_screenshot(page, "zxgk_home")

        page_text = await page.inner_text("body")
        logger.info(f"页面加载完成，文本长度: {len(page_text)}")

        # Search for company
        search_input = await page.query_selector("input[type='text'], input[name*='search'], input[placeholder*='查询']")
        if not search_input:
            # Try finding any input
            inputs = await page.query_selector_all("input")
            for inp in inputs:
                try:
                    placeholder = await inp.get_attribute("placeholder") or ""
                    input_type = await inp.get_attribute("type") or ""
                    if input_type in ("text", "search", "") and "验证码" not in placeholder:
                        search_input = inp
                        break
                except:
                    continue

        if search_input:
            await search_input.fill(name)
            await human_delay(1.0, 2.0)

            # Find and click search button
            buttons = await page.query_selector_all("button, input[type='submit'], .search-btn, [class*='search']")
            clicked = False
            for btn in buttons:
                try:
                    text = (await btn.inner_text()).strip()
                    if text in ("搜索", "查询", "提交", "Search"):
                        await btn.click()
                        clicked = True
                        break
                except:
                    continue
            if not clicked:
                await search_input.press("Enter")

            await page.wait_for_load_state("networkidle", timeout=30000)
            await human_delay(3.0, 5.0)
            await take_screenshot(page, "zxgk_search_result")

            page_text = await page.inner_text("body")
            logger.info(f"搜索结果文本长度: {len(page_text)}")

            # Extract key info
            if "被执行人" in page_text:
                result["page_has_results"] = True
                # Extract case numbers
                case_nos = re.findall(r'[（(]\d{4}[）)]\S*?执\S*?\d+号', page_text)
                result["case_numbers"] = list(set(case_nos))[:10]
                logger.info(f"找到案号: {result['case_numbers']}")
            else:
                result["page_has_results"] = False
                logger.info("搜索未找到执行记录")

            # Check for specific status indicators
            result["has_dishonesty"] = "失信" in page_text
            result["has_height_limit"] = "限制消费" in page_text or "限高" in page_text
            result["raw_snippet"] = page_text[:1000]
        else:
            result["error"] = "未找到搜索框"
            await take_screenshot(page, "zxgk_no_search")

    except Exception as e:
        result["error"] = str(e)
        logger.error(f"执行信息网搜索失败: {e}")
        await take_screenshot(page, "zxgk_error")

    return result


async def search_wenshu(page, case_no="(2025)粤0303执6957号"):
    """搜索中国裁判文书网"""
    logger.info("=== [2/3] 中国裁判文书网 ===")
    result = {}

    try:
        await page.goto("https://wenshu.court.gov.cn/", wait_until="domcontentloaded", timeout=60000)
        await human_delay(3.0, 5.0)
        await take_screenshot(page, "wenshu_home")

        page_text = await page.inner_text("body")
        logger.info(f"裁判文书网加载完成，文本长度: {len(page_text)}")

        # Check for CAPTCHA
        if "验证码" in page_text[:500] or "安全验证" in page_text[:500]:
            result["blocked"] = True
            result["reason"] = "验证码拦截"
            logger.warning("裁判文书网验证码拦截")
            await take_screenshot(page, "wenshu_captcha")
            return result

        # Search
        search_input = await page.query_selector("input[type='text'], input[placeholder*='搜索'], #searchKey")
        if not search_input:
            inputs = await page.query_selector_all("input")
            for inp in inputs:
                try:
                    input_type = await inp.get_attribute("type") or ""
                    if input_type in ("text", "search", ""):
                        search_input = inp
                        break
                except:
                    continue

        if search_input:
            await search_input.fill(case_no)
            await human_delay(1.0, 2.0)

            buttons = await page.query_selector_all("button, input[type='submit']")
            clicked = False
            for btn in buttons:
                try:
                    text = (await btn.inner_text()).strip()
                    if text in ("搜索", "查询", "检索"):
                        await btn.click()
                        clicked = True
                        break
                except:
                    continue
            if not clicked:
                await search_input.press("Enter")

            await page.wait_for_load_state("networkidle", timeout=30000)
            await human_delay(3.0, 5.0)
            await take_screenshot(page, "wenshu_search_result")

            page_text = await page.inner_text("body")
            logger.info(f"搜索结果文本长度: {len(page_text)}")

            # Extract info
            result["page_text_snippet"] = page_text[:2000]
            result["has_results"] = len(page_text) > 200 and case_no[:6] in page_text
        else:
            result["error"] = "未找到搜索框"

    except Exception as e:
        result["error"] = str(e)
        logger.error(f"裁判文书网搜索失败: {e}")
        await take_screenshot(page, "wenshu_error")

    return result


async def search_auction(page, keyword="世纪春城6栋A座2单元203"):
    """搜索阿里资产拍卖"""
    logger.info("=== [3/3] 阿里资产 ===")
    result = {}

    try:
        await page.goto("https://sf.taobao.com/", wait_until="domcontentloaded", timeout=60000)
        await human_delay(3.0, 5.0)
        await take_screenshot(page, "alibaba_auction_home")

        page_text = await page.inner_text("body")
        logger.info(f"阿里资产加载完成，文本长度: {len(page_text)}")

        # Search for the property
        search_input = await page.query_selector("input[type='text'], input[placeholder*='搜索'], input[name*='search']")
        if not search_input:
            inputs = await page.query_selector_all("input")
            for inp in inputs:
                try:
                    input_type = await inp.get_attribute("type") or ""
                    if input_type in ("text", "search", ""):
                        search_input = inp
                        break
                except:
                    continue

        if search_input:
            await search_input.fill(keyword)
            await human_delay(1.0, 2.0)

            buttons = await page.query_selector_all("button, input[type='submit'], [class*='search-btn']")
            clicked = False
            for btn in buttons:
                try:
                    text = (await btn.inner_text()).strip()
                    if text in ("搜索", "查询"):
                        await btn.click()
                        clicked = True
                        break
                except:
                    continue
            if not clicked:
                await search_input.press("Enter")

            await page.wait_for_load_state("networkidle", timeout=30000)
            await human_delay(3.0, 5.0)
            await take_screenshot(page, "alibaba_auction_result")

            page_text = await page.inner_text("body")
            logger.info(f"搜索结果文本长度: {len(page_text)}")

            # Extract price info
            prices = re.findall(r'(\d+[\d,]*\.?\d*)\s*(?:万|元)', page_text)
            result["prices_found"] = prices[:20]
            result["page_snippet"] = page_text[:2000]
            result["has_results"] = "世纪春城" in page_text or "203" in page_text
        else:
            result["error"] = "未找到搜索框"

    except Exception as e:
        result["error"] = str(e)
        logger.error(f"阿里资产搜索失败: {e}")
        await take_screenshot(page, "alibaba_error")

    return result


async def main():
    manager = BrowserManager(
        headless=False,
        profile_root="browser_profiles",
        channel="msedge",
    )
    await manager.start()

    results = {}
    page = None

    try:
        context = await manager.get_or_create_context(
            site_name="court_search",
            user_data_dir="court_search",
        )
        page = await context.new_page()

        # 1. Search execution info
        results["zxgk"] = await search_zxgk(page)
        await human_delay(2.0, 4.0)

        # 2. Search court judgments
        results["wenshu"] = await search_wenshu(page)
        await human_delay(2.0, 4.0)

        # 3. Search auction
        results["auction"] = await search_auction(page)

    except Exception as e:
        logger.error(f"主流程异常: {e}")
    finally:
        # Save results
        output_path = Path("output") / f"court_auction_search_{time.strftime('%Y%m%d_%H%M%S')}.json"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
        logger.info(f"结果已保存: {output_path}")
        print(f"\nDATA_FILE={output_path}")

        await manager.close()


if __name__ == "__main__":
    asyncio.run(main())
