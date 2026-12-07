from http.cookiejar import CookieJar
from io import BytesIO
from pathlib import Path
import json
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from urllib.error import HTTPError
from urllib.request import build_opener, HTTPCookieProcessor, Request
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import app
from files import book, checklist, excel_rows, exports, import_scope, keyboard, scope_options, scope_template
from flow_model import demo_model, layout, validate


class ModelTests(TestCase):
    def test_formats_and_shared_identifiers(self):
        model=demo_model()
        self.assertEqual(validate(model),[])
        self.assertEqual(list(excel_rows(scope_template()))[0][1][1],{"A":"所属阶段","B":"工作模块"})
        self.assertEqual([g["code"] for g in import_scope(keyboard(model))],["A1","B1"])

    def test_company_catalog_formats_and_preserves_source_codes(self):
        raw=book([
            ("01甲键盘图",[20]*3,[["甲业务流程键盘图"],["L1 ｜ 甲业务"],["A 筹备","","C 运行"],
                ["A1方案准备","A2团队安排","C1 日常办理"],["01 编制方案","","01 接受申请"]]),
            ("02乙键盘图",[20]*2,[["乙业务流程框架键盘图"],["L1 流程类 ｜ 乙业务"],
                ["准备工作\n〔战略〕","项目办理\n〔运营〕"],["接收资料","安排办理"]])
        ])
        first,second=scope_options(raw)
        self.assertEqual(first["name"],"甲业务")
        self.assertEqual([(g["phase"],g["code"]) for g in first["groups"]],
                         [("筹备","A1"),("筹备","A2"),("运行","C1")])
        self.assertEqual([g["phase"] for g in second["groups"]],["战略","运营"])
        self.assertTrue(all(g["code_auto"] for g in second["groups"]))
        simple=book([("业务目录",[20]*2,[["业务名称","乙业务"],["所属阶段","工作模块"],
                         ["准备","准备工作"],["","备料"]])])
        self.assertEqual([(g["l1"],g["phase"],g["name"]) for g in import_scope(simple)],
                         [("乙业务","准备","准备工作"),("乙业务","准备","备料")])
        table=book([("流程清单",[20]*4,[["序号","L1 流程类","L2 类别(POS)","L2 流程组"],
                         ["1","乙业务","运营","C1 项目办理"],["2","","","C2 归档"]])])
        self.assertEqual([g["code"] for g in import_scope(table)],["C1","C2"])

    def test_actions_and_cross_diagram_exports(self):
        model=demo_model()
        sheets=dict(excel_rows(checklist(model)))
        self.assertEqual(sheets["跨图衔接"][1]["G"],"核对后的资料")
        self.assertEqual(sheets["动作明细"][3]["H"],"A1-01-02")
        before=exports(model,1,"2026-12-03",False,"all")
        self.assertEqual(before,exports(model,1,"2026-12-03",False,"all"))
        with ZipFile(BytesIO(before[1])) as contents:
            pages=[name for name in contents.namelist() if name.endswith(".drawio")]
            self.assertEqual(len(pages),3)
            for p in pages:
                doc=ET.fromstring(contents.read(p))
                self.assertEqual(doc.find("diagram").get("name"),Path(p).stem)
                self.assertEqual(len(doc.findall("diagram")),1)
                cells={c.get("id"):c for c in doc.findall(".//mxCell")}
                for edge in (c for c in cells.values() if c.get("edge")=="1"):
                    self.assertIn(edge.get("source"),cells)
                    self.assertIn(edge.get("target"),cells)

    def test_draft_preview_can_leave_gaps(self):
        model=demo_model()
        f=model["flows"][0]
        f["steps"][1]["output"]=""
        f["steps"][0]["role"]=""
        messages=" ".join(i["message"] for i in validate(model))
        self.assertIn("交接",messages)
        self.assertIn("角色",messages)
        g=layout(f,"p1")
        self.assertTrue(g["nodes"])
        self.assertEqual(g["handoffs"][0]["data"],"交接产出待补")
        self.assertIn("角色待补",{lane["role"] for lane in g["lanes"]})

    def test_decision_and_invalid_exit(self):
        m=demo_model()
        f=m["flows"][1]
        f["steps"][0].update(kind="decision",name="资料齐全？",no="@end")
        self.assertEqual(validate(m),[])
        g=layout(f)
        self.assertIn("是", [edge["label"] for edge in g["edges"]])
        self.assertIn("否", [edge["label"] for edge in g["edges"]])
        f["steps"][0]["no"]=""
        self.assertIn("缺「否」",str(validate(m)))
        f["steps"][1]["next"]="n5"
        self.assertIn("缺少可到达结束",str(validate(m)))


class ServiceTests(TestCase):
    def test_review_export_history_and_conflict(self):
        with TemporaryDirectory() as work:
            old=app.DATA
            app.DATA=Path(work)
            app.setup()
            http=app.ThreadingHTTPServer(("127.0.0.1",0),app.Handler)
            thread=Thread(target=http.serve_forever,daemon=True)
            thread.start()
            try:
                base=f"http://127.0.0.1:{http.server_port}/api"
                client=build_opener(HTTPCookieProcessor(CookieJar()))
                def call(path, body=None):
                    req=Request(base+path,data=json.dumps(body).encode() if body is not None else None,
                                headers={"Content-Type":"application/json"})
                    try:
                        with client.open(req,timeout=8) as r:
                            return r.status,json.load(r) if "json" in r.headers["Content-Type"] else r.read()
                    except HTTPError as err:
                        with err:
                            return err.code,json.load(err)
                self.assertEqual(call("/projects")[0],401)
                self.assertEqual(call("/session",{"name":"测试用户","passcode":app.PASSCODE})[0],200)
                _,project=call("/projects",{"name":"独立编制测试"})
                root="/projects/"+project["id"]
                initial=root+"/drafts/"+project["draft"]
                _,d=call(initial)
                self.assertEqual(call(initial+"/submit",{"etag":d["etag"],"model":d["model"]})[0],200)
                _,review=call(initial)
                self.assertEqual(call(initial+"/merge",{"etag":review["etag"]})[0],422)
                _,back=call(initial+"/return",{"etag":review["etag"],"note":"补齐业务目录"})
                m=demo_model()
                self.assertEqual(call(initial+"/save",{"etag":review["etag"],"model":m})[0],409)
                _,ready=call(initial+"/submit",{"etag":back["etag"],"model":m})
                _,parallel=call(root+"/drafts",{"name":"第二份稿"})
                parallel_path=root+"/drafts/"+parallel["id"]
                _,p=call(parallel_path)
                _,p=call(parallel_path+"/submit",{"etag":p["etag"],"model":m})
                self.assertEqual(call(initial+"/merge",{"etag":ready["etag"]})[0],200)
                self.assertEqual(call(parallel_path+"/merge",{"etag":p["etag"]})[0],409)
                _,revision=call(root+"/published")
                self.assertEqual(revision["version"],1)
                self.assertEqual(revision["model"],m)
                for kind in ("keyboard","checklist","drawio","all"):
                    self.assertEqual(call(root+"/published/export?kind="+kind)[0],200)
                _,new=call(root+"/drafts",{"name":"基于 V1.0 修订"})
                _,loaded=call(root+"/drafts/"+new["id"])
                self.assertEqual(loaded["model"],m)
            finally:
                http.shutdown()
                http.server_close()
                thread.join()
                app.DATA=old
