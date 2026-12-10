# -*- coding: utf-8 -*-
"""dig_export.py — 动土安全作业票 Word 导出，对齐 Word 原件"""
import json
from docx import Document
from docx.shared import Pt, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

COLS = [12.0,4.875,3.125,12.0,4.875,3.125,12.0,4.875,3.125,12.0,4.875,3.125,12.0,4.875]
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
    r=p.add_run(text or "")
    _font(r,size,bold)
    if bg: _shd(cell,bg)
    return cell

def _mg(tbl,r1,c1,r2,c2):
    return tbl.cell(r1,c1).merge(tbl.cell(r2,c2))

def _fmt(s):
    if not s: return ""
    try:
        from datetime import datetime as _dt
        dt=_dt.strptime(str(s)[:19],'%Y-%m-%d %H:%M:%S')
        return f"{dt.year%100}年{dt.month}月{dt.day}日{dt.hour}时{dt.minute:02d}分"
    except: return str(s)[:19]

DIG_TEXTS = [
    "地下电力电缆、通信电（光）缆、局域网络电（光）缆已确认，保护措施已落实",
    "地下管线、消防管线、工艺管线已确认，保护措施已落实",
    "已按作业方案图划线和立桩",
    "作业现场围栏、警戒线、警告牌、夜间警示灯已按要求设置",
    "已进行放坡处理和固壁支撑",
    "道路施工作业已报交通、消防、安全监督部门、应急中心",
    "现场夜间有充足照明：A.36V、24V、12V防水型灯；B.36V、24V、12V防爆型灯",
    "作业人员配备有必要的个人防护装备",
    "易燃易爆、有毒气体存在的场所动土深度超过1.2m，已按照受限空间作业要求采取了措施",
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
    pr=p.add_run("附件8：动土安全作业票"); _font(pr,15,True)
    p.paragraph_format.space_after=Pt(2)

    tbl=d.add_table(rows=1, cols=14); tbl.style='Table Grid'
    tbl.alignment=WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit=False
    tot=sum(COLS)
    for i,w in enumerate(COLS):
        tbl.columns[i].width=Cm(19.0*w/tot)
    LB="E8E8E8"

    def add_row(cells):
        row=tbl.add_row()
        idx=0; ri=len(tbl.rows)-1
        for span, txt, sz, bd, bg, al in cells:
            c0=idx; c1=idx+span-1
            if span>1: cell=_mg(tbl,ri,c0,ri,c1)
            else: cell=tbl.cell(ri,c0)
            _c(cell, txt, sz, bd, bg, al)
            idx+=span
        return row

    _c(_mg(tbl,0,0,0,13), "附件8 动土安全作业票", 14, True)
    add_row([
        (2,"申请科室  %s" % (t.get('apply_dept','') or ''),7,True,LB,"center"),
        (2,"工程科室  %s" % (t.get('eng_dept','') or ''),7,True,LB,"center"),
        (3,"申请人  %s" % (t.get('applicant','') or ''),7,True,LB,"center"),
        (2,"作业票编号  %s" % (t.get('ticket_no','') or ''),7,True,LB,"center"),
        (2,"工程编号  %s" % (t.get('project_no','') or ''),7,True,LB,"center"),
        (3,"作业单位  %s" % (t.get('work_unit','') or ''),7,True,LB,"center"),
    ])
    st=_fmt(t.get('start_time','')) or t.get('start_time','') or ''
    et=_fmt(t.get('end_time','')) or t.get('end_time','') or ''
    tm=f"自{st}至{et}" if st or et else ""
    add_row([(4,"作业实施时间",7,True,LB,"center"),(10,tm,7,False,None,"center")])
    add_row([(4,"作业地点",7,True,LB,"center"),(10,t.get('work_place','') or '',7,False,None,"center")])
    add_row([(4,"作业内容",7,True,LB,"center"),(10,t.get('work_content','') or '',7,False,None,"center")])
    add_row([(4,"作业范围、内容、方式\n（包括深度、面积，并附简图）",7,True,LB,"center"),(10,t.get('dig_range','') or '',7,False,None,"center")])
    add_row([(4,"风险辨识结果",7,True,LB,"center"),(10,t.get('risk','') or '',7,False,None,"center")])
    add_row([(4,"关联特殊作业及\n安全作业票编号",7,True,LB,"center"),(10,t.get('related_ticket','') or '',7,False,None,"center")])
    add_row([(4,"作业负责人",7,True,LB,"center"),(10,t.get('leader','') or '',7,False,None,"center")])
    add_row([(4,"监护人",7,True,LB,"center"),(10,t.get('guard','') or '',7,False,None,"center")])

    add_row([(1,"序号",7,True,LB,"center"),(10,"安全措施",7,True,LB,"center"),(2,"是否涉及",7,True,LB,"center"),(1,"确认人",7,True,LB,"center")])
    for i in range(10):
        txt=DIG_TEXTS[i] if i<len(DIG_TEXTS) else ""
        inv=""
        if i < len(measures):
            v=measures[i].get('involved')
            if v==1: inv="√"
            elif v==0: inv="×"
            elif v=="": inv="√或×"
            else: inv=str(v) if v is not None else "√或×"
        else: inv="√或×" if i<9 else ""
        confirmer=t.get('worker','') if i==0 else ""
        if i==9:
            extra=t.get('other_measures','') or ''
            if extra: txt+=f"  {extra}"
        add_row([(1,str(i+1),7,False,None,"center"),(10,txt,7,False,None,"left"),(2,inv,7,False,None,"center"),(1,confirmer,7,False,None,"center")])

    add_row([(3,"安全交底人",7,True,LB,"center"),(3,t.get('discloser','') or '',7,False,None,"center"),(3,"接受交底人",7,True,LB,"center"),(5,t.get('discloser_to','') or '',7,False,None,"center")])
    add_row([(3,"作业人员",7,True,LB,"center"),(11,t.get('worker','') or '',7,False,None,"center")])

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
        row=add_row([(14,f"{lab}          {agr}          {sg}          {tm2}",7,False,None,"left")])

    for i, h in enumerate([1.0,0.6,0.4,0.4,0.4,0.4,0.4,0.4,0.4,0.4]+[0.4]*10+[0.4,0.4]+[0.4]*4):
        if i < len(tbl.rows):
            tbl.rows[i].height=Cm(h); tbl.rows[i].height_rule=None

    # 文字说明页
    d.add_page_break()
    paras=[
        "作业票管理：",
        "（1）动土作业审批人员应到现场核对图纸。查验标志，检查确认安全措施后方可签发作业票。",
        "（2）动土作业由施工管理人员提出申请，由科室安全员（或班长）审核、安全部同意，科室负责人批准。",
        "（3）严禁涂改、转借作业票，不得擅自变更动土作业内容、扩大作业范围或转移作业地点。",
        "（4）一个施工点、一个施工周期内办理一张作业票。",
    ]
    for ptxt in paras:
        p=d.add_paragraph()
        p.paragraph_format.first_line_indent=Cm(0.74)
        p.paragraph_format.line_spacing=1.5
        p.alignment=WD_ALIGN_PARAGRAPH.JUSTIFY
        rr=p.add_run(ptxt)
        _font(rr,11, ptxt.startswith("作业票管理"), "仿宋_GB2312" if not ptxt.startswith("作业票管理") else "宋体")
    d.save(out); return out
