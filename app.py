"""Local and pilot web service. Run with Python 3.11+."""
import argparse
import base64
from datetime import date, datetime, timezone
import hashlib
import hmac
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import sqlite3
import sys
from urllib.parse import parse_qs, quote, urlsplit
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from files import exports, material_text, scope_options, scope_template
import compose
import policy
from flow_model import clean_model, demo_model, field, layout, validate, uid

ROOT=Path(__file__).resolve().parent
DATA=Path(os.getenv("WORKFLOW_DATA_DIR",ROOT/"data"))
COMPANY=DATA/"company"/"profile.json"
PASSCODE=os.getenv("WORKFLOW_PASSCODE","")
SECRET=secrets.token_bytes(32)
MAX_JSON=16_500_000

SCHEMA="""
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, name TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS revisions(project TEXT, version INTEGER, model TEXT, created TEXT, author TEXT, message TEXT, PRIMARY KEY(project,version));
CREATE TABLE IF NOT EXISTS drafts(id TEXT PRIMARY KEY, project TEXT, name TEXT, author TEXT, base INTEGER, etag INTEGER,
                                 status TEXT, model TEXT, updated TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS materials(id TEXT PRIMARY KEY, project TEXT, name TEXT, content TEXT, created TEXT);
"""

class APIError(Exception):
    def __init__(self,status,message,**extra):
        super().__init__(message)
        self.status=status
        self.extra=extra


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def db():
    con=sqlite3.connect(DATA/"workbench.sqlite3", timeout=10)
    con.row_factory=sqlite3.Row
    return con


def data(value):
    return json.dumps(value,ensure_ascii=False,separators=(",",":"))


def record(row):
    return dict(row) if row is not None else None


def fresh(con, project, name, author, version, model):
    id=uid()
    con.execute("INSERT INTO drafts VALUES(?,?,?,?,?,?,?,?,?,?)",
                (id,project,name,author,version,1,"editing",data(model),now(),""))
    return id


def insert_project(con,name,author,is_demo=False):
    id=uid()
    con.execute("INSERT INTO projects(id,name) VALUES(?,?)",(id,name))
    model=demo_model() if is_demo else {"groups":[],"flows":[]}
    return id,fresh(con,id,"首次编制",author,0,model)


def project(con,id):
    r=con.execute("SELECT * FROM projects WHERE id=?",(id,)).fetchone()
    if r is None:
        raise APIError(404,"项目不存在。")
    return dict(r)


def current_revision(con, id, version):
    if not version:
        return None
    r=con.execute("SELECT * FROM revisions WHERE project=? AND version=?",(id,version)).fetchone()
    if r is None:
        raise APIError(404,"未找到该正式版本。")
    r=dict(r)
    r["model"]=json.loads(r["model"])
    return r


def draft(con, pid, id):
    r=con.execute("SELECT * FROM drafts WHERE project=? AND id=?",(pid,id)).fetchone()
    if r is None:
        raise APIError(404,"未找到修订稿。")
    r=dict(r)
    r["model"]=json.loads(r["model"])
    return r


def summary(con,p):
    pid=p["id"]
    drafts=[dict(r) for r in con.execute(
        "SELECT id,name,author,base,etag,status,updated,note FROM drafts WHERE project=? ORDER BY updated DESC,rowid DESC",(pid,))]
    revisions=[dict(r) for r in con.execute(
        "SELECT version,created,author,message FROM revisions WHERE project=? ORDER BY version DESC",(pid,))]
    materials=[dict(r) for r in con.execute(
        "SELECT id,name,created,length(content) AS size FROM materials WHERE project=? ORDER BY rowid DESC",(pid,))]
    return {"project":p,"drafts":drafts,"revisions":revisions,"materials":materials,
            "company":policy.profile_summary(policy.read_profile(COMPANY))}


def diff(a,b):
    old_groups={g["id"]:g for g in a["groups"]}
    old_flows={f["id"]:f for f in a["flows"]}
    rows=[]
    for current,previous,kind in [(b["groups"],old_groups,"工作模块"),(b["flows"],old_flows,"L3")]:
        current_ids={c["id"] for c in current}
        rows.extend({"name":g["name"],"kind":kind,"action":"删除","details":[]} for k,g in previous.items() if k not in current_ids)
        for c in current:
            prior=previous.get(c["id"])
            if prior is None:
                rows.append({"name":c["name"],"kind":kind,"action":"新增","details":[]})
            elif c!=prior:
                keys={"l1":"业务名称","l1code":"业务编号","name":"名称","code":"编号","phase":"所属阶段","coverage":"覆盖方式","trigger":"开始条件",
                      "result":"结束结果","source":"参考依据","group":"所属 L2","parts":"拆图方案"}
                details=[keys[k] for k in keys if c.get(k)!=prior.get(k)]
                prev={s["id"]:s for s in prior.get("steps",[])}
                nxt={s["id"]:s for s in c.get("steps",[])}
                for id in dict.fromkeys([*prev,*nxt]):
                    left,right=prev.get(id),nxt.get(id)
                    if left==right:
                        continue
                    if left is None or right is None:
                        details.append(("新增动作 " if right else "删除动作 ")+(right or left)["name"])
                        continue
                    changed={"name":"动作","role":"角色","subject":"主体","output":"产出","part":"所属图", "kind":"节点类型",
                             "next":"下一步/是", "no":"否分支", "reference":"依据"}
                    def label(step,key,rows,flow):
                        val=step[key]
                        if key in {"next","no"}:
                            return rows.get(val,{}).get("name","流程结束" if val=="@end" else "按顺序")
                        if key=="part":
                            return next((x["name"] for x in flow["parts"] if x["id"]==val),"主图")
                        return val or "空白"
                    differences=[f"{title} {label(left,key,prev,prior)} → {label(right,key,nxt,c)}"
                                 for key,title in changed.items() if left[key]!=right[key]]
                    details.append(f"{left['name']}（{'；'.join(differences)}）")
                if list(prev)!=list(nxt) and set(prev)==set(nxt):
                    details.append("调整动作顺序")
                rows.append({"name":c["name"],"kind":kind,"action":"修改","details":details})
    return rows


def token(name):
    value=base64.urlsafe_b64encode(name.encode()).decode().rstrip("=")
    return value+"."+hmac.new(SECRET,value.encode(),hashlib.sha256).hexdigest()


def identity(cookie_header):
    jar=cookies.SimpleCookie()
    try:
        jar.load(cookie_header or "")
        value,sign=jar["workflow_session"].value.split(".",1)
        expected=hmac.new(SECRET,value.encode(),hashlib.sha256).hexdigest()
        if hmac.compare_digest(expected,sign):
            return base64.urlsafe_b64decode(value+"="*(-len(value)%4)).decode()
    except (KeyError,ValueError,cookies.CookieError,UnicodeError):
        pass
    return ""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        if not getattr(self.server,"desktop_host",""):
            print(f"{now()} {fmt % args}",file=sys.stderr)

    def reply(self, code, content, kind, extra=None):
        self.send_response(code)
        self.send_header("Content-Type",kind)
        self.send_header("Content-Length",str(len(content)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","same-origin")
        self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'; object-src 'none'; base-uri 'self'; form-action 'self'")
        for key,value in (extra or {}).items():
            self.send_header(key,value)
        self.end_headers()
        self.wfile.write(content)

    def json(self, response, status=200, **kwargs):
        self.reply(status,data(response).encode(),"application/json; charset=utf-8",kwargs)

    def payload(self):
        length=int(self.headers.get("Content-Length","0"))
        if not 0<=length<=MAX_JSON:
            raise APIError(413,"请求超出大小限制。")
        value=json.loads(self.rfile.read(length) or b"{}")
        if not isinstance(value,dict):
            raise ValueError("请求格式无效。")
        return value

    def binary(self,filename,content):
        mime={"xlsx":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
              "zip":"application/zip","drawio":"application/xml"}[filename.rsplit(".",1)[-1]]
        self.reply(200,content,mime,{"Content-Disposition":f"attachment; filename*=UTF-8''{quote(filename)}"})

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def dispatch(self,method):
        url=urlsplit(self.path)
        parts=url.path.strip("/").split("/")
        query={k:v[-1] for k,v in parse_qs(url.query).items()}
        try:
            desktop=getattr(self.server,"desktop_host","")
            if desktop and self.headers.get("Host")!=desktop:
                raise APIError(403,"请从工作台窗口访问。")
            if desktop and parts==["desktop"] and method=="GET":
                key=getattr(self.server,"launch_key","")
                if not key or not hmac.compare_digest(key,query.get("key","")):
                    raise APIError(403,"请重新打开工作台。")
                self.server.launch_key=""
                name=field(os.environ.get("USERNAME"),60) or "本机用户"
                return self.reply(303,b"","text/plain",{"Location":"/",
                    "Set-Cookie":f"workflow_session={token(name)}; Path=/; HttpOnly; SameSite=Strict"})
            origin=self.headers.get("Origin")
            if method=="POST" and origin and urlsplit(origin).netloc!=self.headers.get("Host"):
                raise APIError(403,"请从当前工作台页面提交修改。")
            user=identity(self.headers.get("Cookie"))
            if parts[0]!="api":
                if method!="GET":
                    raise APIError(405,"操作不受支持。")
                return self.static(url.path)
            if parts==["api","session"]:
                if method=="POST":
                    if desktop:
                        raise APIError(403,"请重新打开工作台。")
                    form=self.payload()
                    if PASSCODE and not hmac.compare_digest(str(form.get("passcode","")).encode(),PASSCODE.encode()):
                        raise APIError(401,"试点邀请码有误。")
                    name=field(form.get("name"),60)
                    if not name:
                        raise APIError(400,"请输入你的称呼。")
                    self.json({"user":name,"gated":bool(PASSCODE),"generation":compose.enabled()},**{"Set-Cookie":f"workflow_session={token(name)}; Path=/; HttpOnly; SameSite=Strict"})
                else:
                    self.json({"user":user,"gated":bool(PASSCODE),"generation":compose.enabled()})
                return
            if not user:
                raise APIError(401,"请先进入工作台。")
            if parts==["api","scope-template"] and method=="GET":
                return self.binary("业务目录模板.xlsx",scope_template())
            reference=COMPANY.parent/"catalogs.xlsx"
            if parts==["api","catalogs"] and method=="GET":
                return self.json({"options":scope_options(reference.read_bytes()) if reference.is_file() else []})
            if parts==["api","scope-reference"] and method=="GET":
                if not reference.is_file():
                    raise APIError(404,"尚未配置业务目录参考。")
                return self.binary("五一行动运营业务目录参考.xlsx",reference.read_bytes())
            form=self.payload() if method=="POST" else {}
            if parts==["api","import-scope"] and method=="POST":
                options=scope_options(base64.b64decode(form["content"],validate=True))
                if not options:
                    raise ValueError("没有找到工作模块。请上传键盘图、流程清单，或填写业务目录模板。")
                return self.json({"options":options,"groups":options[0]["groups"]})
            if parts==["api","preview"] and method=="POST":
                m=clean_model(form["model"])
                f=next((f for f in m["flows"] if f["id"]==form.get("flow")),None)
                return self.json({"issues":validate(m),"graph":layout(f,form.get("part") or None) if f else None})
            if len(parts)>=2 and parts[1]=="projects":
                con=db()
                try:
                    with con:
                        if method=="POST" and parts[-1] not in {"prompt","generate","agent-draft","evidence","suggest"}:
                            con.execute("BEGIN IMMEDIATE")
                        self.projects(con,parts[2:],method,query,form,user)
                finally:
                    con.close()
                return
            raise APIError(404,"找不到此页面。")
        except APIError as e:
            self.json({"error":str(e),**e.extra},e.status)
        except (ValueError,KeyError,TypeError,IndexError,ParseError,BadZipFile) as e:
            message=str(e) if isinstance(e,ValueError) and type(e) is ValueError else "无法读取所选内容，请确认文件或输入格式。"
            self.json({"error":message},400)
        except (BrokenPipeError,ConnectionResetError):
            pass
        except Exception as e:
            print(f"{type(e).__name__}: {e}",file=sys.stderr)
            self.json({"error":"操作失败，当前内容未发布。请稍后重试。"},500)

    def static(self, pathname):
        files={"/":("index.html","text/html"),"/app.js":("app.js","text/javascript"),"/style.css":("style.css","text/css")}
        if pathname=="/favicon.ico":
            return self.reply(204,b"","text/plain")
        if pathname not in files:
            raise APIError(404,"找不到此页面。")
        filename,mime=files[pathname]
        self.reply(200,(ROOT/"static"/filename).read_bytes(),mime+"; charset=utf-8")

    def projects(self,con,path,method,query,body,user):
        if not path:
            if method=="GET":
                return self.json({"projects":[dict(r) for r in con.execute("SELECT * FROM projects ORDER BY rowid DESC")]})
            name=field(body.get("name"),80)
            if not name:
                raise APIError(400,"请输入项目名称。")
            pid,did=insert_project(con,name,user,body.get("demo") is True)
            con.commit()
            return self.json({"id":pid,"draft":did},201)
        p=project(con,path[0]); pid=p["id"]; ver=p["version"]
        tail=path[1:]
        if not tail and method=="GET":
            return self.json(summary(con,p))
        if tail==["suggest"] and method=="POST":
            model=clean_model(body["model"])
            ids=body.get("flows")
            available={f["id"] for f in model["flows"]}
            if not isinstance(ids,list) or not 1<=len(ids)<=12 or any(not isinstance(x,str) or x not in available for x in ids):
                raise ValueError("请选择 1 至 12 张需要修改的流程。")
            instruction=field(body.get("instruction"),4000)
            if not instruction:
                raise ValueError("请写一句要怎么改。")
            roles=policy.read_profile(COMPANY)["roles"]
            candidate=compose.revised(compose.model_result(compose.revision_prompt(model,ids,instruction,roles)),
                                      model,ids,roles)
            changes=diff(model,candidate)
            if not changes:
                raise ValueError("这次没有可应用的变化。")
            old={(i["flow"],i["message"]) for i in validate(model)}
            issues=[i for i in validate(candidate) if i["flow"] in ids and (i["flow"],i["message"]) not in old]
            return self.json({"model":candidate,"changes":changes,"issues":issues})
        if tail in (["prompt"],["generate"],["agent-draft"],["evidence"]) and method=="POST":
            model=clean_model(body["model"])
            profile=policy.read_profile(COMPANY) if body.get("use_company",True) is not False else {"roles":[],"documents":[]}
            if tail==["agent-draft"]:
                return self.json(compose.prepare(body.get("reply"),model,profile["roles"]))
            group_id=field(body.get("group"),64) if tail==["generate"] else ""
            groups=[g for g in model["groups"] if not group_id or g["id"]==group_id]
            if group_id and not groups:
                raise ValueError("目录没有找到，请重新导入。")
            existing=[f["name"] for f in model["flows"] if f["group"]==group_id] if group_id else []
            ids=body.get("materials",[])
            if not isinstance(ids,list) or len(ids)>50 or any(not isinstance(id,str) for id in ids):
                raise ValueError("请重新选择参考资料，一次最多选择 50 份。")
            rows=con.execute("SELECT id,name,content FROM materials WHERE project=? ORDER BY rowid",(pid,))
            materials=[dict(row) for row in rows if row["id"] in ids]
            for item in materials:
                path=DATA/"materials"/(item["id"]+".pdf")
                if path.is_file():
                    item["path"]=path
            notes=field(body.get("notes"),16000)
            focus=field(body.get("topic"),180) or notes[:1200] or ("" if model["groups"] else p["name"])
            retrieval=policy.find_evidence(profile,groups,focus,materials,p["name"])
            if tail==["evidence"]:
                return self.json(retrieval)
            if not materials and not notes and not retrieval["evidence"]:
                if group_id:
                    question=f"「{groups[0]['name']}」缺少可起草的依据。可上传专项资料或补一句实际做法。"
                    model["questions"]=list(dict.fromkeys([*model["questions"],question]))[:20]
                    return self.json({"model":model,"added":[],"duplicates":[],"questions":[question]})
                raise ValueError("请导入已确认的业务目录、上传手头资料，或写一句要梳理的业务。")
            prompt=compose.input_prompt({"groups":groups},notes,materials,profile,retrieval,existing)
            if tail==["prompt"]:
                return self.json({"prompt":compose.SYSTEM+"\n\n"+prompt})
            return self.json(compose.prepare(compose.model_result(prompt),model,profile["roles"],group_id or None))
        if tail==["materials"] and method=="POST":
            label=field(body.get("name"),140)
            if not label:
                raise ValueError("请填写参考材料名称。")
            mid=uid()
            raw=base64.b64decode(body["content"],validate=True) if "content" in body else None
            saved=DATA/"materials"/(mid+".pdf") if raw is not None and label.lower().endswith(".pdf") else None
            created=False
            try:
                if saved:
                    from pypdf import PdfReader
                    from pypdf.errors import PdfReadError
                    saved.parent.mkdir(exist_ok=True)
                    with saved.open('xb') as stream:
                        created=True
                        stream.write(raw)
                    try:
                        with saved.open('rb') as stream:
                            pdf=PdfReader(stream)
                            content=field('\n'.join(p.extract_text() or '' for p in pdf.pages[:3]),12000)
                            content=(content+'\n\n' if content else '')+f'〔PDF 共 {len(pdf.pages)} 页。起草时按已选业务目录和章节检索原件。〕'
                    except PdfReadError as error:
                        raise ValueError("无法打开 PDF，请确认文件可正常打开且无需密码。") from error
                else:
                    content=material_text(label,raw) if raw is not None else field(body.get("text"),32000)
                if not content:
                    raise ValueError("请加入需要参考的材料或文字。")
                con.execute("INSERT INTO materials VALUES(?,?,?,?,?)",(mid,pid,label,content,now()))
                con.commit()
            except Exception:
                if created:
                    saved.unlink(missing_ok=True)
                raise
            return self.json({"id":mid,"name":label,"content":content},201)
        if len(tail)==2 and tail[0]=="materials" and method=="GET":
            item=con.execute("SELECT * FROM materials WHERE project=? AND id=?",(pid,tail[1])).fetchone()
            if not item:
                raise APIError(404,"找不到该参考资料。")
            return self.json(dict(item))
        if tail==["drafts"] and method=="POST":
            name=field(body.get("name"),80) or "新修订稿"
            base=current_revision(con,pid,ver)
            id=fresh(con,pid,name,user,ver,base["model"] if base else {"groups":[],"flows":[]})
            con.commit()
            return self.json({"id":id},201)
        if len(tail)>=2 and tail[0]=="drafts":
            d=draft(con,pid,tail[1]); action=tail[2:]
            if not action and method=="GET":
                return self.json(d)
            if action==["compare"] and method=="GET":
                base=current_revision(con,pid,d["base"])
                return self.json({"changes":diff(base["model"] if base else {"groups":[],"flows":[]},d["model"])})
            if action==["export"] and method=="GET":
                return self.binary(*exports(d["model"],ver,date.today().isoformat(),True,query.get("kind","all")))
            if method=="POST":
                return self.mutate(con,p,d,action,body,user)
        if tail in (["published"],["published","export"]) and method=="GET":
            rev=current_revision(con,pid,int(query.get("version",ver)))
            if not rev:
                raise APIError(404,"尚无正式版本。")
            if len(tail)==1:
                return self.json(rev)
            return self.binary(*exports(rev["model"],rev["version"],rev["created"][:10],False,query.get("kind","all")))
        raise APIError(404,"找不到此操作。")

    def mutate(self,con,p,d,action,form,user):
        id=d["id"]
        if form.get("etag")!=d["etag"]:
            raise APIError(409,"该修订稿已被更新。请重新打开修订稿，核对后再提交。")
        if action==["save"] and d["status"]=="editing":
            model=clean_model(form["model"])
            con.execute("UPDATE drafts SET model=?,etag=etag+1,updated=? WHERE id=?",(data(model),now(),id))
        elif action==["submit"] and d["status"]=="editing":
            model=clean_model(form["model"])
            con.execute("UPDATE drafts SET model=?,status='review',etag=etag+1,updated=?,note=? WHERE id=?",
                        (data(model),now(),field(form.get("note"),800),id))
        elif action==["return"] and d["status"]=="review":
            note=field(form.get("note"),800)
            if not note:
                raise APIError(400,"请说明要修改的地方。")
            con.execute("UPDATE drafts SET status='editing',etag=etag+1,updated=?,note=? WHERE id=?",(now(),note,id))
        elif action==["merge"] and d["status"]=="review":
            if d["base"]!=p["version"]:
                raise APIError(409,"正式版本已更新，请从当前版本新建修订稿，再把原稿中的改动带过去。")
            issues=validate(d["model"])
            if issues:
                raise APIError(422,"请补齐发布检查中的问题后再合并。",issues=issues)
            v=p["version"]+1
            con.execute("INSERT INTO revisions VALUES(?,?,?,?,?,?)",(p["id"],v,data(d["model"]),now(),user,field(form.get("note"),800)))
            con.execute("UPDATE projects SET version=? WHERE id=?",(v,p["id"]))
            con.execute("UPDATE drafts SET status='merged',etag=etag+1,updated=? WHERE id=?",(now(),id))
        else:
            raise APIError(409,"当前修订稿状态不支持这个操作。")
        con.commit()
        self.json(draft(con,p["id"],id))


def setup():
    DATA.mkdir(parents=True,exist_ok=True)
    con=db()
    try:
        con.executescript(SCHEMA)
    finally:
        con.close()


def configure_data(directory):
    global DATA, COMPANY
    DATA=directory
    COMPANY=DATA/"company"/"profile.json"
    compose.configure(DATA/"model.json")


def main():
    parser=argparse.ArgumentParser(description="业务流程编制工作台")
    parser.add_argument("--host",default=os.environ.get("WORKFLOW_HOST","127.0.0.1"))
    parser.add_argument("--port",type=int,default=int(os.environ.get("PORT","8765")))
    args=parser.parse_args()
    if args.host not in {"localhost","127.0.0.1","::1"} and not PASSCODE:
        parser.error("跨设备试点时请先配置 WORKFLOW_PASSCODE。")
    configure_data(DATA)
    setup()
    with ThreadingHTTPServer((args.host,args.port),Handler) as server:
        print(f"业务流程编制工作台  http://{args.host}:{args.port}",flush=True)
        server.serve_forever()


if __name__=="__main__":
    main()
