#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
编排器 — 主入口。

协调所有爬虫的执行顺序、管理浏览器生命周期、聚合结果并输出 JSON。

用法:
    python orchestrator.py --company "华为技术有限公司"
    python orchestrator.py --company "XX公司" --sources qcc,tianyancha --headless
    python orchestrator.py --setup-profile qcc          # 初始化浏览器登录
"""

import argparse
import asyncio
import logging
import sys
import time
from pathlib import Path

import yaml

from .browser_manager import BrowserManager
from .aggregator import Aggregator
from .scrapers.base_scraper import ScraperResult, ScraperStatus
from .scrapers.qcc_scraper import QCCScraper

logger = logging.getLogger("debt_analysis")


# ── 默认源配置 ──────────────────────────────────────────

TIER_1_SOURCES = ["qcc", "tianyancha"]          # 主要数据源（先跑）
TIER_2_SOURCES = ["zxgk", "wenshu", "pccz"]     # 司法/执行（后跑）
TIER_3_SOURCES = ["ali_auction", "jd_auction", "coamc", "gwamcc", "cinda", "famc"]  # 补充


class Orchestrator:
    """编排器：按顺序执行爬虫，聚合结果。"""

    def __init__(
        self,
        company_name: str,
        config_path: str = "sites_config.yaml",
        profile_root: str = "browser_profiles",
        output_dir: str = "output",
        headless: bool = True,
        sources: list[str] | None = None,
        browser_channel: str = "msedge",  # "msedge" | "chromium" | "chrome"
    ):
        self.company_name = company_name
        self.profile_root = profile_root
        self.output_dir = output_dir
        self.headless = headless
        self.browser_channel = browser_channel
        self.enabled_sources = sources  # None = 全部
        self.manager: BrowserManager | None = None
        self.aggregator = Aggregator(company_name)

        # 加载站点配置
        with open(config_path, "r", encoding="utf-8") as f:
            self.config = yaml.safe_load(f)

    # ── 主流程 ───────────────────────────────────────────

    async def run(self) -> dict:
        """执行完整的数据采集和聚合流程。"""
        start_time = time.time()
        logger.info("="*60)
        logger.info("开始分析: %s", self.company_name)
        logger.info("="*60)

        # 1. 启动浏览器
        self.manager = BrowserManager(
            headless=self.headless,
            profile_root=self.profile_root,
            channel=self.browser_channel,
        )
        await self.manager.start()

        try:
            # 2. 确定要执行的爬虫
            scrapers_to_run = self._build_scraper_queue()

            # 3. 按 Tier 顺序执行
            tier_order = [TIER_1_SOURCES, TIER_2_SOURCES, TIER_3_SOURCES]
            for tier_idx, tier in enumerate(tier_order):
                tier_name = f"Tier {tier_idx + 1}"
                logger.info(f"\n--- {tier_name} ---")

                tier_tasks = []
                for source_key in tier:
                    if source_key not in scrapers_to_run:
                        continue
                    tier_tasks.append(source_key)

                # 串行执行（避免同时触发反爬）
                for source_key in tier_tasks:
                    await self._run_scraper(source_key, scrapers_to_run[source_key])

            # 4. 聚合结果
            logger.info("\n--- 数据聚合 ---")
            data = self.aggregator.aggregate()

            # 5. 保存结果
            filepath = self.aggregator.save_to_file(self.output_dir)
            data["meta"]["output_file"] = filepath
            data["meta"]["execution_time_seconds"] = round(time.time() - start_time, 1)

            # 6. 输出摘要
            self._print_summary(data)

            return data

        finally:
            await self.manager.close()

    async def _run_scraper(self, source_key: str, scraper_instance):
        """运行单个爬虫。"""
        site_config = self.config["sites"].get(source_key, {})
        site_name = site_config.get("name", source_key)

        logger.info("[运行] %s (%s)", site_name, source_key)

        try:
            # 获取或创建浏览器上下文
            profile_dir = site_config.get("profile_dir")
            user_data_dir = profile_dir.split("/", 1)[1] if profile_dir and "/" in profile_dir else profile_dir

            context = await self.manager.get_or_create_context(
                site_name=source_key,
                user_data_dir=user_data_dir,
            )

            # 检查登录状态
            if site_config.get("requires_login"):
                login_indicator = site_config.get("login_indicator")
                login_url = site_config.get("login_url") or site_config.get("url")

                if login_indicator:
                    is_logged_in = await self.manager.check_login(
                        source_key, login_url, login_indicator
                    )
                    if not is_logged_in:
                        logger.warning("%s 未登录，需要手动登录", site_name)
                        if not self.headless:
                            await self.manager.prompt_login(
                                source_key, login_url, site_config.get("login_url")
                            )
                        else:
                            logger.error(
                                "%s 需要登录但当前为无头模式。"
                                "请使用 --no-headless 参数运行并手动登录。",
                                site_name,
                            )
                            self.aggregator.add_result(ScraperResult(
                                scraper_name=site_name,
                                status=ScraperStatus.LOGIN_REQUIRED,
                                errors=["无头模式下无法登录"],
                            ))
                            return

            # 执行爬虫
            result = await scraper_instance.scrape(context, self.company_name)
            self.aggregator.add_result(result)

            # 打印结果
            print(result.to_summary())

        except Exception as e:
            logger.error("爬虫 %s 异常: %s", source_key, e)
            self.aggregator.add_result(ScraperResult(
                scraper_name=site_name,
                status=ScraperStatus.ERROR,
                errors=[str(e)],
            ))

    def _build_scraper_queue(self) -> dict:
        """构建爬虫执行队列。返回 {source_key: scraper_instance}。"""
        queue = {}

        # QCC 爬虫（必需）
        if self.enabled_sources is None or "qcc" in self.enabled_sources:
            qcc_config = self.config["sites"].get("qcc", {})
            queue["qcc"] = QCCScraper(qcc_config)

        # 天眼查爬虫
        if self.enabled_sources is None or "tianyancha" in self.enabled_sources:
            tyc_config = self.config["sites"].get("tianyancha", {})
            try:
                from .scrapers.tianyancha_scraper import TianyanchaScraper
                queue["tianyancha"] = TianyanchaScraper(tyc_config)
            except ImportError:
                logger.info("天眼查爬虫尚未实现")

        # 执行信息爬虫
        if self.enabled_sources is None or "zxgk" in self.enabled_sources:
            zxgk_config = self.config["sites"].get("zxgk", {})
            try:
                from .scrapers.execution_scraper import ExecutionScraper
                queue["zxgk"] = ExecutionScraper(zxgk_config)
            except ImportError:
                logger.info("执行信息爬虫尚未实现")

        # 裁判文书爬虫
        if self.enabled_sources is None or "wenshu" in self.enabled_sources:
            ws_config = self.config["sites"].get("wenshu", {})
            try:
                from .scrapers.court_scraper import CourtScraper
                queue["wenshu"] = CourtScraper(ws_config, self.config["sites"])
            except ImportError:
                logger.info("裁判文书爬虫尚未实现")

        # 破产信息爬虫
        if self.enabled_sources is None or "pccz" in self.enabled_sources:
            pccz_config = self.config["sites"].get("pccz", {})
            try:
                from .scrapers.execution_scraper import ExecutionScraper
                queue["pccz"] = ExecutionScraper(pccz_config)
            except ImportError:
                logger.info("破产信息爬虫尚未实现")

        return queue

    def _print_summary(self, data: dict):
        """打印执行摘要。"""
        meta = data["meta"]
        print("\n" + "=" * 60)
        print("债权分析报告 — 数据采集完成")
        print("=" * 60)
        print(f"公司: {meta['company_name_query']}")
        print(f"分析日期: {meta['analysis_date']}")
        print(f"总耗时: {meta['execution_time_seconds']:.1f}s")
        print(f"成功: {len(meta['sources_succeeded'])} 个来源")
        if meta['sources_succeeded']:
            print(f"  {', '.join(meta['sources_succeeded'])}")
        print(f"失败: {len(meta['sources_failed'])} 个来源")
        for s in meta["sources_failed"]:
            print(f"  [{s['status']}] {s['name']}: {'; '.join(s['errors'][:2])}")
        if meta["warnings"]:
            print(f"警告: {len(meta['warnings'])} 条")
        print(f"输出文件: {meta.get('output_file', 'N/A')}")
        print("=" * 60)


# ── 设置登录 Profile ─────────────────────────────────────

async def setup_profile(site_key: str, config_path: str = "sites_config.yaml"):
    """初始化浏览器登录 profile。"""
    with open(config_path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)

    site_config = config["sites"].get(site_key)
    if not site_config:
        print(f"未知站点: {site_key}")
        print(f"可用站点: {list(config['sites'].keys())}")
        return

    site_name = site_config.get("name", site_key)
    print(f"\n正在为 【{site_name}】 设置登录...")
    print("将打开浏览器窗口，请在浏览器中完成登录。")

    manager = BrowserManager(headless=False, channel="msedge")
    await manager.start()

    try:
        await manager.prompt_login(
            site_key,
            site_config.get("url", ""),
            site_config.get("login_url"),
        )
        print(f"✓ {site_name} 登录状态已保存")
    finally:
        await manager.close()


# ── CLI ──────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="债权分析报告 — 数据采集工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python orchestrator.py --company "华为技术有限公司"
  python orchestrator.py --company "XX公司" --sources qcc,tianyancha
  python orchestrator.py --setup-profile qcc
        """,
    )
    parser.add_argument(
        "--company", "-c",
        type=str,
        help="要分析的公司名称",
    )
    parser.add_argument(
        "--output", "-o",
        type=str,
        default="output",
        help="输出目录 (默认: output)",
    )
    parser.add_argument(
        "--sources", "-s",
        type=str,
        default=None,
        help="指定数据源（逗号分隔），默认全部",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        default=True,
        help="无头模式 (默认)",
    )
    parser.add_argument(
        "--no-headless",
        action="store_true",
        help="有头模式（用于调试和登录）",
    )
    parser.add_argument(
        "--setup-profile",
        type=str,
        metavar="SITE_KEY",
        help="初始化浏览器登录配置 (如: qcc, tianyancha)",
    )
    parser.add_argument(
        "--browser",
        type=str,
        default="msedge",
        choices=["msedge", "chromium", "chrome"],
        help="浏览器类型 (默认: msedge, 使用系统 Microsoft Edge)",
    )
    parser.add_argument(
        "--log-level",
        type=str,
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="日志级别 (默认: INFO)",
    )

    args = parser.parse_args()

    # 设置日志
    from .utils import setup_logging
    setup_logging(args.log_level)

    # Setup profile 模式
    if args.setup_profile:
        asyncio.run(setup_profile(args.setup_profile))
        return

    # 运行分析模式
    if not args.company:
        parser.error("请提供 --company 参数，或使用 --setup-profile 初始化登录")

    headless = args.headless and not args.no_headless
    sources = args.sources.split(",") if args.sources else None

    orchestrator = Orchestrator(
        company_name=args.company,
        output_dir=args.output,
        headless=headless,
        sources=sources,
        browser_channel=args.browser,
    )

    result = asyncio.run(orchestrator.run())

    # 返回 JSON 路径供 Claude 使用
    output_file = result.get("meta", {}).get("output_file")
    if output_file:
        print(f"\nDATA_FILE={output_file}")

    return result


if __name__ == "__main__":
    main()
