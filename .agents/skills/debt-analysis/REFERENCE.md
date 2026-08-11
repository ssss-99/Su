# 债权分析报告 Skill — 参考文档

## 快速开始

```bash
# 1. 安装依赖（首次）
pip install -r scripts/requirements.txt
playwright install chromium

# 2. 运行统一管道
python scripts/unified_pipeline.py --company "公司名称"

# 3. 带债权信息运行
python scripts/unified_pipeline.py --company "XX公司" \
  --principal 510.97 --interest 24.15 --expenses 2.87 \
  --guarantors "张三" --collateral "XX路XX号住宅100㎡"

# 4. 仅生成报告（跳过浏览器）
python scripts/unified_pipeline.py --company "XX公司" --skip-browser
```

## 脚本说明

| 脚本 | 用途 | 需要浏览器 |
|------|------|-----------|
| `unified_pipeline.py` | **主入口**，一站式管道 | 默认需要 |
| `qcc_direct_scrape.py` | 企查查直连搜索（搜索页+详情页） | ✅ |
| `court_search.py` | 执行信息网+裁判文书网+阿里资产 | ✅ |
| `report_generator.py` | Word 报告生成器 | ❌ |
| `regenerate_report.py` | 快速重新生成报告 | ❌ |
| `orchestrator.py` | 旧版编排器（多爬虫并行） | ✅ |

## 故障排除

### Edge 浏览器启动失败
```bash
# 确认 Edge 已安装
ls "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"

# 如使用 Chromium 替代
python scripts/unified_pipeline.py --company "XX" --browser chromium
```

### 企查查需要登录
脚本会在检测到未登录时等待30秒。如果仍超时：
1. 手动打开 Edge 访问 https://www.qcc.com 登录
2. 重新运行脚本

### 执行信息网/裁判文书网无法访问
**这是预期行为**——这些网站反爬极严。替代方案：
- 依赖网页搜索获取相关信息
- 在已登录的浏览器中手动查询

### Word 文件权限错误
关闭已打开的 Word 文档，或使用不同的输出目录：
```bash
python scripts/unified_pipeline.py --company "XX" --output "E:/其他目录"
```

## 数据源优先级

| 优先级 | 工商信息 | 司法/执行 | 拍卖/资产 |
|--------|---------|----------|----------|
| 1 | 国家企业信用信息公示系统 | 执行信息公开网 | 阿里资产 |
| 2 | 天眼查/企查查 | 裁判文书网 | 京东资产 |
| 3 | 启信宝 | 北大法宝 | 房天下等第三方 |

## 输出格式

报告为 `.docx` 格式，包含：
1. 债权概况
2. 当事人信息（债务人/抵押人/保证人）
3. 案件信息（案由/执行依据/案号/法院）
4. 抵质押物（描述/估值/成交价）
5. 结论与分析
6. 免责声明
