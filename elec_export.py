# -*- coding: utf-8 -*-
"""elec_export.py — 临时用电安全作业票 Word 导出，对齐 Word 原件"""
import json
from docx import Document
from docx.shared import Pt, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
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
    from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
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

ELEC_TEXTS = [
    "作业人员持有电工作业操作证",
    "在防爆场所使用的临时电源、元器件和线路达到相应的防爆等级要求",
    "临时用电的单相和混用线路要求按照TN-S三相五线制方式接线",
    "临时用电线路如架高敷设，在作业现场敷设高度应不低于2.5m,跨越道路高度应不低于5m",
    "临时用电线路如沿墙面或地面敷设，已沿建筑物墙体根部敷设，穿越道路或其他易受机械损伤的区域，已釆取防机械损伤的措施；在电缆敷设路径附近，已釆取防止火花损伤电缆的措施",
    "临时用电线路架空进线未采用裸线，未在树或脚手架上架设",
    "暗管埋设及地下电缆线路设有“走向标志”和“安全标志”，电缆埋深大于 0.7m",
    "现场临时用配电盘、箱有防雨措施，并可靠接地",
    "临时用电设施有漏电保护器，移动工具、手持工具已采取防漏电的安全措施 “一机一闸一保护”",
    "上级开关已断电、加锁，并挂安全警示标牌；用电设备、线路容量、负荷符合要求",
    "其他相关特殊作业已办理相应安全作业票",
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
    pr=p.add_run("临时用电安全作业票"); _font(pr,15,True)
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
        idx=0
        ri=len(tbl.rows)-1
        for span, txt, sz, bd, bg, al in cells:
            c0=idx; c1=idx+span-1
            if span>1: cell=_mg(tbl,ri,c0,ri,c1)
            else: cell=tbl.cell(ri,c0)
            _c(cell, txt, sz, bd, bg, al)
            idx+=span
        return row

    # R01 标题
    _c(_mg(tbl,0,0,0,13), "临时用电安全作业票", 14, True)
    # R02 六段
    add_row([
        (3, "申请科室  %s" % (t.get('apply_dept','') or ''), 9, True, LB, "center"),
        (2, "工程科室  %s" % (t.get('eng_dept','') or ''), 9, True, LB, "center"),
        (3, "申请人  %s" % (t.get('applicant','') or ''), 9, True, LB, "center"),
        (1, "施工员  %s" % (t.get('worker','') or ''), 9, True, LB, "center"),
        (3, "作业票编号  %s" % (t.get('ticket_no','') or ''), 9, True, LB, "center"),
        (2, "工程编号  %s" % (t.get('project_no','') or ''), 8, True, LB, "center"),
    ])
    # R03 作业时间
    st=_fmt(t.get('start_time','')) or t.get('start_time','') or ''
    et=_fmt(t.get('end_time','')) or t.get('end_time','') or ''
    tm=f"自{st}至{et}" if st or et else ""
    add_row([(3,"作业时间",9,True,LB,"center"),(11,tm,9,False,None,"center")])
    # R04 作业地点 / 作业单位
    add_row([(3,"作业地点",9,True,LB,"center"),(4,t.get('work_place','') or '',9,False,None,"center"),(3,"作业单位",9,True,LB,"center"),(4,t.get('work_unit','') or '',9,False,None,"center")])
    # R05 电源接入点 / 工作电压
    add_row([(3,"电源接入点",9,True,LB,"center"),(4,t.get('power_point','') or '',9,False,None,"center"),(3,"工作电压",9,True,LB,"center"),(4,t.get('work_voltage','') or '',9,False,None,"center")])
    # R06 用电设备及功率 / 监护人
    add_row([(3,"用电设备及功率",9,True,LB,"center"),(4,t.get('equip_power','') or '',9,False,None,"center"),(3,"监护人",9,True,LB,"center"),(4,t.get('guard','') or '',9,False,None,"center")])
    # R07 作业人(电工) / 电工证号
    add_row([(3,"作业人",9,True,LB,"center"),(4,t.get('operator','') or '',9,False,None,"center"),(3,"电工证号",9,True,LB,"center"),(4,t.get('cert_no','') or '',9,False,None,"center")])
    # R08 危险辨识
    add_row([(3,"危险辨识",9,True,LB,"center"),(11,t.get('hazard','') or '',9,False,None,"center")])
    # R09 关联特殊作业
    add_row([(3,"关联特殊作业\n及安全作业票编号",8,True,LB,"center"),(11,t.get('related_ticket','') or '',9,False,None,"center")])

    # R10 表头
    add_row([(1,"序号",9,True,LB,"center"),(10,"安全措施",9,True,LB,"center"),(2,"是否涉及",9,True,LB,"center"),(1,"确认人",9,True,LB,"center")])

    for i in range(12):
        txt=ELEC_TEXTS[i] if i<len(ELEC_TEXTS) else ""
        inv=""
        if i < len(measures):
            v=measures[i].get('involved')
            if v==1: inv="√"
            elif v==0: inv="×"
            elif v=="": inv="√或×"
            else: inv=str(v) if v is not None else "√或×"
        else: inv="√或×" if i<11 else ""
        confirmer=t.get('worker','') if i==0 else ""
        if i==11:
            extra=t.get('other_measures','') or ''
            if extra: txt+=f"  {extra}"
        add_row([(1,str(i+1),9,False,None,"center"),(10,txt,7,False,None,"left"),(2,inv,9,False,None,"center"),(1,confirmer,8,False,None,"center")])

    # 交底人
    add_row([(2,"安全交底人",9,True,LB,"center"),(2,t.get('discloser','') or '',9,False,None,"center"),(2,"接受交底人",9,True,LB,"center"),(8,t.get('discloser_to','') or '',9,False,None,"center")])

    # 审批意见 5 行（含安全总监李四）
    def _op(remark, rejected):
        remark=(remark or '').strip()
        if rejected: return ("驳回：%s"%remark) if remark else "驳回"
        return remark or "同意"
    safety_at=t.get('safety_at') or ''
    eng_at=t.get('eng_at') or ''
    director_at=t.get('director_at') or ''
    completed_at=t.get('completed_at') or ''
    safety_rejected=t.get('status')=='rejected' and not eng_at and not director_at
    eng_rejected=t.get('status')=='rejected' and eng_at and not director_at
    director_rejected=t.get('status')=='rejected' and director_at
    ops=[
        ("申请科室意见：","同意",f"签字：{t.get('applicant','') or ''}",_fmt(t.get('created_at',''))),
        ("安全部意见：",_op(t.get('safety_remark'),safety_rejected) if safety_at else "",f"签字：{t.get('safety_by','') or ''}",_fmt(safety_at)),
        ("审批部门意见：",_op(t.get('eng_remark'),eng_rejected) if eng_at else "",f"签字：{t.get('eng_by','') or ''}",_fmt(eng_at)),
        ("安全总监意见：",_op(t.get('director_remark'),director_rejected) if director_at else "",f"签字：{t.get('director_by','') or ''}",_fmt(director_at)),
        ("完工验收：","同意" if completed_at else "",f"签字：{t.get('applicant','') or ''}" if completed_at else "签字：",_fmt(completed_at)),
    ]
    for lab, agr, sg, tm2 in ops:
        row=add_row([(14,f"{lab}          {agr}          {sg}          {tm2}",9,False,None,"left")])

    # 行高
    for i, h in enumerate([1.0,0.74,0.40,0.40,0.40,0.40,0.40,0.40,0.40,0.40]+[0.40]*12+[0.40]+[0.40]*5):
        if i < len(tbl.rows):
            tbl.rows[i].height=Cm(h); tbl.rows[i].height_rule=None

    # 文字说明页
    d.add_page_break()
    paras=[
        "一、\u3000作业票管理",
        "（1）公司内部的临时用电，由需用电科室提出申请，落实安全措施，确定现场安全监护人，填写《临时用电安全作业票》，安全部审核，经设备部负责人和安全总监审批同意后，安排设备部专职电工负责接、拆电源线。",
        "（2）施工现场临时用电确需公司设备部电工作业的，审批流程同上。",
        "（3）施工现场（管道安装）临时用电，需劳务单位电工作业的，由施工管理人员提出申请，落实安全措施，确定现场安全监护人，填写《临时用电安全作业票》，由科室安全员（或班长）审核、安全部同意，经工程责任科室负责人和安全总监审批后，方可接、拆电源线。",
        "二、\u3000作业票有效期",
        "临时用电时间一般不超过15天，特殊情况不应超过30天；用于动火、受限空间作业的临时用电时间应和相应作业时间一致。",
    ]
    for ptxt in paras:
        p=d.add_paragraph()
        p.paragraph_format.first_line_indent=Cm(0.74)
        p.paragraph_format.line_spacing=1.5
        p.alignment=WD_ALIGN_PARAGRAPH.JUSTIFY
        rr=p.add_run(ptxt)
        _font(rr,11, ptxt.startswith(("一、","二、")), "仿宋_GB2312" if not ptxt.startswith(("一、","二、")) else "宋体")
    d.save(out); return out
