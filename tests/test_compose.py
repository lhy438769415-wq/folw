from unittest import TestCase
from copy import deepcopy
import json

import compose
from policy import Section, query_terms, score
from flow_model import demo_model, routes


class ComposeTests(TestCase):
    def test_agent_draft_can_be_added_without_overwriting_existing_flows(self):
        model=demo_model()
        before=deepcopy(model)
        data={"flows":[{"group_code":"A1","name":"事项接收与办理"},{
            "group_code":"A1","name":"通用申请","trigger":"收到申请","result":"已反馈",
            "parts":["准备","办理"],
            "steps":[{"name":"核对资料","subject":"项目管理机构","role":"经办人","output":"已核资料","part":1,"next":2},
                     {"name":"反馈结果","subject":"事业部（群）","role":"办理人","part":2,"next":"@end"}]}],
             "questions":["谁接收结果？"]}
        res=compose.prepare("\x60\x60\x60json\n"+json.dumps(data,ensure_ascii=False)+"\n\x60\x60\x60",model)
        self.assertEqual(before,model)
        self.assertEqual(res["duplicates"],["事项接收与办理"])
        new=res["model"]["flows"][-1]
        self.assertEqual(new["code"],"A1-02")
        self.assertEqual(list(routes(new))[0][1],new["steps"][1]["id"])
        self.assertEqual(res["model"]["questions"],["谁接收结果？"])

    def test_unknown_group_and_unconfirmed_facts_remain_visible(self):
        raw=json.dumps({"flows":[{"group_code":"不存在","name":"事项","steps":[{"name":"办理"}]}]},ensure_ascii=False)
        model=compose.prepare(raw,demo_model())["model"]
        draft=model["flows"][-1]
        self.assertEqual(draft["group"],"")
        self.assertEqual(draft["steps"][0]["role"],"")
        with self.assertRaises(ValueError):
            compose.prepare("文字回复",model)

    def test_roles_use_company_names_and_surface_ambiguous_shorthand(self):
        roles=[{"name":"总部财务部","subject":"公司","aliases":["财务"]},
               {"name":"项目财务","subject":"项目管理机构","aliases":["财务"]}]
        raw={"flows":[{"group_code":"A1","name":"办理付款","steps":[
            {"name":"办理复核","role":"财务","subject":"公司"},
            {"name":"登记付款","role":"财务"}]}]}
        result=compose.prepare(json.dumps(raw,ensure_ascii=False),demo_model(),roles)
        steps=result["model"]["flows"][-1]["steps"]
        self.assertEqual([s["role"] for s in steps],["总部财务部","财务"])
        self.assertIn("总部财务部、项目财务",result["questions"][0])

    def test_number_search_distinguishes_attachments_with_shared_prefix(self):
        near=Section("附件12",(),12,12)
        exact=Section("附件 1",(),1,1,label="作业流程表")
        terms=query_terms("附件 1")
        self.assertEqual(score(near,terms),0)
        self.assertGreater(score(exact,terms),0)

    def test_scoped_generation_keeps_existing_flows_and_requires_l4_handoff(self):
        original=demo_model()
        raw={"flows":[{"group_code":"A1","name":"事项接收与办理"},
                      {"group_code":"A1","name":"实物交接","parts":["准备","交接"],"steps":[
                          {"name":"整理实物","part":1,"next":2},{"name":"办理签收","part":2}]}]}
        result=compose.prepare(json.dumps(raw),original,group_id="scope1")
        self.assertEqual(len(result["added"]),1)
        self.assertEqual(result["model"]["flows"][:-1],original["flows"])
        self.assertEqual(result["model"]["flows"][-1]["parts"],[])
        raw["flows"][-1]["steps"][0]["output"]="待交接清单"
        ready=compose.prepare(json.dumps(raw),original,group_id="scope1")
        self.assertEqual(len(ready["model"]["flows"][-1]["parts"]),2)
        raw["flows"][-1]["group_code"]="B1"
        with self.assertRaisesRegex(ValueError,"L2"):
            compose.prepare(json.dumps(raw),original,group_id="scope1")

    def test_revision_keeps_unselected_flows_and_remaps_new_steps(self):
        original=demo_model()
        flow=original["flows"][0]
        steps=[{"id":s["id"]} for s in flow["steps"]]
        steps[0]["next"]="new-check"
        steps.insert(1,{"id":"new-check","name":"校验申请","part":"p1","next":steps[1]["id"]})
        raw={"flows":[{"id":flow["id"],"steps":steps}]}
        result=compose.revised(json.dumps(raw),original,[flow["id"]],[])
        self.assertEqual(result["flows"][1:],original["flows"][1:])
        updated=result["flows"][0]["steps"]
        self.assertEqual(updated[0]["next"],updated[1]["id"])
        self.assertEqual(updated[1]["next"],updated[2]["id"])
        with self.assertRaisesRegex(ValueError,"范围"):
            compose.revised(json.dumps(raw),original,["unselected"],[])
        raw["flows"][0]["steps"][0]["next"]="missing"
        with self.assertRaisesRegex(ValueError,"断开"):
            compose.revised(json.dumps(raw),original,[flow["id"]],[])
