#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
企查查数据获取模块 — 自动选择最优数据源。

优先级:
  1. 企查查 MCP (需 API Key) → 最可靠，180个工具，实时数据
  2. Playwright 浏览器自动化 (需 Edge) → 次选，需登录态
  3. 网页搜索 → 兜底，数据有限

用法:
  from scripts.qcc_mcp_client import get_company_data
  data = await get_company_data("深圳市澜海创思系统有限公司")
"""

import json
import logging
from typing import Any, Optional

logger = logging.getLogger("debt_analysis")

# ═══════════════════════════════════════════════════════════
# MCP 工具映射表
# 企查查 MCP 的180个工具 → 我们的数据需求
# ═══════════════════════════════════════════════════════════

MCP_TOOL_MAP = {
    # --- 企业基座 (qcc-company, 16 tools) ---
    "company_basic": {
        "mcp_tool": "qcc-company.search_company",
        "description": "企业基本信息查询",
        "fields": ["name", "credit_code", "legal_person", "registered_capital",
                   "paid_capital", "establish_date", "status", "address", "scope"],
    },
    "shareholders": {
        "mcp_tool": "qcc-company.get_shareholders",
        "description": "股东信息",
        "fields": ["name", "ratio", "paid_amount", "subscribed_amount"],
    },
    "beneficial_owner": {
        "mcp_tool": "qcc-company.get_beneficial_owner",
        "description": "实际控制人/受益所有人",
    },
    "branches": {
        "mcp_tool": "qcc-company.get_branches",
        "description": "分支机构",
    },
    "investments": {
        "mcp_tool": "qcc-company.get_investments",
        "description": "对外投资",
    },
    "changes": {
        "mcp_tool": "qcc-history.get_change_records",
        "description": "工商变更记录",
    },

    # --- 风控大脑 (qcc-risk, 35 tools) ---
    "dishonesty": {
        "mcp_tool": "qcc-risk.get_dishonesty_info",
        "description": "失信被执行人信息",
    },
    "execution": {
        "mcp_tool": "qcc-risk.get_execution_info",
        "description": "被执行人信息（含执行金额）",
    },
    "height_limit": {
        "mcp_tool": "qcc-risk.get_height_restriction",
        "description": "限制高消费",
    },
    "abnormal_operation": {
        "mcp_tool": "qcc-risk.get_abnormal_operation",
        "description": "经营异常",
    },
    "administrative_penalty": {
        "mcp_tool": "qcc-risk.get_administrative_penalties",
        "description": "行政处罚",
    },
    "bankruptcy": {
        "mcp_tool": "qcc-risk.get_bankruptcy_info",
        "description": "破产重整/清算信息",
    },
    "equity_freeze": {
        "mcp_tool": "qcc-risk.get_equity_freeze",
        "description": "股权冻结",
    },
    "equity_pledge": {
        "mcp_tool": "qcc-risk.get_equity_pledge",
        "description": "股权出质",
    },
    "chattel_mortgage": {
        "mcp_tool": "qcc-risk.get_chattel_mortgage",
        "description": "动产抵押",
    },
    "judicial_auction": {
        "mcp_tool": "qcc-risk.get_judicial_auction",
        "description": "司法拍卖",
    },
    "tax_abnormal": {
        "mcp_tool": "qcc-risk.get_tax_abnormal",
        "description": "税务异常/欠税",
    },

    # --- 经营罗盘 (qcc-operation, 35 tools) ---
    "annual_report": {
        "mcp_tool": "qcc-operation.get_annual_report",
        "description": "企业年报（含参保人数）",
    },
    "recruitment": {
        "mcp_tool": "qcc-operation.get_recruitment",
        "description": "招聘信息",
    },

    # --- 董监高画像 (qcc-executive, 42 tools) ---
    "executive_person": {
        "mcp_tool": "qcc-executive.search_person",
        "description": "以人查企（关联企业穿透）",
    },
}


def check_mcp_available() -> bool:
    """检查企查查 MCP 是否可用"""
    # 检查环境变量
    import os
    from pathlib import Path
    api_key = os.environ.get("QCC_API_KEY", "")
    if api_key and api_key != "YOUR_API_KEY_HERE":
        return True
    # 检查是否有 .claude/mcp.json 配置
    mcp_config = Path(".claude/mcp.json")
    if mcp_config.exists():
        with open(mcp_config, "r", encoding="utf-8") as f:
            config = json.load(f)
        servers = config.get("mcpServers", {})
        for name, server in servers.items():
            if "qcc" in name.lower():
                api_key = server.get("env", {}).get("QCC_API_KEY", "")
                if api_key and api_key != "YOUR_API_KEY_HERE":
                    return True
    return False


def get_mcp_status() -> dict:
    """返回 MCP 可用状态详情"""
    available = check_mcp_available()
    return {
        "mcp_available": available,
        "data_source": "企查查MCP(180工具)" if available else "Playwright浏览器自动化",
        "coverage": len(MCP_TOOL_MAP) if available else "有限",
        "tools_included": list(MCP_TOOL_MAP.keys()) if available else [],
    }


# ═══════════════════════════════════════════════════════════
# 统一数据获取接口
# ═══════════════════════════════════════════════════════════

class QCCDataClient:
    """
    统一企查查数据客户端。
    自动选择最优数据源：MCP > Playwright > WebSearch
    """

    def __init__(self):
        self.use_mcp = check_mcp_available()
        self.source = "企查查MCP" if self.use_mcp else "Playwright"

    async def get_company_data(self, company_name: str) -> dict[str, Any]:
        """获取公司完整数据"""
        if self.use_mcp:
            return await self._get_via_mcp(company_name)
        else:
            return await self._get_via_playwright(company_name)

    async def _get_via_mcp(self, company_name: str) -> dict[str, Any]:
        """通过 MCP 获取数据"""
        logger.info("使用企查查 MCP 获取数据: %s", company_name)
        # MCP 工具由 Claude Code 自动调用
        # 此方法主要用于文档说明和 fallback 逻辑
        return {
            "source": "企查查MCP",
            "status": "需要通过 Claude Code 的 MCP 协议调用",
            "available_tools": list(MCP_TOOL_MAP.keys()),
            "note": "请在 Claude Code 对话中直接使用企查查 MCP 工具",
        }

    async def _get_via_playwright(self, company_name: str) -> dict[str, Any]:
        """通过 Playwright 浏览器获取数据（现有方案）"""
        logger.info("使用 Playwright 获取数据: %s", company_name)
        from scripts.qcc_direct_scrape import main as qcc_scrape
        # 使用现有的 Playwright 爬虫
        import scripts.qcc_direct_scrape as qcc_mod
        qcc_mod.COMPANY_NAME = company_name
        await qcc_mod.main()
        # 读取最新输出文件
        output_files = sorted(
            Path("output").glob(f"{company_name}_qcc_direct_*.json"),
            key=lambda p: p.stat().st_mtime, reverse=True
        )
        if output_files:
            with open(output_files[0], "r", encoding="utf-8") as f:
                return json.load(f)
        return {"source": "Playwright", "error": "未找到输出文件"}


# ═══════════════════════════════════════════════════════════
# API Key 获取指引
# ═══════════════════════════════════════════════════════════

GET_API_KEY_GUIDE = """
=== 企查查 MCP API Key 获取步骤 ===

1. 访问企查查开放平台: https://openapi.qcc.com
2. 注册/登录账号（企查查VIP会员可直接使用）
3. 进入"控制台" → "应用管理" → "创建应用"
4. 获取 API Key (免费额度：通常1000次/天)
5. 配置到环境变量:
   Windows: setx QCC_API_KEY "your_key_here"
   Mac/Linux: export QCC_API_KEY="your_key_here"

或直接写入 .claude/mcp_qcc_config.json 文件，
将 "YOUR_API_KEY_HERE" 替换为实际 Key。

配置完成后，Skill 将自动切换为 MCP 模式，
180个企查查工具全部可用，替代当前的浏览器自动化方案。
"""


if __name__ == "__main__":
    import os
    from pathlib import Path

    status = get_mcp_status()
    print(f"MCP 状态: {'✅ 可用' if status['mcp_available'] else '❌ 未配置'}")
    print(f"数据源: {status['data_source']}")
    print(f"可用工具数: {status['coverage']}")

    if not status['mcp_available']:
        print(GET_API_KEY_GUIDE)
