"""Shared validation and diagram layout for the workbench."""
from collections import defaultdict, deque
from copy import deepcopy
import re
import uuid

TEMPLATE_VERSION = "1.0"
SUBJECTS = ("外部", "项目管理机构", "事业部（群）", "地区分公司", "公司", "其他")
KINDS = ("activity", "decision", "approval")
TERMINAL = "@end"
CODES = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")
IDENT = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def uid():
    return uuid.uuid4().hex[:12]


def field(value, limit=240):
    return re.sub(r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "", str(value or "")).strip()[:limit]


def require_list(value, maximum):
    if not isinstance(value, list) or len(value) > maximum or not all(isinstance(x, dict) for x in value):
        raise ValueError("输入格式有误，或条目超出当前版本支持的数量。")
    return value


def record_id(raw, seen):
    candidate = field(raw)
    if not IDENT.fullmatch(candidate) or candidate in seen:
        raise ValueError("有条目编号无效或重复，请重新载入当前修订稿。")
    seen.add(candidate)
    return candidate


def clean_model(raw):
    if not isinstance(raw, dict):
        raise ValueError("无法识别业务记录。")
    groups, flows = [], []
    seen = set()
    for source in require_list(raw.get("groups"), 200):
        groups.append({
            "id": record_id(source.get("id"), seen),
            "l1code": field(source.get("l1code"), 32),
            "l1": field(source.get("l1")),
            "code": field(source.get("code"), 32),
            "name": field(source.get("name")),
            "phase": field(source.get("phase"),100),
            "code_auto": source.get("code_auto") is True,
            "coverage": "要素" if source.get("coverage") == "要素" else "过程",
        })
    for source in require_list(raw.get("flows"), 600):
        flow = {
            "id": record_id(source.get("id"), seen),
            "group": field(source.get("group"), 64),
            "code": field(source.get("code"), 32),
            "name": field(source.get("name")),
            "trigger": field(source.get("trigger"), 400),
            "result": field(source.get("result"), 400),
            "source": field(source.get("source"), 1000),
            "parts": [], "steps": [],
        }
        for part in require_list(source.get("parts"), 36):
            flow["parts"].append({
                "id": record_id(part.get("id"), seen),
                "name": field(part.get("name")),
            })
        for step in require_list(source.get("steps"), 180):
            kind = step.get("kind")
            subject = step.get("subject")
            flow["steps"].append({
                "id": record_id(step.get("id"), seen),
                "name": field(step.get("name")),
                "role": field(step.get("role"), 100),
                "subject": subject if subject in SUBJECTS else "",
                "kind": kind if kind in KINDS else "activity",
                "output": field(step.get("output"), 240),
                "reference": field(step.get("reference"), 240),
                "part": field(step.get("part"), 64),
                "next": field(step.get("next"), 64),
                "no": field(step.get("no"), 64),
            })
        flows.append(flow)
    raw_questions=raw.get("questions",[])
    questions=[field(q,300) for q in raw_questions if isinstance(q,str) and q.strip()][:20] if isinstance(raw_questions,list) else []
    return {"groups": groups, "flows": flows, "questions": questions, "notes": field(raw.get("notes"), 16000)}


def demo_model():
    groups = [
        {"id": "scope1", "l1code": "A", "l1": "业务执行", "code": "A1", "name": "事项处理", "coverage": "过程"},
        {"id": "scope2", "l1code": "B", "l1": "管理支撑", "code": "B1", "name": "信息归档", "coverage": "要素"},
    ]
    flows = [
        {
            "id": "flow1", "group": "scope1", "code": "A1-01", "name": "事项接收与办理",
            "trigger": "收到待办理任务", "result": "办理结果已反馈", "source": "通用示例 · 示例工作记录",
            "parts": [{"id":"p1","name":"准备资料"},{"id":"p2","name":"办理并反馈"}],
            "steps": [
                {"id":"n1","name":"接收任务","role":"经办人员","subject":"项目管理机构","part":"p1"},
                {"id":"n2","name":"核对并整理资料","role":"经办人员","subject":"项目管理机构","part":"p1","output":"核对后的资料"},
                {"id":"n3","name":"办理事项","role":"办理人员","subject":"事业部（群）","part":"p2","output":"处理结果"},
                {"id":"n4","name":"反馈结果","role":"办理人员","subject":"事业部（群）","part":"p2","output":"结果通知"},
            ],
        },
        {
            "id":"flow2","group":"scope2","code":"B1-01","name":"办理资料归档",
            "trigger":"收到结果通知","result":"资料归档完成","source":"通用示例 · 示例工作记录","parts":[],
            "steps":[
                {"id":"n5","name":"归集办理资料","role":"经办人员","subject":"项目管理机构","output":"资料清单"},
                {"id":"n6","name":"登记并归档","role":"资料管理人员","subject":"事业部（群）","output":"归档台账"},
            ],
        },
    ]
    return clean_model({"groups": groups, "flows": flows})


def routes(flow):
    steps = flow["steps"]
    for index, step in enumerate(steps):
        next_id = steps[index+1]["id"] if index+1 < len(steps) else TERMINAL
        decision = step["kind"] == "decision"
        yield (step["id"], step["next"] or next_id, "是" if decision else "")
        if decision and step["no"]:
            yield (step["id"], step["no"], "否")


def validate(model):
    issues = []

    def add(target, message):
        issues.append({"flow":target, "message":message})

    counts = defaultdict(int)
    scope = {g["id"]:g for g in model["groups"]}
    l1_names, l2_codes, l2_names, flow_codes, flow_names = {}, set(), set(), set(), set()
    if not scope:
        add("", "请先录入线下确认的 L1/L2 目录。")
    for g in model["groups"]:
        tag = g["name"] or "一个 L2 目录"
        if not (g["l1"] and g["name"] and CODES.fullmatch(g["l1code"]) and CODES.fullmatch(g["code"])):
            add("", f"补齐「{tag}」的 L1/L2 名称和编号。编号使用英文字母、数字、点、下划线或横线。")
        prior = l1_names.setdefault(g["l1code"].casefold(), g["l1"])
        if prior != g["l1"]:
            add("", f"L1 编号 {g['l1code']} 对应多个名称。")
        code = g["code"].casefold()
        sibling = (g["l1code"].casefold(), g.get("phase",""), g["name"])
        if code in l2_codes or sibling in l2_names:
            add("", f"L2「{tag}」的编号或名称重复。")
        l2_codes.add(code)
        l2_names.add(sibling)
    for flow in model["flows"]:
        id = flow["id"]
        name = flow["name"] or "未命名流程"
        count = len(flow["steps"])
        stepmap = {s["id"]:s for s in flow["steps"]}
        parts = {p["id"]:p for p in flow["parts"]}
        counts[flow["group"]] += 1
        parent = scope.get(flow["group"])
        if not parent:
            add(id, f"为「{name}」选择所属 L2。")
        if not flow["name"] or not CODES.fullmatch(flow["code"]):
            add(id, "填写 L3 名称和编号。")
        elif parent and parent["code"] and not flow["code"].casefold().startswith(parent["code"].casefold()+"-"):
            add(id, f"L3 编号请以 {parent['code']}- 开头。")
        sibling = (flow["group"], flow["name"])
        if flow["code"].casefold() in flow_codes or sibling in flow_names:
            add(id, f"「{name}」的流程编号或名称重复。")
        flow_codes.add(flow["code"].casefold())
        flow_names.add(sibling)
        if not flow["trigger"] or not flow["result"]:
            add(id, f"补齐「{name}」何时开始、以什么结果结束。")
        if count == 0:
            add(id, f"为「{name}」添加至少一个业务动作。")
        if parts and (len(parts)<2 or any(not p["name"] for p in parts.values()) or len({p["name"] for p in parts.values()})!=len(parts)):
            add(id, "拆图需要至少两个有名称且名称不同的 L4。")
        for part in parts.values():
            if not any(s["part"]==part["id"] for s in stepmap.values()):
                add(id, f"L4「{part['name'] or '未命名'}」还没有业务动作。")
        for n, step in enumerate(flow["steps"],1):
            if not step["name"] or not (step["role"] and step["subject"]):
                add(id, f"第 {n} 步补齐「做什么、谁负责」，并选择角色所属主体。")
            if parts and step["part"] not in parts:
                add(id, f"为第 {n} 步选择所属 L4。")
            if step["kind"]=="decision" and not step["no"]:
                add(id, f"第 {n} 步判断还缺「否」分支的去向。")
            if step["kind"]=="approval" and not step["output"]:
                add(id, f"第 {n} 步审批还缺审批结果或交付物。")
        outgoing = defaultdict(list)
        incoming = defaultdict(list)
        transfer = set()
        for a,b,branch in routes(flow):
            if (b != TERMINAL and b not in stepmap) or b==a:
                add(id, f"「{stepmap[a]['name'] or '未命名动作'}」的后续去向无效。")
                continue
            outgoing[a].append(b)
            incoming[b].append(a)
            if parts and b!=TERMINAL and stepmap[a]["part"]!=stepmap[b]["part"]:
                if not stepmap[a]["output"]:
                    add(id, f"跨 L4 交接的「{stepmap[a]['name']}」还缺要交给下一段的产出。")
                transfer.add((stepmap[a]["part"],stepmap[b]["part"]))
        if count:
            first=flow["steps"][0]["id"]
            reachable=walk(first,outgoing)
            can_finish=walk(TERMINAL,incoming)
            for step in flow["steps"]:
                if step["id"] not in reachable:
                    add(id, f"「{step['name'] or '未命名动作'}」没有从流程起点接入。")
                elif step["id"] not in can_finish:
                    add(id, f"「{step['name'] or '未命名动作'}」缺少可到达结束的路径。")
            if not any(s["output"] for s in stepmap.values()):
                add(id, "注明至少一项实际业务产出，例如结果通知、记录或台账。")
            if parts and any(not any(part in pair for pair in transfer) for part in parts):
                add(id, "为拆出的每张 L4 图补齐与其他 L4 的交接。")
    for g in model["groups"]:
        if not counts[g["id"]]:
            add("", f"L2「{g['name'] or '未命名'}」还没有 L3 流程。")
    return issues


def walk(start, edges):
    visited = {start}
    queue = deque([start])
    while queue:
        for child in edges[queue.popleft()]:
            if child not in visited:
                visited.add(child)
                queue.append(child)
    return visited


def full_titles(flow):
    if not flow["parts"]:
        return [(None, flow["code"], flow["name"])]
    return [(p["id"], f"{flow['code']}-{i:02d}", f"{flow['name']} - {p['name'] or '未命名'}")
            for i,p in enumerate(flow["parts"],1)]


def layout(flow, part=None):
    if part is not None and not any(p["id"]==part for p in flow["parts"]):
        raise ValueError("找不到这张 L4 子流程图。")
    for p, code, title in full_titles(flow):
        if part==p:
            break
    else:
        code,title=flow["code"],flow["name"]
    chosen = [s for s in flow["steps"] if part is None or s["part"]==part]
    if not chosen:
        return {"title":f"{code} {title}".strip(),"width":580,"height":220,"lanes":[],"nodes":[],"edges":[]}
    lookup={s["id"]:s for s in flow["steps"]}
    roles=sorted({(s["subject"],s["role"]) for s in chosen},
                 key=lambda x: (SUBJECTS.index(x[0]) if x[0] in SUBJECTS else len(SUBJECTS), x[1]))
    chosen_ids={s["id"] for s in chosen}
    pagecodes={p:c for p,c,_ in full_titles(flow)}
    lane_w=320
    width=max(360,40+len(roles)*lane_w)
    height=236+len(chosen)*130
    lanes=[{"key":i,"subject":sub or "主体待补","role":role or "角色待补","x":20+i*lane_w,"y":58,
            "w":lane_w,"h":height-85} for i,(sub,role) in enumerate(roles)]
    nodes={}
    edges=[]
    for i,s in enumerate(chosen):
        lane=lanes[roles.index((s["subject"],s["role"]))]
        x=lane["x"]+66; y=160+i*130
        nodes[s["id"]]={"id":s["id"],"x":x,"y":y,"w":188,"h":66,"kind":s["kind"],
                        "label":s["name"] or "动作待补","detail":s["output"],
                        "step":flow["steps"].index(s)+1}

    def edge(a,b,points,label=""):
        edges.append({"source":a,"target":b,"points":points,"label":label})

    if chosen[0]["id"]==flow["steps"][0]["id"]:
        f=nodes[chosen[0]["id"]]; x=f["x"]+f["w"]/2
        nodes["start"]={"id":"start","x":x-80,"y":115,"w":160,"h":30,"kind":"terminal",
                        "label":flow["trigger"] or "开始条件待补","detail":""}
        edge("start",f["id"],[(x,145),(x,f["y"])])
    idx={s["id"]:i for i,s in enumerate(chosen)}
    side=defaultdict(int)

    def port(node,direction,message,condition="",terminal=False):
        key=(node["id"],direction)
        n=side[key]; side[key]+=1
        pid=f"port_{node['id']}_{direction}_{n}"
        x=node["x"]-62 if direction=="in" else node["x"]+node["w"]+6
        y=node["y"]+n*23
        nodes[pid]={"id":pid,"x":x,"y":y,"w":56,"h":21,"kind":"terminal" if terminal else "port","label":message,"detail":""}
        yp=y+10.5
        slope=abs(yp-(node["y"]+node["h"]/2))*(node["w"]/node["h"]) if node["kind"]=="decision" else 0
        if direction=="out":
            edge(node["id"],pid,[(node["x"]+node["w"]-slope,yp),(x,yp)],condition)
        else:
            edge(pid,node["id"],[(x+56,yp),(node["x"]+slope,yp)])
    handoffs=[]
    for a,b,branch in routes(flow):
        if a not in chosen_ids and b not in chosen_ids:
            continue
        if b!=TERMINAL and b not in lookup:
            continue
        if a in chosen_ids and b==TERMINAL:
            src=nodes[a]; x=src["x"]+94
            if branch=="否":
                port(src,"out","结束",branch,terminal=True)
                continue
            eid=f"end_{a}_{branch or 'line'}"
            y=src["y"]+80+(22 if branch=="否" else 0)
            dx=39 if branch=="否" else 0
            nodes[eid]={"id":eid,"x":x-83+dx,"y":y,"w":166,"h":23,"kind":"terminal","label":flow["result"] or "结束","detail":""}
            edge(a,eid,[(x+dx,src["y"]+66),(x+dx,y)],branch)
            continue
        data=lookup[a]["output"]
        pa,pb=lookup[a]["part"],lookup[b]["part"]
        cross=pa!=pb and pa in pagecodes and pb in pagecodes
        key=f"{flow['steps'].index(lookup[a])+1}→{flow['steps'].index(lookup[b])+1}"
        if a in chosen_ids and b in chosen_ids and idx[b]==idx[a]+1:
            p,q=nodes[a],nodes[b]
            x1,y1=p["x"]+94,p["y"]+66
            x2,y2=q["x"]+94,q["y"]
            mid=y1+(y2-y1)*.66
            points=[(x1,y1),(x2,y2)] if x1==x2 else [(x1,y1),(x1,mid),(x2,mid),(x2,y2)]
            edge(a,b,points,branch or ("交接" if cross else ""))
            if not cross:
                continue
        else:
            if a in chosen_ids:
                port(nodes[a],"out",f"出 {key}",branch)
            if b in chosen_ids:
                port(nodes[b],"in",f"入 {key}")
        src=pagecodes.get(pa,code) if cross else code
        dst=pagecodes.get(pb,code) if cross else code
        handoffs.append({"mark":key,"from":src,"to":dst,"source":lookup[a]["name"],"target":lookup[b]["name"],
                         "condition":branch,"data":data or ("交接产出待补" if cross else "流程跳转")})
    return {"title":f"{code} {title}".strip() or "未命名流程","width":width,"height":height,
            "lanes":lanes,"nodes":list(nodes.values()),"edges":edges,"handoffs":handoffs}


def clone(value):
    return deepcopy(value)
