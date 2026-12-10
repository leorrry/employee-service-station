# -*- coding: utf-8 -*-
"""lift_export.py — 吊装安全作业票 Word 导出，对齐 Word 附件7"""
import json
from docx import Document
from docx.shared import Pt, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

COLS = [13.0,4.875,3.125,13.0,5.375,6.375,13.0,13.0,6.125,3.375,3.125,13.0,3.5,6.75]
def _font(run, size, bold, east="宋体"):
    run.font.size=Pt(size); run.font.bold=bold
    run.font.name="Times New Roman"
    run._element.rPr.rFonts.set(qn('w:eastAsia'), east)
def _shd(cell, color):
    tcPr=cell._tc.get_or_add_tcPr()
    shd=OxmlElement('w:shd'); shd.set(qn('w:val'),'clear'); shd.set(qn('w:color'),'auto'); shd.set(qn('w:fill'),color)
    tcPr.append(shd)
def _c(cell, text, size=9, bold=False, bg=None, align="center"):
    cell.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
    p=cell.paragraphs[0]
    p.alignment={"center":WD_ALIGN_PARAGRAPH.CENTER,"left":WD_ALIGN_PARAGRAPH.LEFT}[align]
    p.paragraph_format.space_before=Pt(0); p.paragraph_format.space_after=Pt(0)
    r=p.add_run(text or ""); _font(r,size,bold)
    if bg: _shd(cell,bg)
    return cell
def _mg(tbl,r1,c1,r2,c2): return tbl.cell(r1,c1).merge(tbl.cell(r2,c2))
def _fmt(s):
    if not s: return ""
    try:
        from datetime import datetime as _dt
        dt=_dt.strptime(str(s)[:19],'%Y-%m-%d %H:%M:%S')
        return f"{dt.year%100}年{dt.month}月{dt.day}日{dt.hour}时{dt.minute:02d}分"
    except: return str(s)[:19]

LIFT_TEXTS = [
    "一、二级吊装作业已编制吊装作业方案，已经审查批准；吊装物体形状复杂、刚度小、长径比大、精密贵重，作业条件特殊的三级吊装作业，已编制吊装作业方案，已经审查批准",
    "吊装场所如有含危险物料的设备、管道时，应制定详细吊装方案，并对设备、管道采取有效防护措施，必要时停车、放空物料，置换后再进行吊装作业",
    "作业人员已按规定佩戴个体防护装备",
    "已对起重吊装设备、钢丝绳、揽风绳、链条、吊钩等各种机具进行检查、安全可靠",
    "已明确各自分工、坚守岗位、并统一规定联络信号",
    "将建筑物、构筑物作为锚点，应经所属单位工程管理部门审查核算并批准",
    "吊装绳索、揽风绳、拖拉绳等不应与带电线路接触，并保持安全距离",
    "不应利用管道、管架、电杆、机电设备等作吊装锚点",
    "吊物捆扎坚固，未见绳打结、绳不齐现象，棱角吊物已采取衬垫措施",
    "吊装作业人员持有有效的法定资格证书",
    "起吊物的质量（t）经确认，在吊装机械的承重范围之内",
    "在吊装高度的管线、电缆桥架已做好防护措施",
    "作业现场围栏、警戒线、警告牌、夜间警示灯已按要求设置",
    "作业高度和转臂范围内无架空线路",
    "露天作业，环境风力满足作业安全需求",
    "其他安全措施：有就按实写，没有就写无",
]

def build_export(r, out):
    t=dict(r)
    try: measures=json.loads(t.get('measures') or '[]')
    except: measures=[]
    d=Document()
    for sec in d.sections:
        sec.top_margin=Cm(1.2); sec.bottom_margin=Cm(1.0)
        sec.left_margin=Cm(1.0); sec.right_margin=Cm(1.0)
        sec.page_height=Cm(29.7); sec.page_width=Cm(21.0)
    p=d.add_paragraph(); p.alignment=WD_ALIGN_PARAGRAPH.CENTER
    pr=p.add_run("附件7：吊装安全作业票"); _font(pr,15,True)
    p.paragraph_format.space_after=Pt(2)
    tbl=d.add_table(rows=1, cols=14); tbl.style='Table Grid'
    tbl.alignment=WD_TABLE_ALIGNMENT.CENTER; tbl.autofit=False
    tot=sum(COLS)
    for i,w in enumerate(COLS): tbl.columns[i].width=Cm(19.0*w/tot)
    LB="E8E8E8"
    def add_row(cells):
        row=tbl.add_row(); idx=0; ri=len(tbl.rows)-1
        for span, txt, sz, bd, bg, al in cells:
            c0=idx; c1=idx+span-1
            if span>1: cell=_mg(tbl,ri,c0,ri,c1)
            else: cell=tbl.cell(ri,c0)
            _c(cell, txt, sz, bd, bg, al); idx+=span
        return row
    _c(_mg(tbl,0,0,0,13), "附件7 吊装安全作业票", 14, True)
    add_row([
        (2,"申请科室  %s" % (t.get('apply_dept','') or ''),7,True,LB,"center"),
        (2,"工程科室  %s" % (t.get('eng_dept','') or ''),7,True,LB,"center"),
        (2,"作业单位  %s" % (t.get('work_unit','') or ''),7,True,LB,"center"),
        (2,"吊装单位  %s" % (t.get('work_unit','') or ''),7,True,LB,"center"),
        (2,"作业票编号  %s" % (t.get('ticket_no','') or ''),7,True,LB,"center"),
        (2,"工程编号  %s" % (t.get('project_no','') or ''),7,True,LB,"center"),
    ])
    st=_fmt(t.get('start_time','')) or t.get('start_time','') or ''
    et=_fmt(t.get('end_time','')) or t.get('end_time','') or ''
    tm=f"自{st}至{et}" if st or et else ""
    add_row([(2,"吊装地点",7,True,LB,"center"),(4,t.get('work_place','') or '',7,False,None,"center"),(2,"吊具名称",7,True,LB,"center"),(6,t.get('lifting_tool','') or '',7,False,None,"center")])
    add_row([(2,"吊物内容",7,True,LB,"center"),(4,t.get('lifting_content','') or '',7,False,None,"center"),(2,"吊装作业人",7,True,LB,"center"),(6,t.get('operator','') or '',7,False,None,"center")])
    add_row([(2,"司索人",7,True,LB,"center"),(4,t.get('rigger','') or '',7,False,None,"center"),(2,"监护人",7,True,LB,"center"),(6,t.get('guard','') or '',7,False,None,"center")])
    add_row([(2,"指挥人员",7,True,LB,"center"),(4,t.get('commander','') or '',7,False,None,"center"),(2,"吊物质量(t)及作业级别",7,True,LB,"center"),(6,t.get('level','') or '',7,False,None,"center")])
    add_row([(2,"风险辨识结果",7,True,LB,"center"),(12,t.get('hazard','') or '',7,False,None,"center")])
    add_row([(2,"作业实施时间",7,True,LB,"center"),(12,tm,7,False,None,"center")])
    add_row([(1,"序号",7,True,LB,"center"),(10,"安全措施",7,True,LB,"center"),(2,"是否涉及",7,True,LB,"center"),(1,"确认人",7,True,LB,"center")])
    for i in range(16):
        txt=LIFT_TEXTS[i] if i<len(LIFT_TEXTS) else ""
        inv=""
        if i < len(measures):
            v=measures[i].get('involved')
            if v==1: inv="√"
            elif v==0: inv="×"
            elif v=="": inv="√或×"
            else: inv=str(v) if v is not None else "√或×"
        else: inv="√或×" if i<15 else ""
        confirmer=t.get('rigger','') if i==0 else ""
        if i==15:
            extra=t.get('other_measures','') or ''
            if extra: txt+=f"  {extra}"
        add_row([(1,str(i+1),7,False,None,"center"),(10,txt,6,False,None,"left"),(2,inv,7,False,None,"center"),(1,confirmer,7,False,None,"center")])
    add_row([(2,"安全交底人",7,True,LB,"center"),(2,t.get('discloser','') or '',7,False,None,"center"),(2,"接受交底人",7,True,LB,"center"),(8,t.get('discloser_to','') or '',7,False,None,"center")])

    def _op(remark, rejected):
        remark=(remark or '').strip()
        if rejected: return ("驳回：%s"%remark) if remark else "驳回"
        return remark or "同意"
    safety_at=t.get('safety_at') or ''
    eng_at=t.get('eng_at') or ''
    completed_at=t.get('completed_at') or ''
    safety_rejected=t.get('status')=='rejected' and not eng_at
    eng_rejected=t.get('status')=='rejected' and eng_at
    ops=[
        ("申请科室意见：","同意",f"签字：{t.get('applicant','') or ''}",_fmt(t.get('created_at',''))),
        ("安全部意见：",_op(t.get('safety_remark'),safety_rejected) if safety_at else "",f"签字：{t.get('safety_by','') or ''}",_fmt(safety_at)),
        ("审批部门意见：",_op(t.get('eng_remark'),eng_rejected) if eng_at else "",f"签字：{t.get('eng_by','') or ''}",_fmt(eng_at)),
        ("完工验收：","同意" if completed_at else "",f"签字：{t.get('applicant','') or ''}" if completed_at else "签字：",_fmt(completed_at)),
    ]
    for lab, agr, sg, tm2 in ops:
        add_row([(14,f"{lab}          {agr}          {sg}          {tm2}",7,False,None,"left")])
    for i, h in enumerate([1.0,0.7,0.4,0.4,0.4,0.4,0.4,0.4,0.4,0.4]+[0.4]*16+[0.4]+[0.4]*4):
        if i < len(tbl.rows):
            tbl.rows[i].height=Cm(h); tbl.rows[i].height_rule=None

    d.add_page_break()
    paras=[
        "作业分级：",
        "一级吊装作业吊物质量大于100t；二级吊装作业吊物质量大于等于40t至小于等于100t；三级吊装作业吊物质量小于40t；吊装质量小于10t的作业可不办理《吊装票》，但应进行风险分析，并确保措施可靠。",
        "二、作业票管理",
        "（1）一级吊装作业由施工管理人员提出申请后，由科室负责人审核、安全部同意，经分管领导、安全总监和主要负责人审批后，报公司分管领导审批，作业票交现场吊装指挥。",
        "（2）二级吊装作业由施工管理人员提出申请后，由科室负责人审核、安全部同意，经分管领导和安全总监审批后，作业票交现场吊装指挥。",
        "（3）三级吊装作业由施工管理人员提出申请后，由科室安全员（或班长）审核、安全部同意，科室负责人批准，作业票交现场吊装指挥。",
    ]
    for ptxt in paras:
        p=d.add_paragraph()
        p.paragraph_format.first_line_indent=Cm(0.74)
        p.paragraph_format.line_spacing=1.5
        p.alignment=WD_ALIGN_PARAGRAPH.JUSTIFY
        rr=p.add_run(ptxt)
        _font(rr,11, ptxt.startswith(("作业分级","二、")), "仿宋_GB2312" if not ptxt.startswith(("作业分级","二、")) else "宋体")
    d.save(out); return out
