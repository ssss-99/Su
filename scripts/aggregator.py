# -*- coding: utf-8 -*-
"""
数据聚合器：合并多个数据源的结果，按优先级去重和消解冲突。

优先级矩阵（权威性从高到低）：
  公司基本信息:     GSXT > 企查查 > 天眼查 > 启信宝
  股东信息:         GSXT > 企查查 > 天眼查
  失信/执行:        执行信息公开网 > 企查查 > 天眼查
  裁判文书:         裁判文书网 > 北大法宝 > 企查查 > 无讼
  破产:            破产重整信息网 > 企查查 > 天眼查
  抵押/拍卖:        阿里资产 > 京东资产 > 诉讼资产网 > AMC
"""

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from .scrapers.base_scraper import ScraperResult, ScraperStatus

logger = logging.getLogger("debt_analysis")

# ── 数据源优先级 ──────────────────────────────────────────

SOURCE_PRIORITY = {
    # 公司基础信息
    "company_basic_info": [
        "国家企业信用信息公示系统",  # Priority 1
        "企查查",                      # Priority 2
        "天眼查",                      # Priority 3
        "启信宝",                      # Priority 3
    ],
    # 股东信息
    "shareholders": [
        "国家企业信用信息公示系统",
        "企查查",
        "天眼查",
    ],
    # 风险状态
    "risk_status": [
        "中国执行信息公开网",
        "企查查",
        "天眼查",
    ],
    # 司法案件
    "court_cases": [
        "中国裁判文书网",
        "北大法宝",
        "企查查",
        "无讼案例",
    ],
    # 执行案件
    "execution_cases": [
        "中国执行信息公开网",
        "企查查",
        "天眼查",
    ],
    # 破产信息
    "bankruptcy_info": [
        "全国企业破产重整案件信息网",
        "企查查",
        "天眼查",
    ],
    # 抵押/拍卖
    "collateral": [
        "阿里资产",
        "京东资产",
        "人民法院诉讼资产网",
        "东方资产",
        "长城资产",
        "信达资产",
        "中信金融资产",
    ],
}


class Aggregator:
    """数据聚合器"""

    def __init__(self, company_name: str):
        self.company_name = company_name
        self.results: list[ScraperResult] = []

    def add_result(self, result: ScraperResult):
        """添加一个爬虫结果。"""
        self.results.append(result)

    def aggregate(self) -> dict[str, Any]:
        """
        合并所有爬虫结果，生成最终的结构化 JSON。
        合并策略：
        1. 按数据类别分组
        2. 每个类别按优先级选择最佳数据
        3. 冲突字段优先使用高优先级来源的值
        4. 记录所有数据来源和失败原因
        """
        output: dict[str, Any] = {
            "meta": {
                "analysis_date": datetime.now().strftime("%Y-%m-%d"),
                "company_name_query": self.company_name,
                "execution_time_seconds": sum(
                    r.execution_time_s for r in self.results
                ),
                "sources_succeeded": [],
                "sources_failed": [],
                "warnings": [],
            },
            "company_basic_info": {},
            "shareholders": [],
            "risk_status": {},
            "bankruptcy_info": {},
            "execution_cases": {},
            "court_cases": {},
            "collateral": {
                "mortgaged_properties": [],
                "pledged_properties": [],
                "chattel_mortgages": [],
            },
            "amc_records": {},
            "related_parties": {},
        }

        # 统计成功/失败来源
        for r in self.results:
            if r.is_success:
                output["meta"]["sources_succeeded"].append(r.scraper_name)
            else:
                output["meta"]["sources_failed"].append({
                    "name": r.scraper_name,
                    "status": r.status.value,
                    "errors": r.errors,
                })
            output["meta"]["warnings"].extend(r.warnings)

        # ── 合并各数据类别 ──

        # 1. 公司基础信息
        output["company_basic_info"] = self._merge_company_info()

        # 2. 股东信息
        output["shareholders"] = self._merge_shareholders()

        # 3. 风险状态
        output["risk_status"] = self._merge_risk_status()

        # 4. 司法案件
        output["court_cases"] = self._merge_court_cases()

        # 5. 执行案件
        output["execution_cases"] = self._merge_execution_cases()

        # 6. 破产信息
        output["bankruptcy_info"] = self._merge_bankruptcy_info()

        # 7. 抵押/拍卖
        output["collateral"] = self._merge_collateral()

        return output

    def _get_results_for_category(self, category: str) -> list[ScraperResult]:
        """获取包含指定类别数据的结果列表，按优先级排序。"""
        priority_list = SOURCE_PRIORITY.get(category, [])
        relevant = []

        # 先按优先级排序
        for source_name in priority_list:
            for r in self.results:
                if r.scraper_name == source_name and r.is_success and r.has_data:
                    relevant.append(r)

        # 添加不在优先级列表中的成功结果
        for r in self.results:
            if r not in relevant and r.is_success and r.has_data:
                relevant.append(r)

        return relevant

    def _merge_company_info(self) -> dict[str, Any]:
        """合并公司基础信息。"""
        merged: dict[str, Any] = {}
        results = self._get_results_for_category("company_basic_info")

        for r in results:
            info = r.data.get("company_basic_info", {})
            if not info:
                continue

            # 对于空字段，用当前来源的值填充
            for key, value in info.items():
                if key not in merged or merged[key] is None:
                    if value is not None:
                        merged[key] = value

        if not merged:
            merged["data_source"] = "无"
        else:
            # 标注数据来源
            sources = [r.scraper_name for r in results if r.data.get("company_basic_info")]
            merged["data_source"] = ", ".join(sources)

        return merged

    def _merge_shareholders(self) -> list[dict[str, Any]]:
        """合并股东信息。"""
        results = self._get_results_for_category("shareholders")

        # 取第一个有股东数据的来源
        for r in results:
            shareholders = r.data.get("shareholders", [])
            if shareholders:
                return shareholders

        return []

    def _merge_risk_status(self) -> dict[str, Any]:
        """合并风险状态。"""
        merged: dict[str, Any] = {
            "is_dishonest": False,
            "dishonesty_cases": [],
            "is_height_restricted_consumption": False,
            "height_restriction_cases": [],
            "is_abnormal_operation": False,
            "abnormal_operation_records": [],
            "is_serious_illegal": False,
            "administrative_penalties": [],
            "data_source": "",
        }

        results = self._get_results_for_category("risk_status")
        sources = []

        for r in results:
            risk = r.data.get("risk_status", {})
            if not risk:
                continue
            sources.append(r.scraper_name)

            # OR 合并：任一来源报告了风险则为 True
            for bool_key in [
                "is_dishonest",
                "is_height_restricted_consumption",
                "is_abnormal_operation",
                "is_serious_illegal",
            ]:
                if risk.get(bool_key, False):
                    merged[bool_key] = True

            # 数字字段取最大值
            for count_key in [
                "dishonesty_count",
                "height_restriction_count",
                "abnormal_operation_count",
                "administrative_penalty_count",
            ]:
                v = risk.get(count_key, 0)
                if v and v > merged.get(count_key, 0):
                    merged[count_key] = v

        merged["data_source"] = ", ".join(sources) if sources else "无"
        return merged

    def _merge_court_cases(self) -> dict[str, Any]:
        """合并司法案件，按案号去重。"""
        merged: dict[str, Any] = {
            "total_cases": 0,
            "cases": [],
            "data_source": "",
        }

        results = self._get_results_for_category("court_cases")
        seen_case_numbers: set[str] = set()
        sources = []

        for r in results:
            cases_data = r.data.get("court_cases", {})
            if not cases_data:
                continue
            sources.append(r.scraper_name)

            for case in cases_data.get("cases", []):
                case_no = case.get("case_number", "")
                if case_no and case_no in seen_case_numbers:
                    # 已存在，合并补充字段
                    for existing in merged["cases"]:
                        if existing.get("case_number") == case_no:
                            for k, v in case.items():
                                if k not in existing or existing[k] is None:
                                    existing[k] = v
                            break
                elif case_no:
                    seen_case_numbers.add(case_no)
                    merged["cases"].append(case)
                else:
                    # 没有案号也添加
                    merged["cases"].append(case)

        merged["total_cases"] = len(merged["cases"])
        merged["data_source"] = ", ".join(sources) if sources else "无"

        return merged

    def _merge_execution_cases(self) -> dict[str, Any]:
        """合并执行案件信息。"""
        merged: dict[str, Any] = {
            "total_cases": 0,
            "total_subject_wan": None,
            "total_unpaid_wan": None,
            "final_closure_cases": {
                "count": 0,
                "total_unpaid_wan": 0.0,
                "cases": [],
            },
            "data_source": "",
        }

        results = self._get_results_for_category("execution_cases")
        seen_case_numbers: set[str] = set()
        sources = []

        for r in results:
            exec_data = r.data.get("execution_cases", {})
            if not exec_data:
                continue
            sources.append(r.scraper_name)

            fc_data = exec_data.get("final_closure_cases", {})
            if fc_data:
                # 取最大的未履行金额
                unpaid = fc_data.get("total_unpaid_wan") or 0
                if unpaid > (merged["final_closure_cases"]["total_unpaid_wan"] or 0):
                    merged["final_closure_cases"]["total_unpaid_wan"] = unpaid

                # 合并案件列表，按案号去重
                for case in fc_data.get("cases", []):
                    case_no = case.get("case_number", "")
                    if case_no and case_no not in seen_case_numbers:
                        seen_case_numbers.add(case_no)
                        merged["final_closure_cases"]["cases"].append(case)
                    elif not case_no:
                        merged["final_closure_cases"]["cases"].append(case)

                merged["final_closure_cases"]["count"] = len(
                    merged["final_closure_cases"]["cases"]
                )

        merged["data_source"] = ", ".join(sources) if sources else "无"
        return merged

    def _merge_bankruptcy_info(self) -> dict[str, Any]:
        """合并破产信息。"""
        merged: dict[str, Any] = {
            "has_bankruptcy": False,
            "bankruptcy_type": None,
            "bankruptcy_cases": [],
            "data_source": "",
        }

        results = self._get_results_for_category("bankruptcy_info")
        sources = []

        for r in results:
            bk = r.data.get("bankruptcy_info", {})
            if not bk:
                continue
            sources.append(r.scraper_name)

            if bk.get("has_bankruptcy"):
                merged["has_bankruptcy"] = True
                if not merged["bankruptcy_type"]:
                    merged["bankruptcy_type"] = bk.get("bankruptcy_type")
            bk_cases = bk.get("bankruptcy_cases", [])
            if bk_cases:
                merged["bankruptcy_cases"].extend(bk_cases)

        merged["data_source"] = ", ".join(sources) if sources else "无"
        return merged

    def _merge_collateral(self) -> dict[str, Any]:
        """合并抵押/拍卖信息。"""
        merged: dict[str, Any] = {
            "mortgaged_properties": [],
            "pledged_properties": [],
            "chattel_mortgages": [],
            "data_source": "",
        }

        results = self._get_results_for_category("collateral")
        sources = []

        for r in results:
            coll = r.data.get("collateral", {})
            if not coll:
                continue
            sources.append(r.scraper_name)

            for prop_type in ["mortgaged_properties", "pledged_properties", "chattel_mortgages"]:
                props = coll.get(prop_type, [])
                if props:
                    merged.setdefault(prop_type, []).extend(props)

        merged["data_source"] = ", ".join(sources) if sources else "无"
        return merged

    def save_to_file(self, output_dir: str = "output") -> str:
        """聚合数据并保存为 JSON 文件。"""
        data = self.aggregate()
        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)

        safe_name = self.company_name.replace("/", "_").replace("\\", "_")[:50]
        date_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"{safe_name}_{date_str}.json"
        filepath = output_path / filename

        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        logger.info("聚合结果已保存: %s", filepath)
        return str(filepath)
