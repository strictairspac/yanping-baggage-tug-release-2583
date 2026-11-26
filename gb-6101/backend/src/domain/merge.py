"""两份改动稿三方合入现用资料的方案计算。

两个班组从同一份检证资料各改一份（改动稿），合入时：

- 互不冲突的改动全部自动保留；
- 同一条记录改出两种内容时形成记录冲突，由复核员核定；
- 一份撤下必检项目（或车辆）而另一份新增相关回执时形成交叉冲突，也须先核对；
- 核对期间现用资料另有改动时，以新的现用资料为基准重算方案，
  内容未受影响的冲突保留原核定，受影响的冲突需重新确认。

方案（plan）只含 JSON 原生类型，可直接入库。记录主键：车辆取编号，
必检项目取（车型, 项目），回执取序号；主键在方案内一律使用 freeze 后的字符串。
"""

import json

COLLECTIONS = ("vehicles", "requirements", "evidence")
COLLECTION_LABELS = {"vehicles": "车辆", "requirements": "必检项目", "evidence": "检测回执"}
SIDE_NAMES = {"left": "甲组", "right": "乙组"}


def _canon(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def freeze(key):
    """主键的稳定字符串形式，用于方案与冲突标识。"""
    return json.dumps(key, ensure_ascii=False, separators=(",", ":"))


def thaw_key(collection, frozen):
    key = json.loads(frozen)
    if collection == "requirements":
        return (key[0], key[1])
    return key


def key_label(collection, frozen):
    key = thaw_key(collection, frozen)
    if collection == "requirements":
        return f"{key[0]}/{key[1]}"
    if collection == "evidence":
        return f"序号 {key}"
    return key


def _index(payload):
    return {
        "vehicles": {row["asset"]: row for row in payload.get("vehicles", [])},
        "requirements": {(row["category"], row["check"]): row for row in payload.get("requirements", [])},
        "evidence": {row["seq"]: row for row in payload.get("evidence", [])},
    }


def extract_intents(base, draft):
    """改动稿相对基准资料的逐条改动（set/delete），回执改动附带关联信息。"""
    base_idx, draft_idx = _index(base), _index(draft)
    intents = {}
    for collection in COLLECTIONS:
        changes = {}
        for key, row in draft_idx[collection].items():
            if key not in base_idx[collection] or _canon(base_idx[collection][key]) != _canon(row):
                change = {"action": "set", "value": row}
                if collection == "evidence":
                    change["links"] = {
                        "vehicle": row["asset"],
                        "requirement": [draft_idx["vehicles"][row["asset"]]["category"], row["check"]],
                    }
                changes[freeze(key)] = change
        for key in base_idx[collection]:
            if key not in draft_idx[collection]:
                changes[freeze(key)] = {"action": "delete"}
        intents[collection] = changes
    return intents


class _Components:
    """并查集：把撤下的必检项目/车辆与相关的新增回执连成同一核对单元。"""

    def __init__(self):
        self.parent = {}

    def find(self, node):
        self.parent.setdefault(node, node)
        root = node
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[node] != root:
            self.parent[node], node = root, self.parent[node]
        return root

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            # 固定挂接方向，保证结果可复现。
            if str(ra) <= str(rb):
                self.parent[rb] = ra
            else:
                self.parent[ra] = rb

    def linked(self, node):
        return node in self.parent


def _side_names(sides):
    return "、".join(SIDE_NAMES[side] for side in ("left", "right") if side in sides)


def _record_option(collection, frozen, side, change, base_idx, labels):
    if change["action"] == "delete":
        detail = "撤下该条"
        effects = [{"collection": collection, "key": frozen, "action": "delete"}]
    else:
        verb = "新增" if thaw_key(collection, frozen) not in base_idx[collection] else "修改为"
        detail = f"{verb}：{_canon(change['value'])}"
        effects = [{"collection": collection, "key": frozen, "action": "set", "value": change["value"]}]
    return {"id": side, "label": labels[side], "detail": detail, "effects": effects}


def _cross_conflicts(base_idx, intents, labels):
    """撤下必检项目/车辆 × 另一份新增相关回执 的交叉冲突。"""
    left, right = intents["left"], intents["right"]
    deletions = {}  # (collection, frozen) -> 删除方集合
    for side, group in (("left", left), ("right", right)):
        for collection in ("requirements", "vehicles"):
            for frozen, change in group[collection].items():
                if change["action"] == "delete":
                    deletions.setdefault((collection, frozen), set()).add(side)
    additions = {}  # frozen -> (side, change)，仅统计相对基准新增的回执
    for side, group in (("left", left), ("right", right)):
        for frozen, change in group["evidence"].items():
            if change["action"] == "set" and thaw_key("evidence", frozen) not in base_idx["evidence"]:
                additions[frozen] = (side, change)

    components = _Components()
    for frozen, (_side, change) in additions.items():
        evidence_node = ("evidence", frozen)
        for node in (
            ("requirements", freeze(tuple(change["links"]["requirement"]))),
            ("vehicles", freeze(change["links"]["vehicle"])),
        ):
            if node in deletions:
                components.union(evidence_node, node)

    grouped = {}
    for node in deletions:
        grouped.setdefault(components.find(node), {"entities": set(), "receipts": set()})
        grouped[components.find(node)]["entities"].add(node)
    for frozen in additions:
        node = ("evidence", frozen)
        if components.linked(node):
            grouped[components.find(node)]["receipts"].add(node)

    conflicts, subsumed = [], set()
    for group in grouped.values():
        entities = sorted(group["entities"])
        receipts = sorted(group["receipts"], key=lambda node: thaw_key("evidence", node[1]))
        if not entities or not receipts:
            continue
        subsumed |= group["entities"] | group["receipts"]
        keep_effects, drop_effects, entity_labels, involved = [], [], [], set()
        deleters, adders = set(), set()
        for collection, frozen in entities:
            sides = deletions[(collection, frozen)]
            deleters |= sides
            value = None
            for side in ("left", "right"):
                if side not in sides:
                    change = intents[side][collection].get(frozen)
                    value = change["value"] if change and change["action"] == "set" else None
                    break
            if value is None:
                value = base_idx[collection][thaw_key(collection, frozen)]
            keep_effects.append({"collection": collection, "key": frozen, "action": "set", "value": value})
            drop_effects.append({"collection": collection, "key": frozen, "action": "delete"})
            entity_labels.append(f"{COLLECTION_LABELS[collection]} {key_label(collection, frozen)}")
            involved.add((collection, frozen))
        for node in receipts:
            frozen = node[1]
            side, change = additions[frozen]
            adders.add(side)
            keep_effects.append({"collection": "evidence", "key": frozen, "action": "set", "value": change["value"]})
            involved.add(("evidence", frozen))
            involved.add(("vehicles", freeze(change["links"]["vehicle"])))
            involved.add(("requirements", freeze(tuple(change["links"]["requirement"]))))
        entity_text = "、".join(entity_labels)
        seqs = "、".join(str(thaw_key("evidence", node[1])) for node in receipts)
        conflicts.append({
            "key": freeze(["cross", entities[0][0], entities[0][1]]),
            "kind": "cross",
            "summary": (
                f"{_side_names(deleters)}撤下{entity_text}，{_side_names(adders)}新增 "
                f"{len(receipts)} 份相关回执（序号 {seqs}），须核对后定夺"
            ),
            "involved": sorted([list(node) for node in involved]),
            "options": [
                {"id": "keep", "label": f"保留{entity_text}，接收相关回执", "effects": keep_effects},
                {"id": "drop", "label": f"撤下{entity_text}，放弃相关回执", "effects": drop_effects},
            ],
        })
    return conflicts, subsumed


def build_plan(base, intents, labels):
    """以 base 为现用资料，按两份改动意图计算合入方案。

    intents = {"left": extract_intents(...), "right": extract_intents(...)}，
    labels = {"left": "甲组（…）", "right": "乙组（…）"}。
    """
    base_idx = _index(base)
    conflicts, subsumed = _cross_conflicts(base_idx, intents, labels)
    auto = []
    for collection in COLLECTIONS:
        left, right = intents["left"][collection], intents["right"][collection]
        for frozen in sorted(set(left) | set(right)):
            if (collection, frozen) in subsumed:
                continue
            l_change, r_change = left.get(frozen), right.get(frozen)
            if l_change and r_change:
                same = l_change["action"] == r_change["action"] and (
                    l_change["action"] == "delete" or _canon(l_change["value"]) == _canon(r_change["value"])
                )
                if same:
                    _append_auto(auto, base_idx, collection, frozen, l_change, "both")
                else:
                    conflicts.append({
                        "key": freeze(["record", collection, frozen]),
                        "kind": "record",
                        "summary": (
                            f"两个班组对{COLLECTION_LABELS[collection]} {key_label(collection, frozen)}"
                            " 的改动不一致，由复核员核定"
                        ),
                        "involved": [[collection, frozen]],
                        "options": [
                            _record_option(collection, frozen, "left", l_change, base_idx, labels),
                            _record_option(collection, frozen, "right", r_change, base_idx, labels),
                        ],
                    })
            else:
                side, change = ("left", l_change) if l_change else ("right", r_change)
                _append_auto(auto, base_idx, collection, frozen, change, side)
    conflicts.sort(key=lambda conflict: conflict["key"])
    return {"labels": labels, "auto": auto, "conflicts": conflicts}


def _append_auto(auto, base_idx, collection, frozen, change, source):
    key = thaw_key(collection, frozen)
    if change["action"] == "delete":
        if key not in base_idx[collection]:
            return  # 现用资料中已不存在，无需动作
        action, value = "delete", None
    else:
        value = change["value"]
        if key in base_idx[collection] and _canon(base_idx[collection][key]) == _canon(value):
            return  # 与现用资料一致，无需动作
        action = "add" if key not in base_idx[collection] else "set"
    auto.append({
        "collection": collection, "key": frozen, "key_label": key_label(collection, frozen),
        "action": action, "value": value, "source": source,
    })


def assemble(base, plan, decisions):
    """按方案与核定结果生成最终资料；decisions = {冲突标识: 选项 id}。"""
    tables = _index(base)
    order = {collection: list(tables[collection]) for collection in COLLECTIONS}

    def apply_effect(effect):
        collection = effect["collection"]
        key = thaw_key(collection, effect["key"])
        if effect["action"] == "delete":
            tables[collection].pop(key, None)
        else:
            if key not in tables[collection]:
                order[collection].append(key)
            tables[collection][key] = effect["value"]

    for change in plan["auto"]:
        apply_effect({
            "collection": change["collection"], "key": change["key"],
            "action": "delete" if change["action"] == "delete" else "set", "value": change["value"],
        })
    for conflict in plan["conflicts"]:
        choice = decisions[conflict["key"]]
        option = next(item for item in conflict["options"] if item["id"] == choice)
        for effect in option["effects"]:
            apply_effect(effect)
    return {
        "vehicles": [tables["vehicles"][key] for key in order["vehicles"] if key in tables["vehicles"]],
        "requirements": [
            tables["requirements"][key] for key in order["requirements"] if key in tables["requirements"]
        ],
        "evidence": [tables["evidence"][key] for key in sorted(tables["evidence"])],
    }


def changed_keys(old_base, new_base):
    """现用资料两次基准之间受影响的记录（用于判断哪些冲突需重新确认）。"""
    old_idx, new_idx = _index(old_base), _index(new_base)
    changed = set()
    for collection in COLLECTIONS:
        for key in old_idx[collection].keys() | new_idx[collection].keys():
            if _canon(old_idx[collection].get(key)) != _canon(new_idx[collection].get(key)):
                changed.add((collection, freeze(key)))
    return changed


def decision_survivors(old_plan, new_plan, changed):
    """基准变动后仍然有效的核定：冲突仍存在、选项内容一致、且未涉及变动记录。"""
    old_by_key = {conflict["key"]: conflict for conflict in old_plan["conflicts"]}
    keep, drop = [], []
    for conflict in new_plan["conflicts"]:
        old = old_by_key.get(conflict["key"])
        involved = {tuple(node) for node in conflict["involved"]}
        if old:
            involved |= {tuple(node) for node in old["involved"]}
        if old and _canon(old["options"]) == _canon(conflict["options"]) and not (involved & changed):
            keep.append(conflict["key"])
        else:
            drop.append(conflict["key"])
    return keep, drop
