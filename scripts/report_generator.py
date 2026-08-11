#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
债权分析报告 Word 文档生成器。

将结构化数据生成格式化的 .docx 文件，保存到指定目录。
"""

import os
from datetime import datetime
from pathlib import Path
from docx import Document
from docx.shared import Pt, Inches, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn


# ═══════════════════════════════════════════════════════════
# 单位归一化
# ═══════════════════════════════════════════════════════════

def _normalize_units(text: str) -> str:
    """统一文本中的单位为规范格式。

    归一化规则：
      - 平方公尺 → ㎡
      - 万/平方公尺 → 万元/㎡
      - 万/㎡        → 万元/㎡（补"元"字）
      - 万元港币     → 万港元
    """
    import re

    if not text:
        return text

    # 1. 面积单位: 平方公尺 → ㎡
    text = text.replace("平方公尺", "㎡")

    # 2. 单价单位: "万/㎡" → "万元/㎡"（已在 legal docs 中规范格式）
    text = re.sub(r'(?<![元])万/㎡', '万元/㎡', text)

    # 3. "万元港币" → "万港元"
    text = text.replace("万元港币", "万港元")

    return text


def generate_report(
    output_dir: str,
    company_name: str,
    # 债权信息
    total_debt_wan: float | None = None,
    principal_wan: float | None = None,
    interest_wan: float | None = None,
    expenses_wan: float | None = None,
    # 债权人
    creditor: str = "",
    # 被执行人（债务人）
    debtor_bankruptcy: str = "",       # 破产清算/破产重整/预破产重整/破产和解
    debtor_company_type: str = "",     # 上市公司/非上市公司/全民所有制/集体所有制/合伙企业
    debtor_status_tags: list[str] | None = None,  # [存续, 失信, 限高, ...]
    debtor_registered_capital: str = "",  # 注册资本
    debtor_paid_capital: str = "",        # 实缴
    debtor_unpaid_capital: str = "",      # 未实缴
    debtor_is_one_person: bool = False,
    debtor_shareholders: list[dict] | None = None,  # [{name, ratio, is_guarantor}]
    debtor_final_closure_count: int = 0,
    debtor_final_closure_unpaid: str = "",
    debtor_litigation_count: int = 0,    # 法诉及执行案件数
    # 抵押人/出质人/保证人
    mortgagor: str = "",
    pledgor: str = "",
    guarantors: list[dict] | None = None,  # [{name, id_card, status_tags}]
    # 案由/执行
    cause_of_action: str = "",
    execution_basis: str = "",    # 民事判决书/民事调解书/未诉讼/裁决书/执行证书
    execution_case_number: str = "",
    execution_closure_date: str = "",  # 终本日期
    execution_subject_wan: float | None = None,
    execution_unpaid_wan: float | None = None,
    execution_court: str = "",
    # 抵押物/质押物
    collateral_desc: str = "",
    collateral_unit_price_range: str = "",    # "X万元-X万元/㎡"
    collateral_total_value_range: str = "",    # "X万元-X万元"
    collateral_area: str = "",
    collateral_usage: str = "",
    collateral_status: str = "",  # 已处置/待拍卖等
    pledge_desc: str = "",
    # 结论
    conclusion: str = "",
    # 数据来源
    data_sources: str = "",
    # 注销性质分析
    deregistration_analysis: str = "",  # 被执行人注销性质分析
    guarantor_deregistration: str = "",  # 保证人注销性质分析
    # 注销/解散/清算状态
    debtor_liquidation_status: str = "",   # 自行清算/强制清算/破产清算/已注销/已解散/存续/已吊销
    guarantor_liquidation_status: str = "",  # 保证人注销/解散/清算状态
    # 风险评级（借鉴 vibe-lawyering-qcc 三级体系）
    risk_ratings: dict | None = None,  # {维度: "🔴高"/"🟡中"/"🟢低"}
    gate_checks: dict | None = None,   # {"AC-1": True/False, ...}
    **kwargs,
) -> str:
    """生成债权分析报告 Word 文档，返回文件路径。"""

    # ── 单位归一化：统一所有自由文本字段中的单位 ──
    import re

    collateral_desc = _normalize_units(collateral_desc)
    collateral_unit_price_range = _normalize_units(collateral_unit_price_range)
    collateral_total_value_range = _normalize_units(collateral_total_value_range)
    # 剥离 collateral_area 中已有的面积单位，避免与模板中的 "㎡" 重复
    collateral_area = re.sub(r'\s*(㎡|平方公尺|平方米|m²|sq\.?m\.?)\s*', '', str(collateral_area)).strip()
    conclusion = _normalize_units(conclusion)
    deregistration_analysis = _normalize_units(deregistration_analysis)
    guarantor_deregistration = _normalize_units(guarantor_deregistration)
    data_sources = _normalize_units(data_sources)

    doc = Document()

    # ── 页面设置 ──
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(2.0)
    section.left_margin = Cm(2.5)
    section.right_margin = Cm(2.5)

    # ── 样式设置 ──
    style = doc.styles['Normal']
    font = style.font
    font.name = '仿宋'
    font.size = Pt(12)
    style.element.rPr.rFonts.set(qn('w:eastAsia'), '仿宋')

    # ── 标题 ──
    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run('债权分析报告')
    run.bold = True
    run.font.size = Pt(18)
    run.font.name = '黑体'
    run.element.rPr.rFonts.set(qn('w:eastAsia'), '黑体')

    # ── 副标题 ──
    subtitle = doc.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = subtitle.add_run(f'{company_name}')
    run.font.size = Pt(14)
    run.font.name = '黑体'
    run.element.rPr.rFonts.set(qn('w:eastAsia'), '黑体')

    date_para = doc.add_paragraph()
    date_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = date_para.add_run(f'分析日期：{datetime.now().strftime("%Y年%m月%d日")}')
    run.font.size = Pt(10.5)
    run.font.color.rgb = RGBColor(128, 128, 128)

    doc.add_paragraph()  # 空行

    # ── 辅助函数 ──
    def add_section_title(text: str):
        p = doc.add_paragraph()
        run = p.add_run(text)
        run.bold = True
        run.font.size = Pt(14)
        run.font.name = '黑体'
        run.element.rPr.rFonts.set(qn('w:eastAsia'), '黑体')
        p.space_after = Pt(6)

    def add_body(text: str, indent: bool = True):
        p = doc.add_paragraph()
        if indent:
            p.paragraph_format.first_line_indent = Cm(0.74)  # 两个字符缩进
        run = p.add_run(text)
        run.font.size = Pt(12)
        run.font.name = '仿宋'
        run.element.rPr.rFonts.set(qn('w:eastAsia'), '仿宋')
        p.space_after = Pt(4)
        p.line_spacing = Pt(24)
        return p

    def add_labeled_line(label: str, value: str):
        """添加"标签：值"格式的行。"""
        p = doc.add_paragraph()
        p.paragraph_format.first_line_indent = Cm(0.74)
        run_label = p.add_run(f'{label}：')
        run_label.bold = True
        run_label.font.size = Pt(12)
        run_label.font.name = '仿宋'
        run_label.element.rPr.rFonts.set(qn('w:eastAsia'), '仿宋')

        run_value = p.add_run(value)
        run_value.font.size = Pt(12)
        run_value.font.name = '仿宋'
        run_value.element.rPr.rFonts.set(qn('w:eastAsia'), '仿宋')
        p.space_after = Pt(4)
        p.line_spacing = Pt(24)
        return p

    # ═══════════════════════════════════════════════════════════
    # 一、债权概况
    # ═══════════════════════════════════════════════════════════
    add_section_title('一、债权概况')

    total = total_debt_wan or 0
    principal = principal_wan or 0
    interest = interest_wan or 0
    expenses = expenses_wan or 0

    add_body(
        f'{company_name}，截止{datetime.now().strftime("%Y年%m月%d日")}，'
        f'债权总额为{total:.2f}万元，其中本金{principal:.2f}万元，'
        f'利息{interest:.2f}万元，代垫费用{expenses:.2f}万元。'
    )

    # ═══════════════════════════════════════════════════════════
    # 二、当事人信息
    # ═══════════════════════════════════════════════════════════
    add_section_title('二、当事人信息')

    # ── 申请执行人 ──
    add_labeled_line('申请执行人（债权人）', creditor or '【未提供】')

    # ── 被执行人（债务人）──
    # 组装状态标签
    debtor_tags = debtor_status_tags or []
    if debtor_bankruptcy:
        debtor_tags.insert(0, debtor_bankruptcy)
    if debtor_company_type:
        debtor_tags.insert(1 if debtor_bankruptcy else 0, debtor_company_type)

    status_str = '【' + '】【'.join(debtor_tags) + '】' if debtor_tags else ''

    capital_str = ''
    if debtor_registered_capital:
        capital_str = f'注册资本{debtor_registered_capital}，'
        if debtor_paid_capital:
            capital_str += f'实缴{debtor_paid_capital}，'
        else:
            capital_str += f'实缴未知，'
        if debtor_unpaid_capital:
            capital_str += f'未实缴{debtor_unpaid_capital}'
        else:
            capital_str += f'未实缴0元'

    # 股东信息
    shareholder_str = ''
    if debtor_is_one_person:
        if debtor_shareholders and len(debtor_shareholders) > 0:
            sh = debtor_shareholders[0]
            if sh.get('is_guarantor'):
                shareholder_str = f'1人公司，股东{sh["name"]}（持股{sh.get("ratio", 100)}%）为本案担保人'
            else:
                shareholder_str = f'1人公司，股东{sh["name"]}（持股{sh.get("ratio", 100)}%）'
        else:
            shareholder_str = '1人公司'
    else:
        if debtor_shareholders:
            parts = []
            for i, sh in enumerate(debtor_shareholders[:5]):
                parts.append(f'股东{i+1}：{sh["name"]}（持股占比{sh.get("ratio", "?")}%）')
            shareholder_str = '非1人公司，' + '；'.join(parts) + '；'
        else:
            shareholder_str = '非1人公司'

    # 终本信息
    final_closure_str = ''
    if debtor_final_closure_count > 0:
        unpaid = debtor_final_closure_unpaid or '未知'
        final_closure_str = f'终本{debtor_final_closure_count}案未履行金额{unpaid}万元'

    # 法诉
    litigation_str = f'法诉及执行{debtor_litigation_count}案'

    # 组装完整的被执行人描述
    debtor_desc_parts = [company_name]
    if status_str:
        debtor_desc_parts.append(status_str)
    # 注销/解散/清算状态（新增）
    if debtor_liquidation_status:
        debtor_desc_parts.append(f'【注销/解散/清算：{debtor_liquidation_status}】')
    if capital_str:
        debtor_desc_parts.append(f'【{capital_str}】')
    if shareholder_str:
        debtor_desc_parts.append(f'【{shareholder_str}】')
    if final_closure_str:
        debtor_desc_parts.append(f'【{final_closure_str}】')
    debtor_desc_parts.append(f'【{litigation_str}】')

    add_labeled_line('被执行人（债务人）', ' '.join(debtor_desc_parts))

    # ── 抵押人 ──
    if mortgagor:
        add_labeled_line('被执行人（抵押人）', mortgagor)

    # ── 出质人 ──
    if pledgor:
        add_labeled_line('被执行人（出质人）', pledgor)

    # ── 保证人 ──
    if guarantors:
        for g in guarantors:
            tags = g.get('status_tags', [])
            if guarantor_liquidation_status:
                tags.append(f'注销/解散/清算：{guarantor_liquidation_status}')
            tag_str = '【' + '】【'.join(tags) + '】' if tags else ''
            id_str = f'，身份证号：{g.get("id_card", "")}' if g.get('id_card') else ''
            add_labeled_line(
                '被执行人（保证人）',
                f'{g["name"]}{id_str}{tag_str}'
            )
    else:
        add_labeled_line('被执行人（保证人）', '【未提供】')

    # ═══════════════════════════════════════════════════════════
    # 三、案件信息
    # ═══════════════════════════════════════════════════════════
    add_section_title('三、案件信息')

    add_labeled_line('案由', cause_of_action or '【未提供】')
    add_labeled_line('执行依据', execution_basis or '【未提供】')

    case_no_str = execution_case_number or '【未提供】'
    if execution_closure_date:
        case_no_str += f'【终本日期：{execution_closure_date}】'
    add_labeled_line('执行案号', case_no_str)

    subject_str = f'{execution_subject_wan:.2f}万元' if execution_subject_wan else '【未提供】'
    unpaid_str = f'{execution_unpaid_wan:.2f}万元' if execution_unpaid_wan else '【未提供】'
    add_labeled_line('执行标的', f'{subject_str}，未履行金额{unpaid_str}')

    add_labeled_line('执行法院', execution_court or '【未提供】')

    # ═══════════════════════════════════════════════════════════
    # 四、抵质押物
    # ═══════════════════════════════════════════════════════════
    add_section_title('四、抵质押物')

    # 抵押物描述
    collat_desc = collateral_desc or '无'
    collat_details = []
    if collateral_usage:
        collat_details.append(f'用途：{collateral_usage}')
    if collateral_area:
        collat_details.append(f'面积：{collateral_area}㎡')
    if collateral_unit_price_range:
        collat_details.append(f'市场单价：{collateral_unit_price_range}')
    if collateral_total_value_range:
        collat_details.append(f'市场总价约：{collateral_total_value_range}')
    if collateral_status:
        collat_details.append(f'状态：{collateral_status}')

    if collat_details:
        collat_str = collat_desc + '【' + '；'.join(collat_details) + '】'
    else:
        collat_str = collat_desc

    add_labeled_line('抵押物', collat_str)
    add_labeled_line('质押物', pledge_desc or '无')

    # ═══════════════════════════════════════════════════════════
    # 五、注销性质分析（当存在注销/清算信息时）
    # ═══════════════════════════════════════════════════════════
    if deregistration_analysis or guarantor_deregistration:
        add_section_title('五、注销性质分析')

        if deregistration_analysis:
            for line in deregistration_analysis.strip().split('\n'):
                line = line.strip()
                if line:
                    add_body(line, indent=True)

        if guarantor_deregistration:
            add_body('', indent=False)  # spacing
            for line in guarantor_deregistration.strip().split('\n'):
                line = line.strip()
                if line:
                    add_body(line, indent=True)

        # 法律依据
        add_body('', indent=False)
        p = doc.add_paragraph()
        p.paragraph_format.first_line_indent = Cm(0.74)
        run = p.add_run('法律依据：《最高人民法院关于民事执行中变更、追加当事人若干问题的规定》第二十一条——作为被执行人的公司，未经清算即办理注销登记，导致公司无法进行清算，申请执行人申请变更、追加有限责任公司的股东、股份有限公司的董事和控股股东为被执行人，对公司债务承担连带清偿责任的，人民法院应予支持。')
        run.font.size = Pt(10.5)
        run.font.name = '仿宋'
        run.element.rPr.rFonts.set(qn('w:eastAsia'), '仿宋')
        run.font.color.rgb = RGBColor(80, 80, 80)

    # ═══════════════════════════════════════════════════════════
    # 五、结论与分析
    # ═══════════════════════════════════════════════════════════
    # 固定章节：一(债权概况) 二(当事人) 三(案件) 四(抵质押物) [五(注销分析)]
    # 结论 = 注销分析存在时排六，否则排五
    section_num = '五' if not (deregistration_analysis or guarantor_deregistration) else '六'
    add_section_title(f'{section_num}、结论与分析')

    if conclusion:
        for line in conclusion.strip().split('\n'):
            line = line.strip()
            if line:
                if line.startswith('###') or line.startswith('##'):
                    # 子标题
                    p = doc.add_paragraph()
                    run = p.add_run(line.lstrip('#').strip())
                    run.bold = True
                    run.font.size = Pt(12)
                elif line.startswith('- ') or line.startswith('1. ') or line.startswith('2. ') or \
                     line.startswith('3. ') or line.startswith('4. ') or line.startswith('5. ') or \
                     line.startswith('6. '):
                    add_body(line, indent=True)
                else:
                    add_body(line, indent=True)
    else:
        add_body('（待补充分析结论）')

    # ═══════════════════════════════════════════════════════════
    # 风险评级总览
    # ═══════════════════════════════════════════════════════════
    if risk_ratings or gate_checks:
        doc.add_paragraph()
        risk_num = '六' if not (deregistration_analysis or guarantor_deregistration) else '七'
        add_section_title(f'{risk_num}、风险评级与质量闸门')

        if risk_ratings:
            add_body('三级风险评估（借鉴 vibe-lawyering-qcc 体系）：', indent=True)
            for dim, level in risk_ratings.items():
                add_body(f'{level} {dim}', indent=True)

        if gate_checks:
            add_body('', indent=False)
            add_body('质量闸门（Gate Check）：', indent=True)
            for gate, passed in gate_checks.items():
                status = '✅ 通过' if passed else '❌ 待确认'
                add_body(f'{status}  {gate}', indent=True)

    # ═══════════════════════════════════════════════════════════
    # 免责声明
    # ═══════════════════════════════════════════════════════════
    doc.add_paragraph()  # 空行
    base_num = 6  # 一债权概况+二当事人+三案件+四抵质押物+五/六结论 = 5固定+1
    if deregistration_analysis or guarantor_deregistration:
        base_num += 1
    if risk_ratings or gate_checks:
        base_num += 1
    cn_nums = {5: '五', 6: '六', 7: '七', 8: '八', 9: '九'}
    disclaimer_num = cn_nums.get(base_num, str(base_num))
    add_section_title(f'{disclaimer_num}、免责声明')
    add_body('1. 本报告基于公开信息自动生成，仅供参考，不构成法律意见。')
    add_body('2. 数据来源包括网络公开信息及用户提供，可能存在时效性差异或遗漏。')
    add_body('3. 正式法律尽调需另行委托专业机构进行。')

    # ── 数据来源 ──
    doc.add_paragraph()
    p = doc.add_paragraph()
    run = p.add_run(f'数据来源：{data_sources or "天眼查、越秀金融资产公司公告、用户提供"}')
    run.font.size = Pt(9)
    run.font.color.rgb = RGBColor(128, 128, 128)

    p = doc.add_paragraph()
    run = p.add_run(f'生成时间：{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}')
    run.font.size = Pt(9)
    run.font.color.rgb = RGBColor(128, 128, 128)

    # ── 保存 ──
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)
    suffix = kwargs.get("filename_suffix", "")
    filename = f'{company_name}_债权分析报告{suffix}_{datetime.now().strftime("%Y%m%d")}.docx'
    filepath = output_path / filename
    doc.save(str(filepath))

    print(f'报告已生成: {filepath}')
    return str(filepath)


# ═══════════════════════════════════════════════════════════════
# 增强模块：独立模板函数（可单独调用或通过 generate_report 集成）
# ═══════════════════════════════════════════════════════════════

def add_property_valuation_table(doc, items: list[dict]):
    """插入抵押物精细估值表。"""
    if not items:
        return
    p = doc.add_paragraph()
    run = p.add_run('抵押物精细估值表')
    run.bold = True; run.font.size = Pt(12); run.font.name = '黑体'
    run.element.rPr.rFonts.set(qn('w:eastAsia'), '黑体')

    headers = ['编号', '抵押物', '位置/描述', '面积', '市场价值(万元)', '法拍折扣', '可变现价值(万元)', '确定性']
    table = doc.add_table(rows=len(items)+1, cols=len(headers), style='Table Grid')
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(headers):
        cell = table.rows[0].cells[i]; cell.text = h
        for para in cell.paragraphs:
            for r in para.runs:
                r.bold = True; r.font.size = Pt(8.5)
    for idx, item in enumerate(items):
        row = table.rows[idx+1]
        vals = [str(idx+1), item.get('name',''), item.get('location',''),
                item.get('area',''), item.get('market_value',''),
                item.get('discount',''), item.get('realizable',''),
                item.get('certainty','')]
        for c, val in enumerate(vals):
            row.cells[c].text = val
            for para in row.cells[c].paragraphs:
                for r in para.runs:
                    r.font.size = Pt(8.5)
    doc.add_paragraph()


def add_comparable_transactions(doc, transactions: list[dict]):
    """插入市场可比交易表。"""
    if not transactions:
        return
    p = doc.add_paragraph()
    run = p.add_run('市场可比交易')
    run.bold = True; run.font.size = Pt(12); run.font.name = '黑体'
    run.element.rPr.rFonts.set(qn('w:eastAsia'), '黑体')

    headers = ['编号', '案例', '关键数据', '折扣率', '时间', '来源']
    table = doc.add_table(rows=len(transactions)+1, cols=len(headers), style='Table Grid')
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(headers):
        cell = table.rows[0].cells[i]; cell.text = h
        for para in cell.paragraphs:
            for r in para.runs:
                r.bold = True; r.font.size = Pt(8.5)
    for idx, t in enumerate(transactions):
        row = table.rows[idx+1]
        vals = [str(idx+1), t.get('case',''), t.get('detail',''),
                t.get('discount',''), t.get('date',''), t.get('source','')]
        for c, val in enumerate(vals):
            row.cells[c].text = val
            for para in row.cells[c].paragraphs:
                for r in para.runs:
                    r.font.size = Pt(8)
    doc.add_paragraph()


def add_irr_scenarios(doc, scenarios: list[dict]):
    """插入IRR/ROI情景分析表。"""
    if not scenarios:
        return
    p = doc.add_paragraph()
    run = p.add_run('盈利情景分析')
    run.bold = True; run.font.size = Pt(12); run.font.name = '黑体'
    run.element.rPr.rFonts.set(qn('w:eastAsia'), '黑体')

    headers = ['情景', '收购价(万元)', '回收额(万元)', '处置费用(万元)',
               '时间成本(万元)', '净收益(万元)', 'ROI', '年化IRR', '抵押物覆盖率']
    table = doc.add_table(rows=len(scenarios)+1, cols=len(headers), style='Table Grid')
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(headers):
        cell = table.rows[0].cells[i]; cell.text = h
        for para in cell.paragraphs:
            for r in para.runs:
                r.bold = True; r.font.size = Pt(8.5)
    for idx, s in enumerate(scenarios):
        row = table.rows[idx+1]
        vals = [s.get('label',''), s.get('price',''), s.get('recovery',''),
                s.get('expense',''), s.get('time_cost',''), s.get('profit',''),
                s.get('roi',''), s.get('irr',''), s.get('coverage','')]
        for c, val in enumerate(vals):
            row.cells[c].text = val
            for para in row.cells[c].paragraphs:
                for r in para.runs:
                    r.font.size = Pt(8.5)
    doc.add_paragraph()


def add_risk_matrix(doc, risks: list[dict]):
    """插入结构化风险矩阵。"""
    if not risks:
        return
    p = doc.add_paragraph()
    run = p.add_run('结构化风险矩阵')
    run.bold = True; run.font.size = Pt(12); run.font.name = '黑体'
    run.element.rPr.rFonts.set(qn('w:eastAsia'), '黑体')

    headers = ['编号', '风险项', '描述', '严重程度', '发生概率', '缓释措施']
    table = doc.add_table(rows=len(risks)+1, cols=len(headers), style='Table Grid')
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(headers):
        cell = table.rows[0].cells[i]; cell.text = h
        for para in cell.paragraphs:
            for r in para.runs:
                r.bold = True; r.font.size = Pt(8.5)
    for idx, risk in enumerate(risks):
        row = table.rows[idx+1]
        vals = [risk.get('id',''), risk.get('name',''), risk.get('desc',''),
                risk.get('severity',''), risk.get('probability',''), risk.get('mitigation','')]
        for c, val in enumerate(vals):
            row.cells[c].text = val
            for para in row.cells[c].paragraphs:
                for r in para.runs:
                    r.font.size = Pt(8)
    doc.add_paragraph()


def add_exit_strategy(doc, exit_items: list[dict] = None, strategies: list[dict] = None):
    """插入处置路径与退出策略。"""
    if exit_items:
        p = doc.add_paragraph()
        run = p.add_run('抵押物处置路径')
        run.bold = True; run.font.size = Pt(12); run.font.name = '黑体'
        run.element.rPr.rFonts.set(qn('w:eastAsia'), '黑体')

        headers = ['抵押物', '处置方式', '预计周期', '关键障碍/风险']
        table = doc.add_table(rows=len(exit_items)+1, cols=len(headers), style='Table Grid')
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        for i, h in enumerate(headers):
            cell = table.rows[0].cells[i]; cell.text = h
            for para in cell.paragraphs:
                for r in para.runs:
                    r.bold = True; r.font.size = Pt(9)
        for idx, item in enumerate(exit_items):
            row = table.rows[idx+1]
            vals = [item.get('asset',''), item.get('method',''),
                    item.get('period',''), item.get('risk','')]
            for c, val in enumerate(vals):
                row.cells[c].text = val
                for para in row.cells[c].paragraphs:
                    for r in para.runs:
                        r.font.size = Pt(8.5)
        doc.add_paragraph()

    if strategies:
        p = doc.add_paragraph()
        run = p.add_run('退出策略')
        run.bold = True; run.font.size = Pt(12); run.font.name = '黑体'
        run.element.rPr.rFonts.set(qn('w:eastAsia'), '黑体')

        headers = ['策略', '周期', '适用场景', '说明']
        table = doc.add_table(rows=len(strategies)+1, cols=len(headers), style='Table Grid')
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        for i, h in enumerate(headers):
            cell = table.rows[0].cells[i]; cell.text = h
            for para in cell.paragraphs:
                for r in para.runs:
                    r.bold = True; r.font.size = Pt(9)
        for idx, s in enumerate(strategies):
            row = table.rows[idx+1]
            vals = [s.get('name',''), s.get('period',''), s.get('scenario',''), s.get('desc','')]
            for c, val in enumerate(vals):
                row.cells[c].text = val
                for para in row.cells[c].paragraphs:
                    for r in para.runs:
                        r.font.size = Pt(8.5)
        doc.add_paragraph()


def add_due_diligence_checklist(doc, must_checks: list[str] = None,
                                suggest_checks: list[str] = None,
                                bonus_checks: list[str] = None):
    """插入收购前尽调清单（三级）。"""
    if not any([must_checks, suggest_checks, bonus_checks]):
        return

    p = doc.add_paragraph()
    run = p.add_run('收购前尽调清单')
    run.bold = True; run.font.size = Pt(12); run.font.name = '黑体'
    run.element.rPr.rFonts.set(qn('w:eastAsia'), '黑体')

    levels = [
        ('必查项（不完成不报价）', must_checks),
        ('建议查项（影响定价）', suggest_checks),
        ('加分项（有助于谈判）', bonus_checks),
    ]
    for level_name, items in levels:
        if not items:
            continue
        p = doc.add_paragraph()
        p.paragraph_format.first_line_indent = Cm(0.74)
        run = p.add_run(f'【{level_name}】')
        run.bold = True; run.font.size = Pt(11); run.font.name = '仿宋'
        run.element.rPr.rFonts.set(qn('w:eastAsia'), '仿宋')

        for item in items:
            p = doc.add_paragraph()
            p.paragraph_format.first_line_indent = Cm(1.5)
            run = p.add_run(f'□ {item}')
            run.font.size = Pt(11); run.font.name = '仿宋'
            run.element.rPr.rFonts.set(qn('w:eastAsia'), '仿宋')


# ═══════════════════════════════════════════════════════════════
# 主入口
# ═══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    # ── 深圳市澜海创思系统有限公司 数据 ──
    filepath = generate_report(
        output_dir=r"D:\SJX\债权分析报告",
        company_name="深圳市澜海创思系统有限公司",

        # 债权信息
        total_debt_wan=537.99,
        principal_wan=510.97,
        interest_wan=24.15,
        expenses_wan=2.87,

        # 债权人
        creditor="【请补充】",

        # 被执行人（债务人）
        debtor_company_type="非上市公司",
        debtor_status_tags=["存续"],
        debtor_registered_capital="100万元",
        debtor_paid_capital="100万元",
        debtor_unpaid_capital="0元",
        debtor_is_one_person=True,
        debtor_shareholders=[
            {"name": "庞晰", "ratio": "100%", "is_guarantor": True}
        ],
        debtor_final_closure_count=0,  # 待确认
        debtor_final_closure_unpaid="",
        debtor_litigation_count=1,  # 至少1案（AMC不良债权处置）

        # 保证人
        guarantors=[
            {"name": "庞晰", "id_card": "【请补充】", "status_tags": ["法定代表人", "唯一股东"]}
        ],

        # 案件信息
        cause_of_action="【请补充】",
        execution_basis="【请补充】",
        execution_case_number="【请补充】",
        execution_closure_date="",
        execution_subject_wan=537.99,
        execution_unpaid_wan=None,
        execution_court="【请补充】",

        # 抵押物
        collateral_desc="深圳市龙华区民治街道世纪春城一期6栋A座2单元203",
        collateral_unit_price_range="4.5万元-5.5万元/㎡",
        collateral_total_value_range="506万元-619万元",
        collateral_area="112.57",
        collateral_usage="住宅",
        collateral_status="已处置（实际回款金额待确认）",

        # 结论
        conclusion="""
一、债权概况
债权总额537.99万元，其中本金510.97万元（占比94.98%），利息24.15万元，代垫费用2.87万元。
该债权已被越秀金融资产公司列入不良债权处置公告（2025年5月），担保方式为"保证+抵押"。

二、债务人状况
深圳市澜海创思系统有限公司成立于2017年10月16日，注册资本100万元（已全额实缴），为自然人独资有限责任公司（统一社会信用代码：91440300MA5ERRDD9X），目前工商状态存续。公司规模极小：2023年报显示参保人数仅1人，属于微型企业。2019年3月法定代表人及股东由陈少斌变更为庞晰。

三、还款能力评估
1. 公司注册资本仅100万元，远低于债务总额537.99万元，公司自身资产偿债能力严重不足。
2. 公司实缴资本100万元，无未实缴部分可追索。
3. 庞晰为唯一股东（100%持股），根据《公司法》第63条，一人有限责任公司的股东不能证明公司财产独立于自己财产的，应当对公司债务承担连带责任。
4. 庞晰同时为本案保证人，承担个人连带保证责任。

四、抵押物情况
抵押物为深圳市龙华区世纪春城一期6栋A座2单元203住宅，112.57㎡。该区域二手房市场均价约4.5万-5.5万/㎡，市场估值约506万-619万元。司法拍卖通常按评估价70%-80%起拍，预计拍卖回款约350万-500万元。抵押物已处置——实际回款金额待确认。

五、风险提示
1. 若抵押物处置回款不足以覆盖全部债权，差额部分需向保证人庞晰追偿。
2. 庞晰个人偿债能力需进一步调查（名下其他房产、存款、股权等）。
3. 公司工商状态仍为"存续"，但2023年仅1人参保，经营实质存疑。
4. 需确认是否已有生效判决/执行裁定，以及执行法院和案号。

六、建议进一步尽调
1. 查询中国执行信息公开网，确认庞晰是否已被列为被执行人/失信/限高。
2. 确认抵押物处置的具体回款金额及分配方案。
3. 查询庞晰名下其他资产（不动产、车辆、银行账户）。
4. 确认本案执行法院、案号及终本日期。
5. 核实是否存在其他债权人及债权顺位。
        """.strip(),

        data_sources="天眼查（公开工商信息）、越秀金融资产公司债权处置公告（2025年5月）、用户提供",
    )

    print(f'\n文件路径: {filepath}')
