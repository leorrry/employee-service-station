# -*- coding: utf-8 -*-
"""hotwork_export.py — 14列Word导出，1:1复刻Excel A1:N30"""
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
    pr=p.add_run("动火安全作业票"); _font(pr,15,True)
    p.paragraph_format.space_after=Pt(2)

    tbl=d.add_table(rows=1, cols=14); tbl.style='Table Grid'
    tbl.alignment=WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit=False
    tot=sum(COLS)
    for i,w in enumerate(COLS):
        tbl.columns[i].width=Cm(19.0*w/tot)
    LB="E8E8E8"

    def add_row(cells):
        """cells: list of (colspan, text, size, bold, bg, align)"""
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
    r0=tbl.rows[0]
    _c(_mg(tbl,0,0,0,13), "动火安全作业票", 14, True)
    # R02 六段：申请部门|工程科室|申请人|施工员|作业票编号|工程编号（与填写页14列、全部lb表头样式对齐）
    add_row([
        (3, "申请部门  %s" % (t.get('apply_dept','') or ''), 9, True, LB, "center"),
        (2, "工程科室  %s" % (t.get('eng_dept','') or ''), 9, True, LB, "center"),
        (3, "申请人  %s" % (t.get('applicant','') or ''), 9, True, LB, "center"),
        (1, "施工员  %s" % (t.get('worker','') or ''), 9, True, LB, "center"),
        (3, "作业票编号  %s" % (t.get('ticket_no','') or ''), 9, True, LB, "center"),
        (2, "工程编号  %s" % (t.get('project_no','') or ''), 8, True, LB, "center"),
    ])

    # R03 级别
    lv=t.get('level','')
    lm={"一级":"一级□   二级□   三级□","二级":"一级□   二级□   三级□","三级":"一级□   二级□   三级□"}.get(lv,"一级□   二级□   三级□")
    # 用■标记选中
    if lv=="一级": lm="一级■   二级□   三级□"
    elif lv=="二级": lm="一级□   二级■   三级□"
    elif lv=="三级": lm="一级□   二级□   三级■"
    add_row([(3,"动火作业级别",9,True,LB,"center"),(11,lm,9,False,None,"center")])

    # R04 方式
    add_row([(3,"动火方式",9,True,LB,"center"),(11,t.get('method','') or '焊接/切割/热熔/烘烤',9,False,None,"center")])
    # R05 时间
    st=_fmt(t.get('start_time','')) or t.get('start_time','') or ''
    et=_fmt(t.get('end_time','')) or t.get('end_time','') or ''
    tm=f"自{st}至{et}" if st or et else ""
    add_row([(3,"动火时间",9,True,LB,"center"),(11,tm,9,False,None,"center")])
    # R06 作业单位 / 作业人
    add_row([(3,"作业单位",9,True,LB,"center"),(4,t.get('work_unit','') or '',9,False,None,"center"),(3,"动火作业人\n及证书编号",8,True,LB,"center"),(4,t.get('cert_no','') or '',9,False,None,"center")])
    # R07 现场负责人 / 监火人
    add_row([(3,"动火作业现场负责人",8,True,LB,"center"),(4,t.get('site_leader','') or '',9,False,None,"center"),(3,"监火人",9,True,LB,"center"),(4,t.get('fire_watcher','') or t.get('site_worker','') or '',9,False,None,"center")])
    # R08 分析时间 + 2空列 年月日时
    add_row([(3,"动火分析时间",9,True,LB,"center"),(4,t.get('analysis_time','') and _fmt(t.get('analysis_time','')) or t.get('analysis_time','') or '',9,False,None,"center"),(3,"年 月 日 时",8,False,None,"center"),(4,"年 月 日 时",8,False,None,"center")])
    # R09 分析地点
    add_row([(3,"分析地点名称",9,True,LB,"center"),(11,t.get('analysis_place','') or '',9,False,None,"center")])
    # R10 分析数据
    add_row([(3,"分析数据",9,True,LB,"center"),(11,t.get('analysis_data','') or '',9,False,None,"center")])
    # R11 分析人
    add_row([(3,"分析人",9,True,LB,"center"),(11,t.get('analyst','') or '',9,False,None,"center")])
    # R12 关联
    add_row([(3,"关联特殊作业\n及安全作业票编号",8,True,LB,"center"),(11,t.get('related_ticket','') or '',9,False,None,"center")])
    # R13 危害
    add_row([(3,"危害辨识",9,True,LB,"center"),(11,t.get('hazard','') or '',9,False,None,"center")])

    # R14 表头
    add_row([(1,"序号",9,True,LB,"center"),(10,"安全措施",9,True,LB,"center"),(2,"是否涉及",9,True,LB,"center"),(1,"确认人",9,True,LB,"center")])

    texts=["动火设备内部构件清理干净，蒸汽吹扫或水洗、置换合格，达到用火条件","动火点周围及附近的孔洞、窖井、地沟、水封设施、地下井等已清除易燃物，并已采取覆盖、铺沙等手段进行隔离","高处作业已采取方火花飞溅措施，作业人员佩戴必要的个人防护装备","在有可燃物构件和使用可燃物做防腐内衬的设备内部动火作业，已采取防火隔离措施","动火点30m内垂直空间未排放可燃气体；15m内垂直空间未排放可燃液体；10m范围内及动火点下方未同时进行可燃溶剂清洗或喷漆等作业，10m范围内未见有可燃性粉尘清扫作业","电焊机所处位置已考虑防火防爆要求，且已可靠接地","乙炔瓶（直立放置）已采取防倾倒措施并安装防回火装置，与氧气瓶间距大于5米，两瓶与火源的间距大于10米","其他相关特殊作业已办理相应安全作业票，作业现场四周已设立警戒区","现场配备，灭火器（  2）台，铁锹（  2 ）把","动火点周围规定距离内没有易燃易爆化学品的装卸、排放、喷漆等可能引起火灾爆炸的危险作业","其他安全措施：有就按实写，没有就写无"]
    for i in range(11):
        txt=texts[i] if i<len(texts) else ""
        inv=""; 
        if i < len(measures):
            v=measures[i].get('involved')
            if v==1: inv="√"
            elif v==0: inv="×"
            elif v=="": inv="√或×"
            else: inv=str(v) if v is not None else "√或×"
        else: inv="√或×" if i<10 else ""
        confirmer=t.get('applicant','') if i==0 else ""
        # 第11行其他措施输入
        if i==10:
            extra=t.get('other_measures','') or ''
            if extra: txt+=f"  {extra}"
        add_row([(1,str(i+1),9,False,None,"center"),(10,txt,7,False,None,"left"),(2,inv,9,False,None,"center"),(1,confirmer,8,False,None,"center")])

    # R26 交底人
    add_row([(2,"安全交底人",9,True,LB,"center"),(2,t.get('discloser','') or '',9,False,None,"center"),(2,"接受交底人",9,True,LB,"center"),(8,t.get('discloser_to','') or '',9,False,None,"center")])

    # R27-30 审批意见（整行合并 A:N）
    def _op(remark, rejected):
        remark=(remark or '').strip()
        if rejected: return ("驳回：%s"%remark) if remark else "驳回"
        return remark or "同意"
    safety_at=t.get('safety_at') or ''
    final_at=t.get('final_at') or ''
    safety_rejected=t.get('status')=='rejected' and not final_at
    final_rejected=t.get('status')=='rejected' and bool(final_at)
    ops=[
        ("申请科室意见：","同意",f"签字：{t.get('applicant','') or ''}",_fmt(t.get('created_at',''))),
        ("安全部意见：",_op(t.get('safety_remark'),safety_rejected) if safety_at else "",f"签字：{t.get('safety_by','') or ''}",_fmt(safety_at)),
        ("审批部门意见：",_op(t.get('final_remark'),final_rejected) if final_at else "",f"签字：{t.get('final_by','') or ''}",_fmt(final_at)),
        ("完工验收：","同意" if t.get('completed_at') else "",f"签字：{t.get('applicant','') or ''}" if t.get('completed_at') else "签字：",_fmt(t.get('completed_at',''))),
    ]
    for lab, agr, sg, tm2 in ops:
        row=add_row([(14,f"{lab}          {agr}          {sg}          {tm2}",9,False,None,"left")])

    # 行高
    for i, h in enumerate([1.0,0.74,0.40,0.40,0.40,0.40,0.40,0.40,0.40,0.40,0.40,0.65,0.40,0.40]+[0.40]*11+[0.40]+[0.40]*4):
        if i < len(tbl.rows):
            tbl.rows[i].height=Cm(h); tbl.rows[i].height_rule=None

    # 文字说明页
    d.add_page_break()
    paras=[
        "一、\u3000作业分级。固定动火区外的动火作业分为一级动火、二级动火和三级动火。",
        "（1）一级动火作业：在运行状态下的火灾爆炸危险场所生产装置设备、管道、储罐、容器等部位上进行的动火作业（包括带压不置换动火作业）；运行中的重大危险源罐区防火堤内动火作业。",
        "（2）二级动火作业：在易燃易爆场所进行的除特级动火作业以外的动火作业；管廊上的动火作业按一级动火作业管理；存在交叉作业时的动火作业。",
        "（3）三级动火作业：除特级动火作业和一级动火作业以外的禁火区的动火作业。",
        "生产装置或系统全部停车，装置经清洗、置换、分析合格并采取安全隔离措施后，根据其火灾、爆炸危险性大小，经单位安全管理负责人批准，动火作业可按二级动火作业管理。",
        "动火作业过程中，如果作业条件发生异常变化，必须立即停止作业，动火安全作业票同时废止。符合作业条件恢复动火时，必须重新办理动火安全作业票。",
        "二、\u3000作业票审批",
        "1）一级动火作业的审批",
        "一级动火作业由施工管理人员填写《动火安全作业票》，由科室负责人审核、安全部同意，公司分管负责人、安全总监和单位主要负责人批准。",
        "2）二级动火作业的审批",
        "二级动火作业由施工管理人员填写《动火安全作业票》，由科室负责人审核、安全部同意，公司分管负责人和安全总监批准。",
        "3）三级动火作业的审批",
        "三级动火作业由施工管理人员填写《动火安全作业票》，由科室安全员（或班长）审核、安全部同意，科室负责人批准。",
        "劳务单位（管道工程）动火作业审批流程同上，《动火安全作业票》申请人由项目施工管理人员担任。",
        "三、\u3000作业票有效期限",
        "一级、二级动火安全作业票有效期不超过8h，三级动火作业安全作业票有效期不超过72h。",
    ]
    for ptxt in paras:
        p=d.add_paragraph()
        p.paragraph_format.first_line_indent=Cm(0.74)
        p.paragraph_format.line_spacing=1.5
        p.alignment=WD_ALIGN_PARAGRAPH.JUSTIFY
        rr=p.add_run(ptxt)
        from docx.shared import Pt as _Pt
        _font(rr,11, ptxt.startswith(("一、","二、","三、")), "仿宋_GB2312" if not ptxt.startswith(("一、","二、","三、")) else "宋体")
    d.save(out); return out
