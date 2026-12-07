"""Office and Draw.io interchange without an online conversion service."""
from collections import defaultdict
from io import BytesIO
from pathlib import Path, PurePosixPath
import re
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED, BadZipFile
from xml.etree import ElementTree as ET

from flow_model import TEMPLATE_VERSION, field, full_titles, layout, routes, uid

SS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
OFF = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"


def xml(root):
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def child(root, tag, **attrs):
    return ET.SubElement(root, tag, {k:str(v) for k,v in attrs.items()})


def archive(members):
    stream = BytesIO()
    with ZipFile(stream,"w",ZIP_DEFLATED) as z:
        for name, data in members:
            info = ZipInfo(name,(2020,1,1,0,0,0))
            z.writestr(info,data,compress_type=ZIP_DEFLATED)
    return stream.getvalue()


def column(number):
    name=""
    while number:
        number,remainder=divmod(number-1,26)
        name=chr(65+remainder)+name
    return name


def book(sheets):
    content=ET.Element("Types",xmlns=CT)
    child(content,"Default",Extension="rels",ContentType="application/vnd.openxmlformats-package.relationships+xml")
    child(content,"Default",Extension="xml",ContentType="application/xml")
    mime="application/vnd.openxmlformats-officedocument.spreadsheetml."
    child(content,"Override",PartName="/xl/workbook.xml",ContentType=mime+"sheet.main+xml")
    child(content,"Override",PartName="/xl/styles.xml",ContentType=mime+"styles+xml")
    rootrels=ET.Element("Relationships",xmlns=REL)
    child(rootrels,"Relationship",Id="rId1",Type=OFF+"officeDocument",Target="xl/workbook.xml")
    wb=ET.Element("workbook",{"xmlns":SS,"xmlns:r":OFF[:-1]})
    names=child(wb,"sheets")
    rels=ET.Element("Relationships",xmlns=REL)
    child(rels,"Relationship",Id="rId0",Type=OFF+"styles",Target="styles.xml")
    members=[]
    for index,(name, widths, rows) in enumerate(sheets,1):
        file=f"worksheets/sheet{index}.xml"
        child(content,"Override",PartName="/xl/"+file,ContentType=mime+"worksheet+xml")
        ET.SubElement(names,"sheet",{"name":name,"sheetId":str(index),"r:id":f"rId{index}"})
        child(rels,"Relationship",Id=f"rId{index}",Type=OFF+"worksheet",Target=file)
        ws=ET.Element("worksheet",xmlns=SS)
        view=child(child(ws,"sheetViews"),"sheetView",workbookViewId=0,showGridLines=0)
        child(view,"pane",ySplit=1,topLeftCell="A2",activePane="bottomLeft",state="frozen")
        cols=child(ws,"cols")
        for c,w in enumerate(widths,1):
            child(cols,"col",min=c,max=c,width=w,customWidth=1)
        data=child(ws,"sheetData")
        for n,values in enumerate(rows,1):
            row=child(data,"row",r=n)
            for c,value in enumerate(values):
                cell=child(row,"c",r=f"{column(c+1)}{n}",t="inlineStr",s=1 if n==1 else 0)
                label=child(child(cell,"is"),"t")
                label.text=str(value or "")
        if rows:
            child(ws,"autoFilter",ref=f"A1:{column(len(widths))}{len(rows)}")
        members.append(("xl/"+file,xml(ws)))
    styles = f'''<styleSheet xmlns="{SS}"><fonts count="2"><font><sz val="11"/><name val="Microsoft YaHei"/></font><font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Microsoft YaHei"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF173C65"/><bgColor indexed="64"/></patternFill></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFill="1" applyFont="1"/></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'''
    return archive(members+[("[Content_Types].xml",xml(content)),("_rels/.rels",xml(rootrels)),
                   ("xl/workbook.xml",xml(wb)),("xl/_rels/workbook.xml.rels",xml(rels)),("xl/styles.xml",styles)])


SCOPE_HEADER=["L1编号","L1名称","L2编号","L2名称","覆盖方式"]

def scope_template():
    return (Path(__file__).resolve().parent/"static"/"business-catalog.xlsx").read_bytes()


def keyboard(model):
    rows=[SCOPE_HEADER+["L3编号","L3名称","所属阶段"]]
    landscape={}
    for g in model["groups"]:
        prefix=[g[k] for k in ("l1code","l1","code","name","coverage")]
        matched=[f for f in model["flows"] if f["group"]==g["id"]]
        rows.extend([prefix+[f["code"],f["name"],g.get("phase","")] for f in matched] or [prefix+["","",g.get("phase","")]])
        cell=landscape.setdefault((g["l1code"]+" "+g["l1"]).strip() or "未命名 L1",[])
        if cell:
            cell.append("")
        cell.append(f"{g['code']} {g['name']}（全{g['coverage']}）")
        cell.extend(f"{f['code']} {f['name']}" for f in matched)
    matrix=[list(landscape) or ["业务目录"]]
    for n in range(max(map(len,landscape.values()),default=0)):
        matrix.append([stripe[n] if n<len(stripe) else "" for stripe in landscape.values()])
    if model["groups"] and any(g.get("phase") for g in model["groups"]):
        groups=model["groups"]
        columns=[[g["phase"],g["code"]+" "+g["name"],*
                  [f["code"]+" "+f["name"] for f in model["flows"] if f["group"]==g["id"]]] for g in groups]
        matrix=[["L1 ｜ "+groups[0]["l1"]]]
        matrix.extend([col[n] if n<len(col) else "" for col in columns] for n in range(max(map(len,columns))))
    return book([("键盘图",[36]*max(map(len,matrix)),matrix),("目录明细",[14,24,14,24,14,18,37,25],rows)])


def checklist(model):
    flow_rows=[["L2","L3编号","L3名称","触发条件","结束结果","制图方式","依据"]]
    action_rows=[["L3编号","步骤","业务动作","主体","角色","类型","产出","所处图编号","去向","依据"]]
    transfer_rows=[["L3编号","来源图","来源动作","目标图","目标动作","条件","移交产出"]]
    groups={g["id"]:g["name"] for g in model["groups"]}
    for f in model["flows"]:
        flow_rows.append([groups.get(f["group"],""),f["code"],f["name"],f["trigger"],f["result"],
                          f"{len(f['parts'])} 张 L4" if f["parts"] else "一张 L3",f["source"]])
        pagecodes={p:c for p,c,_ in full_titles(f)}
        dest={s["id"]:s for s in f["steps"]}
        follows=defaultdict(list)
        for a,b,branch in routes(f):
            if b=="@end":
                next_name=f["result"] or "结束"
            else:
                next_name=dest.get(b,{}).get("name","去向待补")
                if b in dest and f["parts"] and dest[a]["part"]!=dest[b]["part"]:
                    transfer_rows.append([f["code"],pagecodes.get(dest[a]["part"],""),dest[a]["name"],
                                          pagecodes.get(dest[b]["part"],""),dest[b]["name"],branch,dest[a]["output"]])
            follows[a].append((branch+" → " if branch else "")+next_name)
        for i,s in enumerate(f["steps"],1):
            action_rows.append([f["code"],i,s["name"],s["subject"],s["role"],
                                {"activity":"动作","decision":"判断","approval":"审批"}[s["kind"]],
                                s["output"],pagecodes.get(s["part"] or None,f["code"]),
                                " / ".join(follows[s["id"]]),s["reference"]])
    return book([("流程清单",[25,15,32,32,32,16,40],flow_rows),
                 ("动作明细",[16,8,30,20,20,14,26,16,42,28],action_rows),
                 ("跨图衔接",[16,17,28,17,28,12,38],transfer_rows)])


def geometry(node,x=None,y=None,w=None,h=None,relative=None):
    attrs={"as":"geometry"}
    for a,v in (("x",x),("y",y),("width",w),("height",h),("relative",relative)):
        if v is not None:
            attrs[a]=str(v)
    return ET.SubElement(node,"mxGeometry",attrs)


def drawfile(chart_pages,revision,day,draft):
    mf=ET.Element("mxfile",host="app.diagrams.net",type="device",compressed="false")
    for pageid,graph in chart_pages:
        width,height=graph["width"],graph["height"]
        hand=graph.get("handoffs",[])
        d=child(mf,"diagram",id=pageid,name=graph["title"])
        content=child(d,"mxGraphModel",page=1,pageScale=1,pageWidth=width,pageHeight=height+30+len(hand)*40,
                      arrows=1,connect=1,grid=1,gridSize=10)
        root=child(content,"root")
        child(root,"mxCell",id=0)
        child(root,"mxCell",id=1,parent=0)
        def vertex(id,value,style,x,y,w,h):
            n=child(root,"mxCell",id=id,value=value,style=style,vertex=1,parent=1)
            geometry(n,x,y,w,h)
        header="text;html=0;align=center;verticalAlign=middle;whiteSpace=wrap;fontFamily=宋体;"
        vertex("@title",graph["title"],header+"fontSize=16;fontStyle=1;",20,4,width-40,36)
        status="评审稿" if draft else f"V{revision}.0"
        vertex("@meta",f"{status}  {day}  模板 {TEMPLATE_VERSION}",header+"align=right;fontSize=11;",20,38,width-40,20)
        for lane in graph["lanes"]:
            k=lane["key"]
            vertex(f"@lane{k}","", "shape=rectangle;strokeColor=#9DAFC3;fillColor=#FFFFFF;",
                   lane["x"],lane["y"],lane["w"],lane["h"])
            vertex(f"@head{k}",lane["subject"]+"\n"+lane["role"],
                   header+"fillColor=#EDF3FA;fontStyle=1;strokeColor=#9DAFC3;",
                   lane["x"],lane["y"],lane["w"],48)
        byid={n["id"]:n for n in graph["nodes"]}
        for n in graph["nodes"]:
            k=n["kind"]
            style={"decision":"rhombus;fillColor=#FFF6E6;","approval":"shape=process;fillColor=#F0F5FF;",
                   "terminal":"rounded=1;arcSize=60;fillColor=#F2F5FA;",
                   "port":"rounded=1;fillColor=#EDF5FF;fontColor=#17599E;",
                   "activity":"rounded=0;fillColor=#FFFFFF;"}[k]
            value=(f"{n['step']:02d}  " if "step" in n else "")+n["label"]+("\n产出｜"+n["detail"] if n["detail"] else "")
            vertex(n["id"],value,header+style+"strokeColor=#48627B;fontSize=12;",n["x"],n["y"],n["w"],n["h"])
        for i,edge in enumerate(graph["edges"]):
            points=edge["points"]; a,b=byid[edge["source"]],byid[edge["target"]]
            x1,y1=points[0]; x2,y2=points[-1]
            style=("edgeStyle=none;endArrow=block;endFill=1;strokeColor=#436581;html=0;"
                   f"exitX={(x1-a['x'])/a['w']:.5f};exitY={(y1-a['y'])/a['h']:.5f};exitPerimeter=0;"
                   f"entryX={(x2-b['x'])/b['w']:.5f};entryY={(y2-b['y'])/b['h']:.5f};entryPerimeter=0;")
            n=child(root,"mxCell",id=f"@edge{i}",value=edge["label"],style=style,edge=1,parent=1,
                    source=edge["source"],target=edge["target"])
            geo=geometry(n,relative=1)
            if len(points)>2:
                arr=ET.SubElement(geo,"Array",{"as":"points"})
                for x,y in points[1:-1]:
                    child(arr,"mxPoint",x=x,y=y)
        for i,h in enumerate(hand):
            value=f"{h['mark']}  {h['from']}「{h['source']}」 → {h['to']}「{h['target']}」  {h['condition']}  {h['data']}"
            vertex(f"@handoff{i}",value,header+"align=left;fontSize=12;fontColor=#17599E;",20,height+i*40,width-40,35)
    return xml(mf)


def chartpages(model):
    for f in model["flows"]:
        for part,_,_ in full_titles(f):
            yield f,part,layout(f,part)


def name_safe(value):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]'," ",value).strip(" .")[:115] or "流程图"


def exports(model,revision,day,draft,kind):
    prefix="评审稿 " if draft else ""
    if kind=="keyboard":
        return prefix+"键盘图.xlsx",keyboard(model)
    if kind=="checklist":
        return prefix+"流程图清单.xlsx",checklist(model)
    pages=list(chartpages(model))
    if not pages:
        raise ValueError("请至少添加一条 L3 才能导出流程图。")
    if kind=="drawio":
        return prefix+"业务流程图.drawio",drawfile([(f["id"]+(p or ""),g) for f,p,g in pages],revision,day,draft)
    if kind!="all":
        raise ValueError("不支持此导出类型。")
    folders={g["id"]:name_safe(g["l1code"]+" "+g["l1"])+"/"+name_safe(g["code"]+" "+g["name"]) for g in model["groups"]}
    per_page=[]
    for i,(f,p,g) in enumerate(pages,1):
        base=name_safe(g["title"])
        members=(f["id"]+(p or ""),g)
        folder=f"流程图/{folders.get(f['group'],'未分类')}"
        path=f"{folder}/{base}.drawio"
        if draft and any(existing.casefold()==path.casefold() for existing,_ in per_page):
            path=f"{folder}/{i:03d} {base}.drawio"
        per_page.append((path,drawfile([members],revision,day,draft)))
    if len({name.casefold() for name,_ in per_page})!=len(per_page):
        raise ValueError("有流程图文件名重复，请修正编号后再导出整套成果。")
    return prefix+"流程成果.zip",archive([("键盘图.xlsx",keyboard(model)),("流程图清单.xlsx",checklist(model)),*per_page])


def unzip(data):
    try:
        z=ZipFile(BytesIO(data))
        if len(z.infolist())>2000 or sum(i.file_size for i in z.infolist())>32_000_000:
            z.close()
            raise ValueError("文件内容较大，请拆为较小的文档后导入。")
        return z
    except BadZipFile as e:
        raise ValueError("文件不是可读取的 Office 文档。") from e


def excel_rows(data):
    with unzip(data) as z:
        ns={"s":SS}
        shared=[]
        if "xl/sharedStrings.xml" in z.namelist():
            root=ET.fromstring(z.read("xl/sharedStrings.xml"))
            shared=["".join(t.text or "" for t in si.findall(".//s:t",ns)) for si in root]
        refs=ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        targets={r.get("Id"):r.get("Target") for r in refs if r.get("Type")==OFF+"worksheet"}
        wb=ET.fromstring(z.read("xl/workbook.xml"))
        for sheet in wb.findall(".//s:sheet",ns):
            target=targets[sheet.get(f"{{{OFF[:-1]}}}id")]
            path=target.lstrip("/") if target.startswith("/") else "xl/"+target
            root=ET.fromstring(z.read(path))
            rows=[]
            for r in root.findall(".//s:row",ns)[:600]:
                cells={}
                for c in r.findall("s:c",ns):
                    ref=re.match("[A-Z]+",c.get("r","A")).group()
                    v=c.findtext("s:v","",ns)
                    if c.get("t")=="s" and v.isdigit():
                        v=shared[int(v)]
                    elif c.get("t")=="inlineStr":
                        v="".join(t.text or "" for t in c.findall(".//s:t",ns))
                    cells[ref]=v
                if any(cells.values()):
                    rows.append(cells)
            yield sheet.get("name"),rows


GROUP_LABEL=re.compile(r"^\s*[·•]?\s*([A-Za-z]{1,6}(?:-?\d{1,3}))[\s、.．:：\-]*(.+)$",re.S)
POS_LABEL=re.compile(r"\s*[〔【\[]([^〔【\[\]】〕]+)[〕】\]]\s*$")
STAGE_LABEL=re.compile(r"(?:\s+(?:Development|Plan|Pre[- ]opening|Operation|Support))\s*$",re.I)


def label_key(value):
    return re.sub(r"\s+","",value).upper()


def stage_name(value):
    value=re.sub(r"^[A-Z][\s.．、:：-]+","",field(value))
    return STAGE_LABEL.sub("",value).strip()


def group_name(value):
    value=field(value)
    pos=POS_LABEL.search(value)
    text=value[:pos.start()].strip() if pos else value
    match=GROUP_LABEL.fullmatch(text)
    if match:
        return match[1].upper(),field(match[2]),pos[1] if pos else ""
    return "",text,pos[1] if pos else ""


def business_name(value):
    return re.sub(r"^(?:L1\s*(?:流程类)?\s*[｜|:：]\s*)|(?:\s*L1[–\-—]L6\s*流程框架键盘图|\s*流程键盘图|\s*流程清单)$",
                  "",field(value)).strip()


def fill_codes(groups):
    codes=set()
    staged={}
    for row in groups:
        key=(row["l1"],row["phase"],row["name"])
        if key in staged:
            if row["code"] and row["code"]!=staged[key]["code"]:
                raise ValueError("同一个工作模块对应多个编号，请核对原表。")
            continue
        if row["code"] and row["code"].casefold() in codes:
            raise ValueError(f"原编号 {row['code']} 对应多个工作模块。")
        if row["code"]:
            codes.add(row["code"].casefold())
        staged[key]=row
    if len(staged)>200:
        raise ValueError("一份业务目录最多支持 200 个工作模块。")
    number=1
    for row in staged.values():
        if not row["code"]:
            while f"g{number:02d}" in codes:
                number+=1
            row["code"]=f"G{number:02d}"
            row["code_auto"]=True
            number+=1
    return list(staged.values())


def catalog_group(business,stage,name,code="",coverage="",l1code="L1"):
    return {"id":uid(),"l1code":l1code,"l1":business,"phase":stage,"name":name,"code":code,
            "coverage":"要素" if "要素" in coverage else "过程","code_auto":False}


def keyboard_catalog(sheet,rows):
    for i,header in enumerate(rows[1:10],1):
        headings=[(column_id,*group_name(v)) for column_id,v in header.items() if field(v)]
        if len(headings)<2 or not all((code or pos) and name for _,code,name,pos in headings):
            continue
        preceding=rows[:i]
        title=next((business_name(v) for row in preceding for v in row.values()
                    if re.match(r"^L1\s*(?:流程类)?\s*[｜|:：]",v.strip())),business_name(next(iter(rows[0].values()))))
        bands=preceding[-1]
        labels=[v for v in bands.values() if field(v)]
        has_bands=bool(labels) and all("键盘图" not in v and not v.strip().startswith("L1") for v in labels)
        stage=""
        groups=[]
        for column_id,code,name,pos in headings:
            if has_bands and field(bands.get(column_id)):
                stage=stage_name(bands[column_id])
            groups.append(catalog_group(title or sheet,stage or pos,name,code))
        return fill_codes(groups)
    return []


def table_catalog(sheet,rows):
    for i,head in enumerate(rows[:15]):
        columns={label_key(v):k for k,v in head.items()}
        if all(key in columns for key in SCOPE_HEADER[:4]):
            groups=[]
            for row in rows[i+1:]:
                level,business,code,name=[field(row.get(columns[h])) for h in SCOPE_HEADER[:4]]
                if not any((level,business,code,name)):
                    continue
                if not all((level,business,code,name)):
                    raise ValueError("旧版业务目录中的编号和名称须成对填写。")
                groups.append(catalog_group(business,field(row.get(columns.get("所属阶段"))),name,code,
                                            field(row.get(columns.get("覆盖方式"))),level))
            return fill_codes(groups)
        block=next((c for k,c in columns.items() if k=="工作模块" or k=="L2流程组"),None)
        if not block:
            continue
        stage_col=next((c for k,c in columns.items() if k=="所属阶段" or k.startswith("L2类别") or
                        k in ("L2流程类别","类别")),None)
        business_col=columns.get("L1流程类") or columns.get("业务名称")
        code_col=columns.get("原编号")
        source_col=columns.get("覆盖方式")
        name_row=next((row for row in rows[:i] if row.get("A")=="业务名称"),None)
        business=field(name_row.get("B")) if name_row is not None else (business_name(next(iter(rows[0].values()))) if i else "")
        if not business and block==columns.get("工作模块") and not business_col:
            raise ValueError("请在表格顶部填写业务名称。")
        groups=[]
        stage=""
        for row in rows[i+1:]:
            if field(row.get(business_col)):
                business="".join(row[business_col].splitlines()).strip()
            if field(row.get(stage_col)):
                stage=stage_name(row[stage_col])
            raw=field(row.get(block))
            if not raw or raw in {"-","—"}:
                continue
            code,name,pos=group_name(raw)
            groups.append(catalog_group(business or sheet,stage or pos,name,field(row.get(code_col)) or code,
                                        field(row.get(source_col))))
        return fill_codes(groups)
    return []


def scope_options(data):
    sheets=list(excel_rows(data))
    def choices(reader, candidates):
        result=[]
        for sheet,rows in candidates:
            groups=reader(sheet,rows)
            if groups:
                result.append({"sheet":sheet,"name":groups[0]["l1"],"groups":groups})
        return result
    detail=choices(table_catalog,[(s,r) for s,r in sheets if s=="目录明细" and r])
    if detail:
        return detail
    keyboard=choices(keyboard_catalog,[(s,r) for s,r in sheets if "键盘图" in s and r])
    return keyboard or choices(table_catalog,[(s,r) for s,r in sheets if r])


def import_scope(data):
    options=scope_options(data)
    if not options:
        raise ValueError("没有找到业务目录。可直接选用已有目录，或上传键盘图、流程清单或业务目录 Excel。")
    return options[0]["groups"]


def material_text(name,data):
    ext=PurePosixPath(name).suffix.lower()
    clipped=False
    if ext in {".txt",".md",".csv",".tsv"}:
        try:
            text=data.decode("utf-8-sig")
        except UnicodeError:
            text=data.decode("gb18030",errors="replace")
    elif ext==".xlsx":
        text="\n".join(sheet+"\n"+"\n".join(" ｜ ".join(r.values()) for r in rows) for sheet,rows in excel_rows(data))
    elif ext==".docx":
        with unzip(data) as z:
            root=ET.fromstring(z.read("word/document.xml"))
            ns={"w":"http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
            text="\n".join("".join(t.text or "" for t in p.findall(".//w:t",ns)) for p in root.findall(".//w:p",ns))
    elif ext==".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as e:
            raise ValueError("PDF 提取需要安装 pypdf，也可以粘贴需要引用的内容。") from e
        doc=PdfReader(BytesIO(data))
        clipped=len(doc.pages)>120
        text="\n".join(page.extract_text() or "" for page in doc.pages[:120])
    else:
        raise ValueError("支持 PDF、Word、Excel 或文本文件。")
    clipped=clipped or len(text)>60_000
    text=field(text,60_000)
    if not text:
        raise ValueError("未提取到可读文字。扫描件可先转成文字，再粘贴相关条款。")
    return text+("\n\n〔仅提取了文件的前部文字，请以原件核对遗漏内容。〕" if clipped else "")
