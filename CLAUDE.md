# 债权分析报告 (Debt Analysis Report) Project

本项目提供 Claude Code Skill，通过**网页搜索 + 浏览器自动化**混合工作流，
检索中国法律/商业信息网站，自动生成结构化的债权分析报告 Word 文档。

## Skill 位置
- `.claude/skills/debt-analysis/SKILL.md` — 主 Skill 定义（混合工作流）
- `.claude/skills/debt-analysis/REFERENCE.md` — 脚本文档和故障排除

## 主要脚本
- `scripts/unified_pipeline.py` — **主入口**，一站式管道（推荐使用）
- `scripts/qcc_direct_scrape.py` — 企查查直连搜索
- `scripts/court_search.py` — 执行信息网+裁判文书网+阿里资产搜索
- `scripts/report_generator.py` — Word 报告生成器
- `scripts/regenerate_report.py` — 快速重新生成报告（用于数据更新后）

## 关键约定
- **网页搜索优先**：快速获取工商信息、AMC公告、拍卖记录
- **浏览器补充**：获取搜索不到的详情页数据（企查查风险标签、阿里资产成交价）
- 输出 Word 文档默认保存到 `D:\SJX\债权分析报告\`
- 浏览器配置文件在 `browser_profiles/`（已 gitignore）
- 默认使用 Microsoft Edge 浏览器（channel="msedge"）

## 首次使用
```bash
pip install -r scripts/requirements.txt
playwright install chromium
python scripts/unified_pipeline.py --company "测试公司" --skip-browser
```
