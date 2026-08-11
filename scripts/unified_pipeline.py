#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
统一管道脚本 — 一站式债权分析报告生成。

工作流:
  1. 解析参数（公司名 + 债权信息）
  2. 浏览器自动化搜索（企查查 + 执行信息网 + 阿里资产）
  3. 聚合所有数据
  4. 生成 Word 报告

用法:
  python unified_pipeline.py --company "深圳市澜海创思系统有限公司"
  python unified_pipeline.py --company "XX公司" --principal 500 --interest 20 --expenses 3
  python unified_pipeline.py --company "XX公司" --output "E:/报告目录" --skip-browser
"""

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

# 确保项目根在 path 中
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.browser_manager import BrowserManager
from scripts.utils import setup_logging, now_iso, today_str, parse_amount_wan

logger = setup_logging("INFO")


# ═══════════════════════════════════════════════════════════
# 数据聚合
# ═══════════════════════════════════════════════════════════

class DataCollector:
    """收集并聚合所有来源的数据"""

    def __init__(self, company_name: str):
        self.company_name = company_name
        self.data: dict[str, Any] = {
            "meta": {
                "company_name": company_name,
                "analysis_date": today_str(),
                "sources": [],
                "warnings": [],
            },
            "company_basic_info": {},
            "shareholders": [],
            "risk_status": {},
            "execution_info": {},
            "auction_info": {},
            "debt_info": {},
        }

    def add_web_search_result(self, category: str, data: dict):
        """添加网页搜索结果"""
        self.data[category].update(data)
        source = data.get("data_source", "web_search")
        if source not in self.data["meta"]["sources"]:
            self.data["meta"]["sources"].append(source)

    def add_browser_result(self, json_path: str, source_name: str):
        """从浏览器爬虫 JSON 文件加载数据"""
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                result = json.load(f)
            if result.get("company_basic_info"):
                self.data["company_basic_info"].update(result["company_basic_info"])
            if result.get("shareholders"):
                self.data["shareholders"] = result["shareholders"]
            if result.get("risk_status"):
                self.data["risk_status"].update(result["risk_status"])
            if result.get("execution_cases"):
                self.data["execution_info"].update(result["execution_cases"])
            if result.get("auction"):
                self.data["auction_info"].update(result["auction"])
            if source_name not in self.data["meta"]["sources"]:
                self.data["meta"]["sources"].append(source_name)
            logger.info(f"已加载 {source_name} 数据")
        except FileNotFoundError:
            logger.warning(f"数据文件不存在: {json_path}")
        except Exception as e:
            logger.error(f"加载 {source_name} 失败: {e}")

    def set_debt_info(
        self,
        principal: float | None = None,
        interest: float | None = None,
        expenses: float | None = None,
        creditor: str = "",
        guarantors: str = "",
        cause: str = "",
        collateral: str = "",
    ):
        """设置用户提供的债权信息"""
        self.data["debt_info"] = {
            "principal_wan": principal,
            "interest_wan": interest,
            "expenses_wan": expenses,
            "total_wan": (principal or 0) + (interest or 0) + (expenses or 0) if principal else None,
            "creditor": creditor,
            "guarantors": guarantors,
            "cause_of_action": cause,
            "collateral_description": collateral,
        }
        self.data["meta"]["sources"].append("用户提供")

    def to_report_params(self) -> dict:
        """转换为 report_generator.generate_report() 所需的参数字典"""
        d = self.data
        di = d.get("debt_info", {})
        ci = d.get("company_basic_info", {})
        ri = d.get("risk_status", {})
        ei = d.get("execution_info", {})
        ai = d.get("auction_info", {})

        return {
            "company_name": self.company_name,
            "total_debt_wan": di.get("total_wan"),
            "principal_wan": di.get("principal_wan"),
            "interest_wan": di.get("interest_wan"),
            "expenses_wan": di.get("expenses_wan"),
            "creditor": di.get("creditor", ""),
            "debtor_company_type": ci.get("company_type_category") or "非上市公司",
            "debtor_status_tags": self._build_status_tags(),
            "debtor_registered_capital": self._fmt_wan(ci.get("registered_capital_wan")),
            "debtor_paid_capital": self._fmt_wan(ci.get("paid_capital_wan")),
            "debtor_unpaid_capital": self._fmt_wan(ci.get("unpaid_capital_wan")) or "0元",
            "debtor_is_one_person": ci.get("is_one_person_company", False),
            "debtor_shareholders": self._build_shareholders(),
            "guarantors": self._build_guarantors(di),
            "cause_of_action": di.get("cause_of_action", ""),
            "execution_case_number": ei.get("case_number", ""),
            "execution_court": ei.get("court", ""),
            "execution_subject_wan": di.get("total_wan"),
            "collateral_desc": self._build_collateral_desc(),
            "conclusion": "",  # 由外部填入
            "data_sources": ", ".join(d["meta"]["sources"]),
        }

    def _build_status_tags(self) -> list[str]:
        tags = []
        ci = self.data.get("company_basic_info", {})
        ri = self.data.get("risk_status", {})

        if ci.get("status"):
            tags.append(ci["status"])
        if ri.get("is_dishonest"):
            tags.append("失信")
        if ri.get("is_height_restricted_consumption"):
            tags.append("限高")
        if ri.get("is_abnormal_operation"):
            tags.append("经营异常")
        if ri.get("is_serious_illegal"):
            tags.append("严重违法")
        if self.data.get("execution_info", {}).get("case_number"):
            tags.append("被执行人")
        return tags

    def _fmt_wan(self, val) -> str:
        if val is None:
            return ""
        if val >= 10000:
            return f"{val/10000:.2f}亿元"
        return f"{val:.0f}万元"

    def _build_shareholders(self) -> list[dict]:
        sh_list = self.data.get("shareholders", [])
        if not sh_list:
            return []
        result = []
        for sh in sh_list[:5]:
            result.append({
                "name": sh.get("name", "?"),
                "ratio": f"{sh.get('share_percentage', '?')}%",
                "is_guarantor": False,
            })
        return result

    def _build_guarantors(self, di: dict) -> list[dict]:
        name = di.get("guarantors", "")
        if not name:
            return []
        return [{"name": name, "id_card": "【请补充】", "status_tags": []}]

    def _build_collateral_desc(self) -> str:
        di = self.data.get("debt_info", {})
        ai = self.data.get("auction_info", {})
        desc = di.get("collateral_description", "")
        if ai.get("prices_found"):
            desc += f" [拍卖数据已获取]"
        return desc or "【未知】"


# ═══════════════════════════════════════════════════════════
# 浏览器采集
# ═══════════════════════════════════════════════════════════

async def run_browser_scrapers(company_name: str) -> dict[str, str]:
    """运行浏览器爬虫，返回 {source_name: json_path}"""
    results = {}

    # 1. QCC 直连搜索
    logger.info("--- 企查查搜索 ---")
    try:
        from scripts.qcc_direct_scrape import main as qcc_main
        # qcc_direct_scrape 使用全局 COMPANY_NAME，需要临时修改
        import scripts.qcc_direct_scrape as qcc_mod
        qcc_mod.COMPANY_NAME = company_name
        await qcc_mod.main()
        # 找最新的 QCC 输出文件
        qcc_files = sorted(
            Path("output").glob(f"{company_name}_qcc_direct_*.json"),
            key=os.path.getmtime, reverse=True
        )
        if qcc_files:
            results["企查查"] = str(qcc_files[0])
    except Exception as e:
        logger.error(f"企查查搜索失败: {e}")

    # 2. 法院/执行/拍卖搜索
    logger.info("--- 法院/拍卖搜索 ---")
    try:
        from scripts.court_search import main as court_main
        await court_main()
        court_files = sorted(
            Path("output").glob("court_auction_search_*.json"),
            key=os.path.getmtime, reverse=True
        )
        if court_files:
            results["法院拍卖"] = str(court_files[0])
    except Exception as e:
        logger.error(f"法院/拍卖搜索失败: {e}")

    return results


# ═══════════════════════════════════════════════════════════
# 主流程
# ═══════════════════════════════════════════════════════════

async def run_pipeline(
    company_name: str,
    principal: float | None = None,
    interest: float | None = None,
    expenses: float | None = None,
    creditor: str = "",
    guarantors: str = "",
    cause: str = "",
    collateral: str = "",
    output_dir: str = r"D:\SJX\债权分析报告",
    skip_browser: bool = False,
) -> str:
    """执行完整管道，返回 Word 文件路径"""

    collector = DataCollector(company_name)

    # 1. 设置用户提供的债权信息
    collector.set_debt_info(
        principal=principal,
        interest=interest,
        expenses=expenses,
        creditor=creditor,
        guarantors=guarantors,
        cause=cause,
        collateral=collateral,
    )

    # 2. 浏览器自动化采集
    if not skip_browser:
        browser_results = await run_browser_scrapers(company_name)
        for source_name, json_path in browser_results.items():
            collector.add_browser_result(json_path, source_name)

    # 3. 保存聚合数据
    data_path = Path("output") / f"{company_name}_aggregated_{time.strftime('%Y%m%d_%H%M%S')}.json"
    data_path.parent.mkdir(parents=True, exist_ok=True)
    with open(data_path, "w", encoding="utf-8") as f:
        json.dump(collector.data, f, ensure_ascii=False, indent=2)
    logger.info(f"聚合数据已保存: {data_path}")

    # 4. 生成 Word 报告
    from scripts.report_generator import generate_report
    params = collector.to_report_params()
    params["output_dir"] = output_dir
    params["filename_suffix"] = "_自动生成"

    # 生成结论
    params["conclusion"] = _generate_conclusion(collector)

    filepath = generate_report(**params)
    return filepath


def _generate_conclusion(collector: DataCollector) -> str:
    """基于已有数据自动生成结论"""
    d = collector.data
    ci = d.get("company_basic_info", {})
    ri = d.get("risk_status", {})
    di = d.get("debt_info", {})
    ei = d.get("execution_info", {})
    ai = d.get("auction_info", {})

    total = di.get("total_wan") or 0
    principal = di.get("principal_wan") or 0

    lines = [
        "一、债权概况",
        f"债权总额{total:.2f}万元，其中本金{principal:.2f}万元。",
        "",
        "二、债务人状况",
        f"{collector.company_name}，注册资本{ci.get('registered_capital_wan', '?')}万元，"
        f"状态{ci.get('status', '?')}。",
    ]

    if ri.get("is_dishonest"):
        lines.append("企查查标注该企业存在失信记录。")
    if ri.get("is_abnormal_operation"):
        lines.append("企查查标注该企业经营异常。")

    lines.extend([
        "",
        "三、还款能力评估",
        "需结合保证人资产状况和抵押物处置情况综合评估。",
        "",
        "四、建议进一步尽调",
        "1. 查询中国执行信息公开网核实失信/限高状态。",
        "2. 确认抵押物处置回款金额及分配方案。",
        "3. 查询保证人名下其他资产。",
    ])

    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(
        description="债权分析报告 — 统一管道",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python unified_pipeline.py --company "深圳市澜海创思系统有限公司"
  python unified_pipeline.py --company "XX公司" --principal 500 --interest 20 --expenses 3
  python unified_pipeline.py --company "XX公司" --output "E:/报告" --skip-browser
        """,
    )
    parser.add_argument("--company", "-c", required=True, help="公司名称")
    parser.add_argument("--principal", type=float, help="本金（万元）")
    parser.add_argument("--interest", type=float, help="利息（万元）")
    parser.add_argument("--expenses", type=float, help="代垫费用（万元）")
    parser.add_argument("--creditor", default="", help="债权人/申请执行人")
    parser.add_argument("--guarantors", default="", help="保证人（逗号分隔）")
    parser.add_argument("--cause", default="", help="案由")
    parser.add_argument("--collateral", default="", help="抵押物描述")
    parser.add_argument("--output", "-o", default=r"D:\SJX\债权分析报告", help="输出目录")
    parser.add_argument("--skip-browser", action="store_true", help="跳过浏览器自动化")

    args = parser.parse_args()

    filepath = asyncio.run(run_pipeline(
        company_name=args.company,
        principal=args.principal,
        interest=args.interest,
        expenses=args.expenses,
        creditor=args.creditor,
        guarantors=args.guarantors,
        cause=args.cause,
        collateral=args.collateral,
        output_dir=args.output,
        skip_browser=args.skip_browser,
    ))

    print(f"\n报告已生成: {filepath}")
    return filepath


if __name__ == "__main__":
    main()
