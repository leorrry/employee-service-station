# -*- coding: utf-8 -*-
"""high_export.py — 高处安全作业票 Word 导出，对齐 Word 附件6"""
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

HIGH_TEXTS = [
    "作业人员身体条件符合要求",
    "作业人员着装符合工作要求",
    "作业人员佩戴符合标准要求的安全帽、安全带，有可能散发有毒气体的场所携带正压式空气呼吸器或面罩备用",
    "作业人员携带有工具袋及安全绳",
    "现场搭设的脚手架、防护网、围栏符合安全规定",
    "垂直分层作业中间有隔离设施",
    "梯子、绳子符合安全规定",
    "轻型棚的承重梁、柱能承重作业过程最大负荷的要求",
    "作业人员在不承重物处作业所搭设的承重板稳定牢固",
    "采光、夜间作业照明符合作业要求，（需采用并已采用/无需采用）防爆灯",
    "30m以上高处作业配备通讯、联络工具",
    "作业现场四周已设警戒区",
    "露天作业，风力满足作业安全要求",
    "其他安全措施：有或无",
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
    pr=p.add_run("附件6：高处安全作业票"); _font(pr,15,True)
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
    _c(_mg(tbl,0,0,0,13), "附件6 高处安全作业票", 14, True)
    add_row([
        (2,"申请科室  %s" % (t.get('apply_dept','') or ''),7,True,LB,"center"),
        (2,"工程科室  %s" % (t.get('eng_dept','') or ''),7,True,LB,"center"),
        (3,"申请人  %s" % (t.get('applicant','') or ''),7,True,LB,"center"),
        (2,"施工员  %s" % (t.get('worker','') or ''),7,True,LB,"center"),
        (3,"作业票编号  %s" % (t.get('ticket_no','') or ''),7,True,LB,"center"),
        (2,"工程编号  %s" % (t.get('project_no','') or ''),7,True,LB,"center"),
    ])
    st=_fmt(t.get('start_time','')) or t.get('start_time','') or ''
    et=_fmt(t.get('end_time','')) or t.get('end_time','') or ''
    tm=f"自{st}至{et}" if st or et else ""
    add_row([(3,"作业时间",7,True,LB,"center"),(11,tm,7,False,None,"center")])
    add_row([(3,"作业地点",7,True,LB,"center"),(4,t.get('work_place','') or '',7,False,None,"center"),(3,"作业内容",7,True,LB,"center"),(4,t.get('work_content','') or '',7,False,None,"center")])
    add_row([(3,"作业高度",7,True,LB,"center"),(4,(t.get('work_height','') or '')+" M",7,False,None,"center"),(3,"高处作业级别",7,True,LB,"center"),(4,t.get('level','') or '',7,False,None,"center")])
    add_row([(3,"作业单位",7,True,LB,"center"),(4,t.get('work_unit','') or '',7,False,None,"center"),(3,"监护人",7,True,LB,"center"),(4,t.get('guard','') or '',7,False,None,"center")])
    add_row([(3,"作业人",7,True,LB,"center"),(4,t.get('operator','') or '',7,False,None,"center"),(3,"作业人证号",7,True,LB,"center"),(4,t.get('cert_no','') or '',7,False,None,"center")])
    add_row([(3,"涉及其他危险作业及\n作业票编号",7,True,LB,"center"),(11,t.get('related_ticket','') or '',7,False,None,"center")])
    add_row([(3,"危害辨识",7,True,LB,"center"),(11,t.get('hazard','') or '',7,False,None,"center")])
    add_row([(1,"序号",7,True,LB,"center"),(10,"安全措施",7,True,LB,"center"),(2,"是否涉及",7,True,LB,"center"),(1,"确认人",7,True,LB,"center")])
    for i in range(14):
        txt=HIGH_TEXTS[i] if i<len(HIGH_TEXTS) else ""
        inv=""
        if i < len(measures):
            v=measures[i].get('involved')
            if v==1: inv="√"
            elif v==0: inv="×"
            elif v=="": inv="√或×"
            else: inv=str(v) if v is not None else "√或×"
        else: inv="√或×" if i<13 else ""
        confirmer=t.get('worker','') if i==0 else ""
        if i==13:
            extra=t.get('other_measures','') or ''
            if extra: txt+=f"  {extra}"
        add_row([(1,str(i+1),7,False,None,"center"),(10,txt,6,False,None,"left"),(2,inv,7,False,None,"center"),(1,confirmer,7,False,None,"center")])
    add_row([(3,"安全交底人",7,True,LB,"center"),(3,t.get('discloser','') or '',7,False,None,"center"),(3,"接受交底人",7,True,LB,"center"),(5,t.get('discloser_to','') or '',7,False,None,"center")])
    add_row([(3,"高处作业人",7,True,LB,"center"),(11,t.get('operator','') or '',7,False,None,"center")])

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
    for i, h in enumerate([1.0,0.6,0.4,0.4,0.4,0.4,0.4,0.4,0.4,0.4]+[0.4]*14+[0.4,0.4]+[0.4]*4):
        if i < len(tbl.rows):
            tbl.rows[i].height=Cm(h); tbl.rows[i].height_rule=None

    d.add_page_break()
    paras=[
        "高处作业分级",
        "分类方法：",
        "不存在a～i列出的任一种客观危险因素的高处作业按上表规定的A类法分级，存在a～i列出的一种或一种以上客观危险因素的高处作业按上表规定的B类法分级。",
        "（a）阵风风力五级（风速8.0m/s）以上；",
        "（b）平均气温等于或低于5℃的作业环境；",
        "（c）接触冷水温度等于或低于12℃的作业；",
        "（d）作业场地有冰、雪、霜、油、水等易滑物；",
        "（e）作业场所光线不足或能见度差；",
        "（f）作业活动范围与危险电压带电体的距离小于规定值；",
        "（g）摆动、立足处不是平面或只有很小的平面，即任一边小于500mm的矩形平面、直径小于500mm的圆形平面或具有类似尺寸的其他形状的平面，致使作业者无法维持正常姿势；",
        "（h）存在有毒气体或空气中含氧量低于19.5%（体积分数）的作业环境；",
        "（i）可能会引起各种灾害事故的作业环境和抢救突然发生的各种灾害事故。",
        "二、作业票管理",
        "（1）一级高处作业和在坡度大于45°的斜坡上面的高处作业，由科室安全员（或班长）审核、安全部同意，科室负责人批准。",
        "（2）二级、三级高处作业及下列情形的高处作业，由科室负责人同意，由安全部审核，分管负责人和安全总监批准。",
        "（3）特级高处作业及下列情形的高处作业，由工程科室负责人和安全部审核后，经分管领导、安全总监和主要负责人审批后，报公司分管领导审批。",
        "（4）安全作业票的有效期最长为7天。当作业中断，再次作业前，应重新对环境条件和安全措施进行确认。",
    ]
    for ptxt in paras:
        p=d.add_paragraph()
        p.paragraph_format.first_line_indent=Cm(0.74)
        p.paragraph_format.line_spacing=1.5
        p.alignment=WD_ALIGN_PARAGRAPH.JUSTIFY
        rr=p.add_run(ptxt)
        _font(rr,11, ptxt.startswith(("高处作业分级","二、")), "仿宋_GB2312" if not ptxt.startswith(("高处作业分级","二、")) else "宋体")
    d.save(out); return out
