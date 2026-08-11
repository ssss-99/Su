#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
全网站搜索脚本 — 覆盖所有可通过浏览器自动搜索的网站。

用法（通过命令行参数指定搜索目标）:
  python full_site_search.py --company "智宏达" --guarantor "饶晓华" --guarantor2 "郑启" --collateral "市政生活区17栋202"
"""

import argparse, asyncio, sys, json, re, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.browser_manager import BrowserManager
from scripts.utils import human_delay, take_screenshot, setup_logging

logger = setup_logging("INFO")

# ═══════════════════════════════════════════════════════════
# 网站配置
# ═══════════════════════════════════════════════════════════

SITES = {
    # --- 执行/司法类 ---
    "zxgk1": {
        "name": "中国执行信息公开网-保证人1",
        "url": "https://zxgk.court.gov.cn/",
        "keyword_field": "guarantor1",
        "timeout": 90000,
    },
    "zxgk2": {
        "name": "中国执行信息公开网-保证人2",
        "url": "https://zxgk.court.gov.cn/",
        "keyword_field": "guarantor2",
        "timeout": 90000,
    },
    "rmfygg": {
        "name": "人民法院公告网",
        "url": "https://rmfygg.court.gov.cn/",
        "keyword_field": "company",
        "timeout": 60000,
    },
    "pccz": {
        "name": "全国企业破产重整案件信息网",
        "url": "https://pccz.court.gov.cn/pcajxxw/index/xxwsy",
        "keyword_field": "company",
        "timeout": 60000,
    },
    "sz_bankruptcy": {
        "name": "深圳个人破产案件信息网",
        "url": "https://birp.szcourt.gov.cn/pcczajxxw/gpHome/index",
        "keyword_field": "guarantor1",
        "timeout": 60000,
    },

    # --- 拍卖/资产类 ---
    "jd_auction": {
        "name": "京东资产",
        "url": "https://auction.jd.com/sifa.html",
        "keyword_field": "collateral",
        "timeout": 60000,
    },
    "rmfy_asset": {
        "name": "人民法院诉讼资产网",
        "url": "https://www.rmfysszc.gov.cn/",
        "keyword_field": "collateral",
        "timeout": 60000,
    },

    # --- 动产/产权类 ---
    "zhongdeng": {
        "name": "动产融资统一登记公示系统",
        "url": "https://www.zhongdengwang.org.cn/",
        "keyword_field": "company",
        "timeout": 60000,
    },
    "sotcbb": {
        "name": "深圳联合产权交易所",
        "url": "https://www.sotcbb.com/",
        "keyword_field": "company",
        "timeout": 60000,
    },
    "csuaee": {
        "name": "南方联合产权交易中心",
        "url": "https://www.csuaee.com.cn/home.html",
        "keyword_field": "company",
        "timeout": 60000,
    },

    # --- 房产评估 ---
    "szpgzx": {
        "name": "房产评估价格查询系统",
        "url": "https://www.szpgzx.com/pgjcxApp/cx.jsp",
        "keyword_field": None,  # 不需要搜索，查看首页即可
        "timeout": 30000,
    },
}


async def search_site(page, site_config, keywords):
    """通用搜索一个网站，返回结构化结果"""
    name = site_config["name"]
    url = site_config["url"]
    kf = site_config.get("keyword_field")
    keyword = keywords.get(kf, "") if kf else ""
    timeout = site_config.get("timeout", 60000)

    result = {
        "site": name,
        "url": url,
        "keyword": keyword,
        "searchable": False,
        "has_results": False,
        "details": "",
    }

    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=timeout)
        await human_delay(2.0, 4.0)
        page_text = await page.inner_text("body")
        result["text_length"] = len(page_text)

        if not keyword:
            result["searchable"] = False
            result["details"] = f"页面加载成功({len(page_text)}字)，无需搜索"
            await take_screenshot(page, f'{name.replace(" ", "_")}')
            return result

        # Find search input
        search_input = None
        inputs = await page.query_selector_all("input")
        for inp in inputs:
            try:
                t = await inp.get_attribute("type") or ""
                if t in ("text", "search", ""):
                    placeholder = await inp.get_attribute("placeholder") or ""
                    if "验证码" not in placeholder:
                        search_input = inp
                        break
            except:
                continue

        if search_input:
            try:
                await search_input.fill(keyword)
                await human_delay(1.0, 2.0)
                await search_input.press("Enter")
                await page.wait_for_load_state("networkidle", timeout=30000)
                await human_delay(2.0, 4.0)
                search_text = await page.inner_text("body")
                result["searchable"] = True
                result["search_text_length"] = len(search_text)
                result["keyword_found_in_results"] = keyword in search_text
                result["snippet"] = search_text[:1500]

                # Detect meaningful results
                no_result_indicators = ["未查询到", "暂无数据", "没有找到", "无相关", "0条"]
                result["has_results"] = (
                    keyword in search_text and
                    not any(ind in search_text[:500] for ind in no_result_indicators)
                )

                await take_screenshot(page, f'{name.replace(" ", "_")}_result')
            except Exception as e:
                result["searchable"] = False
                result["error"] = f"搜索填充失败: {str(e)[:150]}"
        else:
            result["searchable"] = False
            result["details"] = "未找到搜索框(可能需登录或验证码)"
            result["snippet"] = page_text[:500]
            await take_screenshot(page, f'{name.replace(" ", "_")}_nosearch')

    except Exception as e:
        result["error"] = str(e)[:300]
        try:
            await take_screenshot(page, f'{name.replace(" ", "_")}_error')
        except:
            pass

    return result


async def run_full_search(company, guarantor1, guarantor2, collateral):
    """执行全网站搜索"""
    keywords = {
        "company": company,
        "guarantor1": guarantor1,
        "guarantor2": guarantor2,
        "collateral": collateral,
    }

    manager = BrowserManager(headless=False, profile_root="browser_profiles", channel="msedge")
    await manager.start()

    all_results = {
        "search_params": keywords,
        "sites": {},
    }
    page = None

    try:
        context = await manager.get_or_create_context(site_name="full_search", user_data_dir="full_search")
        page = await context.new_page()

        for i, (site_key, site_config) in enumerate(SITES.items()):
            logger.info(f"[{i+1}/{len(SITES)}] {site_config['name']}")
            all_results["sites"][site_key] = await search_site(page, site_config, keywords)
            await human_delay(1.0, 2.0)

    except Exception as e:
        logger.error(f"主流程异常: {e}")
    finally:
        if page:
            await page.close()
        await manager.close()

        output_path = Path("output") / f"full_site_search_{time.strftime('%Y%m%d_%H%M%S')}.json"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(all_results, f, ensure_ascii=False, indent=2)
        print(f"DATA_FILE={output_path}")

    return all_results


def print_summary(results):
    """打印搜索摘要"""
    sites = results.get("sites", {})
    print("\n" + "=" * 60)
    print("全网站搜索摘要")
    print("=" * 60)
    for key, r in sites.items():
        name = r.get("site", key)
        if r.get("error"):
            print(f"  [FAIL] {name}: {r['error'][:60]}")
        elif r.get("has_results"):
            print(f"  [FOUND] {name}: results found")
        elif r.get("searchable"):
            print(f"  [NONE] {name}: no records")
        else:
            print(f"  [SKIP] {name}: cannot auto-search ({r.get('details', '?')[:40]})")
    print("=" * 60)


# ═══════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(description="全网站搜索")
    parser.add_argument("--company", required=True, help="公司名称(简称)")
    parser.add_argument("--guarantor1", default="", help="保证人1姓名")
    parser.add_argument("--guarantor2", default="", help="保证人2姓名")
    parser.add_argument("--collateral", default="", help="抵押物地址关键词")
    args = parser.parse_args()

    results = asyncio.run(run_full_search(
        company=args.company,
        guarantor1=args.guarantor1,
        guarantor2=args.guarantor2,
        collateral=args.collateral,
    ))

    print_summary(results)
    return results


if __name__ == "__main__":
    main()
