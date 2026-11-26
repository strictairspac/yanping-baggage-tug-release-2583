"""合入引擎的纯逻辑测试：python3 -m unittest tests.test_merge -v（在 backend 目录下运行）。"""

import copy
import unittest

from src.domain.inputs import validate
from src.domain.merge import (
    assemble,
    build_plan,
    changed_keys,
    decision_survivors,
    extract_intents,
)

LABELS = {"left": "甲组（甲稿）", "right": "乙组（乙稿）"}

BASE = {
    "vehicles": [
        {"asset": "YP-T12", "category": "电动"},
        {"asset": "YP-T13", "category": "电动"},
        {"asset": "YP-D22", "category": "柴油"},
    ],
    "requirements": [
        {"category": "电动", "check": "制动"},
        {"category": "电动", "check": "牵引销"},
        {"category": "柴油", "check": "制动"},
    ],
    "evidence": [
        {"seq": 1, "asset": "YP-T12", "check": "制动", "checked": 450, "expires": 570, "status": "pass"},
        {"seq": 2, "asset": "YP-T12", "check": "牵引销", "checked": 460, "expires": 550, "status": "pass"},
        {"seq": 3, "asset": "YP-D22", "check": "制动", "checked": 410, "expires": 480, "status": "pass"},
    ],
}


def draft():
    return copy.deepcopy(BASE)


def plan_for(left, right, base=None):
    base = BASE if base is None else base
    intents = {"left": extract_intents(base, left), "right": extract_intents(base, right)}
    return build_plan(base, intents, LABELS), intents


def decided(plan, choice):
    return {conflict["key"]: choice for conflict in plan["conflicts"]}


class AutoMergeTest(unittest.TestCase):
    def test_non_conflicting_changes_all_kept(self):
        left = draft()
        left["vehicles"].append({"asset": "YP-T14", "category": "电动"})
        right = draft()
        right["evidence"][0]["expires"] = 600
        plan, _ = plan_for(left, right)
        self.assertEqual(plan["conflicts"], [])
        self.assertEqual(len(plan["auto"]), 2)
        final = assemble(BASE, plan, {})
        validate(final)
        self.assertIn({"asset": "YP-T14", "category": "电动"}, final["vehicles"])
        self.assertEqual(next(row for row in final["evidence"] if row["seq"] == 1)["expires"], 600)

    def test_same_change_on_both_sides_is_not_a_conflict(self):
        left, right = draft(), draft()
        for payload in (left, right):
            payload["vehicles"][0]["category"] = "混动"
        plan, _ = plan_for(left, right)
        self.assertEqual(plan["conflicts"], [])
        self.assertEqual([change["source"] for change in plan["auto"]], ["both"])
        final = assemble(BASE, plan, {})
        self.assertEqual(final["vehicles"][0]["category"], "混动")

    def test_identical_drafts_produce_empty_plan(self):
        plan, _ = plan_for(draft(), draft())
        self.assertEqual(plan["auto"], [])
        self.assertEqual(plan["conflicts"], [])


class RecordConflictTest(unittest.TestCase):
    def test_same_record_two_contents_needs_review(self):
        left, right = draft(), draft()
        left["vehicles"][2]["category"] = "电动"
        right["vehicles"][2]["category"] = "燃气"
        right["requirements"].append({"category": "燃气", "check": "制动"})  # 让乙稿自身合法
        plan, _ = plan_for(left, right)
        self.assertEqual(len(plan["conflicts"]), 1)
        conflict = plan["conflicts"][0]
        self.assertEqual(conflict["kind"], "record")
        self.assertEqual([option["id"] for option in conflict["options"]], ["left", "right"])
        final = assemble(BASE, plan, {conflict["key"]: "right"})
        validate(final)
        self.assertEqual(final["vehicles"][2]["category"], "燃气")
        other = assemble(BASE, plan, {conflict["key"]: "left"})
        validate(other)
        self.assertEqual(other["vehicles"][2]["category"], "电动")

    def test_delete_versus_modify_is_a_conflict(self):
        left, right = draft(), draft()
        left["evidence"] = [row for row in left["evidence"] if row["seq"] != 3]
        right["evidence"][2]["expires"] = 500
        plan, _ = plan_for(left, right)
        self.assertEqual(len(plan["conflicts"]), 1)
        conflict = plan["conflicts"][0]
        removed = assemble(BASE, plan, {conflict["key"]: "left"})
        self.assertNotIn(3, [row["seq"] for row in removed["evidence"]])
        kept = assemble(BASE, plan, {conflict["key"]: "right"})
        self.assertEqual(next(row for row in kept["evidence"] if row["seq"] == 3)["expires"], 500)


class CrossConflictTest(unittest.TestCase):
    def test_requirement_removal_meets_new_receipt(self):
        left = draft()
        left["requirements"] = [row for row in left["requirements"] if row["check"] != "牵引销"]
        left["evidence"] = [row for row in left["evidence"] if row["seq"] != 2]
        validate(left)  # 改动稿本身必须合法
        right = draft()
        right["evidence"].append(
            {"seq": 7, "asset": "YP-T12", "check": "牵引销", "checked": 470, "expires": 560, "status": "pass"})
        plan, _ = plan_for(left, right)
        crosses = [conflict for conflict in plan["conflicts"] if conflict["kind"] == "cross"]
        self.assertEqual(len(crosses), 1)
        self.assertIn("撤下必检项目 电动/牵引销", crosses[0]["summary"])
        self.assertIn("序号 7", crosses[0]["summary"])
        # 撤下：必检项目与新增回执都不在结果中
        dropped = assemble(BASE, plan, {crosses[0]["key"]: "drop"})
        validate(dropped)
        self.assertNotIn({"category": "电动", "check": "牵引销"}, dropped["requirements"])
        self.assertNotIn(7, [row["seq"] for row in dropped["evidence"]])
        self.assertNotIn(2, [row["seq"] for row in dropped["evidence"]])
        # 保留：必检项目留下，新增回执接收
        kept = assemble(BASE, plan, {crosses[0]["key"]: "keep"})
        validate(kept)
        self.assertIn({"category": "电动", "check": "牵引销"}, kept["requirements"])
        self.assertIn(7, [row["seq"] for row in kept["evidence"]])

    def test_vehicle_removal_meets_new_receipt(self):
        left = draft()
        left["vehicles"] = [row for row in left["vehicles"] if row["asset"] != "YP-D22"]
        left["evidence"] = [row for row in left["evidence"] if row["seq"] != 3]
        validate(left)
        right = draft()
        right["evidence"].append(
            {"seq": 8, "asset": "YP-D22", "check": "制动", "checked": 430, "expires": 520, "status": "pass"})
        plan, _ = plan_for(left, right)
        crosses = [conflict for conflict in plan["conflicts"] if conflict["kind"] == "cross"]
        self.assertEqual(len(crosses), 1)
        self.assertIn("撤下车辆 YP-D22", crosses[0]["summary"])
        dropped = assemble(BASE, plan, {crosses[0]["key"]: "drop"})
        validate(dropped)
        self.assertNotIn("YP-D22", [row["asset"] for row in dropped["vehicles"]])
        self.assertNotIn(8, [row["seq"] for row in dropped["evidence"]])
        kept = assemble(BASE, plan, {crosses[0]["key"]: "keep"})
        validate(kept)
        self.assertIn("YP-D22", [row["asset"] for row in kept["vehicles"]])
        self.assertIn(8, [row["seq"] for row in kept["evidence"]])

    def test_unrelated_receipt_addition_is_auto(self):
        left, right = draft(), draft()
        left["evidence"][0]["expires"] = 575
        right["evidence"].append(
            {"seq": 9, "asset": "YP-T13", "check": "制动", "checked": 455, "expires": 590, "status": "pass"})
        plan, _ = plan_for(left, right)
        self.assertEqual(plan["conflicts"], [])
        final = assemble(BASE, plan, {})
        validate(final)
        self.assertIn(9, [row["seq"] for row in final["evidence"]])
        self.assertEqual(next(row for row in final["evidence"] if row["seq"] == 1)["expires"], 575)


class RebaseTest(unittest.TestCase):
    def setUp(self):
        left, right = draft(), draft()
        left["evidence"][0]["expires"] = 575  # 甲组改回执 1
        right["evidence"][0]["expires"] = 580  # 乙组改回执 1 → 记录冲突
        right["vehicles"].append({"asset": "YP-T14", "category": "电动"})  # 乙组新增车辆 → 自动
        self.left, self.right = left, right
        self.plan, self.intents = plan_for(left, right)
        self.assertEqual(len(self.plan["conflicts"]), 1)

    def test_unaffected_decisions_survive_rebase(self):
        conflict_key = self.plan["conflicts"][0]["key"]
        # 现用资料的改动不涉及冲突记录：回执 3 调整
        live = draft()
        live["evidence"][2]["expires"] = 490
        new_plan = build_plan(live, self.intents, LABELS)
        changed = changed_keys(BASE, live)
        self.assertIn(("evidence", "3"), changed)
        keep, drop = decision_survivors(self.plan, new_plan, changed)
        self.assertEqual(keep, [conflict_key])
        self.assertEqual(drop, [])

    def test_affected_decisions_must_be_reconfirmed(self):
        conflict_key = self.plan["conflicts"][0]["key"]
        # 现用资料的改动正落在冲突记录回执 1 上
        live = draft()
        live["evidence"][0]["expires"] = 571
        new_plan = build_plan(live, self.intents, LABELS)
        changed = changed_keys(BASE, live)
        keep, drop = decision_survivors(self.plan, new_plan, changed)
        self.assertEqual(keep, [])
        self.assertEqual(drop, [conflict_key])
        # 冲突仍在（两组意图未变），核定需重新确认
        self.assertEqual(len(new_plan["conflicts"]), 1)

    def test_rebase_keeps_intents_against_new_base(self):
        # 另一场合入先把 YP-D22 撤下，本批次重算后仍保留两组各自意图
        live = draft()
        live["vehicles"].pop(2)
        live["evidence"] = [row for row in live["evidence"] if row["seq"] != 3]
        live["requirements"] = [row for row in live["requirements"] if row["category"] != "柴油"]
        new_plan = build_plan(live, self.intents, LABELS)
        conflict = new_plan["conflicts"][0]
        final = assemble(live, new_plan, {conflict["key"]: "left"})
        validate(final)
        self.assertEqual(next(row for row in final["evidence"] if row["seq"] == 1)["expires"], 575)
        self.assertIn({"asset": "YP-T14", "category": "电动"}, final["vehicles"])
        self.assertNotIn("YP-D22", [row["asset"] for row in final["vehicles"]])


class IntentTest(unittest.TestCase):
    def test_extract_intents_marks_links_for_new_receipts(self):
        left = draft()
        left["evidence"].append(
            {"seq": 5, "asset": "YP-T13", "check": "牵引销", "checked": 461, "expires": 551, "status": "fail"})
        intents = extract_intents(BASE, left)
        change = intents["evidence"]["5"]
        self.assertEqual(change["action"], "set")
        self.assertEqual(change["links"]["vehicle"], "YP-T13")
        self.assertEqual(change["links"]["requirement"], ["电动", "牵引销"])

    def test_changed_keys_detects_only_touched_records(self):
        live = draft()
        live["evidence"][1]["status"] = "fail"
        live["vehicles"].append({"asset": "YP-T15", "category": "电动"})
        changed = changed_keys(BASE, live)
        self.assertEqual(changed, {("evidence", "2"), ("vehicles", '"YP-T15"')})


if __name__ == "__main__":
    unittest.main()
