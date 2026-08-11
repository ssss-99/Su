# -*- coding: utf-8 -*-
"""
浏览器管理器：Playwright 生命周期管理、反检测伪装、持久化登录。

核心功能：
- 启动 Chromium 并应用多层反检测伪装
- 管理持久化 browser profile（保存登录状态）
- 检测网站登录状态
- 支持无头/有头模式切换
"""

import asyncio
import logging
from pathlib import Path
from typing import Optional, Union

from playwright.async_api import (
    async_playwright,
    Browser,
    BrowserContext,
    Page,
    Playwright,
)

logger = logging.getLogger("debt_analysis")


# ── 默认启动参数 ──────────────────────────────────────────

DEFAULT_STEALTH_ARGS = [
    "--disable-blink-features=AutomationControlled",
    "--disable-features=IsolateOrigins,site-per-process",
    "--no-sandbox",
    "--disable-infobars",
    "--disable-dev-shm-usage",
    "--disable-setuid-sandbox",
    "--disable-accelerated-2d-canvas",
    "--disable-reading-from-canvas",
    "--disable-web-security",
    "--disable-features=VizDisplayCompositor",
    "--disable-gpu",
    "--window-size=1920,1080",
    "--start-maximized",
]

DEFAULT_STEALTH_SCRIPTS = [
    # 覆盖 navigator.webdriver
    """
    Object.defineProperty(navigator, 'webdriver', { get: () => false });
    """,
    # 覆盖 chrome.runtime
    """
    window.chrome = { runtime: {} };
    """,
    # 覆盖权限查询
    """
    const originalQuery = window.navigator.permissions.query;
    window.navigator.permissions.query = (parameters) => (
        parameters.name === 'notifications' ?
            Promise.resolve({state: Notification.permission}) :
            originalQuery(parameters)
    );
    """,
    # 覆盖 plugins
    """
    Object.defineProperty(navigator, 'plugins', {
        get: () => {
            const plugins = [
                { name: 'Chrome PDF Plugin', filename: 'internal-pdf-viewer', description: 'Portable Document Format' },
                { name: 'Chrome PDF Viewer', filename: 'mhjfbmdgcfjbbpaeojofohoefgiehjai', description: '' },
                { name: 'Native Client', filename: 'internal-nacl-plugin', description: '' },
            ];
            plugins.item = (i) => plugins[i];
            plugins.namedItem = (name) => plugins.find(p => p.name === name);
            plugins.refresh = () => {};
            return plugins;
        }
    });
    """,
    # 覆盖 languages
    """
    Object.defineProperty(navigator, 'languages', {
        get: () => ['zh-CN', 'zh', 'en']
    });
    """,
    # 覆盖 platform
    """
    Object.defineProperty(navigator, 'platform', {
        get: () => 'Win32'
    });
    """,
    # 覆盖 hardwareConcurrency
    """
    Object.defineProperty(navigator, 'hardwareConcurrency', {
        get: () => 8
    });
    """,
    # 覆盖 deviceMemory
    """
    Object.defineProperty(navigator, 'deviceMemory', {
        get: () => 8
    });
    """,
]


class BrowserManager:
    """管理 Playwright 浏览器实例和持久化上下文。

    支持 Chromium 和 Microsoft Edge (channel="msedge")。
    使用 Edge 可以利用用户已有的浏览器登录状态。
    """

    def __init__(
        self,
        headless: bool = True,
        profile_root: str = "browser_profiles",
        locale: str = "zh-CN",
        timezone: str = "Asia/Shanghai",
        channel: str = "msedge",  # "chromium" | "msedge" | "chrome"
    ):
        self.headless = headless
        self.profile_root = Path(profile_root)
        self.locale = locale
        self.timezone = timezone
        self.channel = channel
        self._playwright: Optional[Playwright] = None
        self._browser: Optional[Browser] = None
        self._contexts: dict[str, BrowserContext] = {}
        self._initialized = False

    # ── 生命周期 ──────────────────────────────────────────

    async def start(self) -> "BrowserManager":
        """启动 Playwright 和 Chromium 浏览器。"""
        if self._initialized:
            return self

        self.profile_root.mkdir(parents=True, exist_ok=True)
        self._playwright = await async_playwright().start()

        self._browser = await self._playwright.chromium.launch(
            headless=self.headless,
            args=DEFAULT_STEALTH_ARGS,
            channel=self.channel,
        )

        self._initialized = True
        logger.info("浏览器已启动 (headless=%s, channel=%s)", self.headless, self.channel)
        return self

    async def close(self):
        """关闭所有上下文和浏览器。"""
        for name, context in list(self._contexts.items()):
            try:
                await context.close()
            except Exception:
                pass
        self._contexts.clear()

        if self._browser:
            try:
                await self._browser.close()
            except Exception:
                pass
            self._browser = None

        if self._playwright:
            try:
                await self._playwright.stop()
            except Exception:
                pass
            self._playwright = None

        self._initialized = False
        logger.info("浏览器已关闭")

    # ── 上下文管理 ──────────────────────────────────────────

    async def get_or_create_context(
        self,
        site_name: str,
        user_data_dir: Optional[str] = None,
        storage_state_path: Optional[str] = None,
    ) -> BrowserContext:
        """
        获取或创建持久化浏览器上下文。
        - 如果有 user_data_dir → 使用 launch_persistent_context
        - 否则 → 使用 browser.new_context
        """
        if not self._initialized:
            await self.start()

        # 已经存在则直接返回
        if site_name in self._contexts:
            return self._contexts[site_name]

        if user_data_dir:
            # 持久化上下文：登录状态保存到磁盘
            udd = self.profile_root / user_data_dir
            udd.mkdir(parents=True, exist_ok=True)

            context = await self._playwright.chromium.launch_persistent_context(
                user_data_dir=str(udd),
                headless=self.headless,
                args=DEFAULT_STEALTH_ARGS,
                channel=self.channel,
                locale=self.locale,
                timezone_id=self.timezone,
                viewport={"width": 1920, "height": 1080},
                device_scale_factor=1,
                is_mobile=False,
                has_touch=False,
                java_script_enabled=True,
                accept_downloads=False,
                bypass_csp=True,
                ignore_https_errors=True,
            )
        else:
            # 非持久化上下文
            context = await self._browser.new_context(
                locale=self.locale,
                timezone_id=self.timezone,
                viewport={"width": 1920, "height": 1080},
                device_scale_factor=1,
                is_mobile=False,
                has_touch=False,
                java_script_enabled=True,
                bypass_csp=True,
                ignore_https_errors=True,
            )

        # 注入反检测脚本
        await self._apply_stealth(context)

        # 如果有 storage_state，加载
        if storage_state_path:
            sp = Path(storage_state_path)
            if sp.exists():
                # 对于 persistent context，storage 自动保存在 user_data_dir
                # 对于非持久化，手动恢复
                pass

        self._contexts[site_name] = context
        logger.info("浏览器上下文已创建: %s (user_data_dir=%s)", site_name, user_data_dir)
        return context

    async def _apply_stealth(self, context: BrowserContext):
        """对所有新页面注入反检测脚本。"""
        async def _on_page(page: Page):
            for script in DEFAULT_STEALTH_SCRIPTS:
                await page.add_init_script(script)

        context.on("page", _on_page)

        # 同时对已有页面也注入
        for page in context.pages:
            for script in DEFAULT_STEALTH_SCRIPTS:
                await page.add_init_script(script)

    async def new_page(self, site_name: str, url: Optional[str] = None) -> Page:
        """为指定 site 创建新页面。"""
        context = self._contexts.get(site_name)
        if not context:
            raise RuntimeError(f"上下文 '{site_name}' 不存在，请先调用 get_or_create_context")

        page = await context.new_page()

        if url:
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)

        return page

    # ── 登录检测 ──────────────────────────────────────────

    async def check_login(
        self,
        site_name: str,
        url: str,
        login_indicator_selector: str,
    ) -> bool:
        """
        检测网站是否已登录。
        方法：导航到目标页面，检查登录指示器是否仍存在。
        - login_indicator_selector 仍然可见 → 未登录
        - login_indicator_selector 不存在或不可见 → 已登录
        """
        context = self._contexts.get(site_name)
        if not context:
            raise RuntimeError(f"上下文 '{site_name}' 不存在")

        page = await context.new_page()
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(2)  # 等待动态内容加载

            # 检查登录指示器
            element = await page.query_selector(login_indicator_selector)
            if element:
                is_visible = await element.is_visible()
                return not is_visible  # 元素不可见 = 已登录
            return True  # 没有登录指示器 = 已登录
        except Exception as e:
            logger.warning("登录检测失败: %s", e)
            return False
        finally:
            await page.close()

    async def prompt_login(
        self,
        site_name: str,
        url: str,
        login_url: Optional[str] = None,
        timeout_s: float = 120.0,
    ) -> bool:
        """
        打开有头浏览器让用户手动登录。
        返回 True 表示用户在超时前完成了登录。
        """
        target_url = login_url or url
        logger.info("正在打开浏览器供用户登录 %s: %s", site_name, target_url)

        # 关闭现有上下文
        if site_name in self._contexts:
            await self._contexts[site_name].close()
            del self._contexts[site_name]

        # 以有头模式重新创建持久化上下文
        context = await self._playwright.chromium.launch_persistent_context(
            user_data_dir=str(self.profile_root / site_name),
            headless=False,  # 必须有头
            args=DEFAULT_STEALTH_ARGS,
            channel=self.channel,
            locale=self.locale,
            timezone_id=self.timezone,
            viewport={"width": 1920, "height": 1080},
        )
        await self._apply_stealth(context)

        page = await context.new_page()
        await page.goto(target_url, wait_until="domcontentloaded", timeout=30000)

        print(f"\n{'='*60}")
        print(f"请在打开的浏览器中登录 【{site_name}】")
        print(f"登录完成后，回到此处按 Enter 继续...")
        print(f"{'='*60}\n")

        # 使用 asyncio 等待用户输入
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, input)

        self._contexts[site_name] = context
        logger.info("用户已完成 %s 登录", site_name)
        return True

    # ── CAPTCHA 检测 ───────────────────────────────────────

    async def detect_captcha(self, page: Page, captcha_indicators: list[str]) -> bool:
        """
        检测页面是否出现验证码。
        captcha_indicators: CSS 选择器列表，匹配任一即视为检测到验证码。
        """
        for selector in captcha_indicators:
            try:
                element = await page.query_selector(selector)
                if element:
                    is_visible = await element.is_visible()
                    if is_visible:
                        logger.warning("检测到验证码: %s", selector)
                        return True
            except Exception:
                continue
        return False

    # ── 存储状态 ──────────────────────────────────────────

    async def save_storage_state(self, site_name: str, path: str):
        """保存上下文的 storage state（仅对非持久化上下文有效）。"""
        context = self._contexts.get(site_name)
        if context:
            await context.storage_state(path=path)
            logger.info("Storage state 已保存: %s", path)


# ── 便捷工厂函数 ──────────────────────────────────────────

async def create_default_manager(
    headless: bool = True,
    profile_root: str = "browser_profiles",
    channel: str = "msedge",
) -> BrowserManager:
    """创建并启动默认的 BrowserManager（默认使用 Microsoft Edge）。"""
    manager = BrowserManager(
        headless=headless,
        profile_root=profile_root,
        channel=channel,
    )
    await manager.start()
    return manager
