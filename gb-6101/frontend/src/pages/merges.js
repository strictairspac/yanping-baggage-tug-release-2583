import { api } from "../api/workbench.js";
import { errorText, field } from "../components/common/fields.js";
import { empty } from "../components/common/panel.js";
import { table } from "../components/common/table.js";
import { MergeStates } from "../constants/states.js";
import { submit } from "../hooks/submit.js";
import { el } from "../utils/dom.js";
import { time } from "../utils/format.js";

const COLLECTIONS = {vehicles: "车辆", requirements: "必检项目", evidence: "检测回执"};
const ACTIONS = {add: "新增", set: "修改", delete: "撤下"};
const SOURCES = {left: "甲组", right: "乙组", both: "两组相同"};

function badge(status) {
  return el("span", {class: `status merge-${status}`}, MergeStates[status] || status);
}

function optionLine(conflict, option, decided, enabled) {
  return el("label", {class: "merge-option"},
    el("input", {
      type: "radio", name: "choice", value: option.id,
      checked: decided === option.id || null, disabled: enabled ? null : true,
    }),
    el("span", {}, el("strong", {}, option.label), option.detail ? ` · ${option.detail}` : ""));
}

function conflictCard(merge, conflict, user, reload) {
  const decided = merge.decisions[conflict.key];
  const canDecide = user.role === "reviewer" && merge.status === "open" && !merge.stale;
  if (canDecide) {
    const form = el("form", {class: "decide-form"},
      el("p", {}, conflict.summary),
      conflict.options.map(option => optionLine(conflict, option, decided, true)),
      errorText(), el("button", {type: "submit"}, decided ? "重新核定" : "核定此项"));
    submit(form, async values => {
      await api.decideMerge(merge.id, {conflict_key: conflict.key, choice: values.get("choice")});
      await reload();
    });
    return el("div", {class: "conflict-card"}, form);
  }
  return el("div", {class: "conflict-card"},
    el("p", {}, conflict.summary),
    el("ul", {class: "merge-options"}, conflict.options.map(option => el("li", {},
      `${decided === option.id ? "✓ " : ""}${option.label}${option.detail ? ` · ${option.detail}` : ""}`))),
    decided ? null : el("p", {class: "empty"},
      merge.status === "open" ? "待复核员核定。" : "该冲突未核定。"));
}

function mergeDetail(merge, user, reload) {
  const ready = merge.status === "open" && !merge.stale && merge.decided >= merge.conflict_total;
  const blocks = [
    el("div", {class: "merge-head"}, badge(merge.status),
      el("span", {}, `甲组：${merge.left_title}`), el("span", {}, `乙组：${merge.right_title}`),
      el("span", {}, `冲突核定 ${merge.decided}/${merge.conflict_total}`)),
  ];
  if (merge.status === "open" && merge.stale) {
    blocks.push(el("p", {class: "merge-stale"}, "核对期间现用资料又有改动：请同步核对基准，仅受影响的冲突需重新确认。"));
  }
  if (merge.plan.auto.length) {
    blocks.push(el("details", {}, el("summary", {}, `互不冲突的改动 ${merge.plan.auto.length} 项（自动保留）`),
      table(["资料集", "条目", "动作", "来源"], merge.plan.auto.map(change =>
        [COLLECTIONS[change.collection], change.key_label, ACTIONS[change.action], SOURCES[change.source]]),
        "自动保留的改动")));
  }
  if (merge.plan.conflicts.length) {
    blocks.push(el("div", {class: "stack"}, el("h3", {}, "冲突核对"),
      merge.plan.conflicts.map(conflict => conflictCard(merge, conflict, user, reload))));
  }
  if (merge.status === "open") {
    const note = errorText();
    const act = (action, success) => async event => {
      event.target.disabled = true;
      note.textContent = "";
      try {
        await action();
        await success();
      } catch (error) {
        note.textContent = error.message;
        event.target.disabled = false;
      }
    };
    const actions = el("div", {class: "merge-actions"});
    if (user.role === "operator" || user.role === "reviewer") {
      actions.append(el("button", {type: "button", class: "quiet",
        onclick: act(() => api.rebaseMerge(merge.id), reload)}, "同步核对基准"));
    }
    if (user.role === "operator") {
      actions.append(
        el("button", {type: "button", disabled: ready ? null : true,
          onclick: act(() => api.applyMerge(merge.id), () => window.dispatchEvent(new Event("sessionchange")))},
          "切换生效资料"),
        el("button", {type: "button", class: "quiet",
          onclick: act(() => api.cancelMerge(merge.id), reload)}, "撤销合入"));
      if (!ready) {
        blocks.push(el("p", {class: "empty"}, merge.stale
          ? "现用资料已变动，同步核对基准后才能切换。"
          : "尚有冲突未核定，核完才能一次性切换生效资料。"));
      }
    }
    blocks.push(actions, note);
  }
  return el("div", {class: "stack merge-detail"}, blocks);
}

function openForm(caseItem, allCases, reload) {
  const drafts = allCases.filter(item => item.id !== caseItem.id);
  if (!drafts.length) return null;
  const options = drafts.map(item => el("option", {value: item.id}, `${item.code} · ${item.title}`));
  const left = el("select", {name: "left_case_id", required: true}, options);
  const right = el("select", {name: "right_case_id", required: true},
    drafts.map(item => el("option", {value: item.id}, `${item.code} · ${item.title}`)));
  right.value = String((drafts[1] || drafts[0]).id);
  const form = el("form", {class: "merge-open"},
    field("甲组改动稿", left, "从同一份资料改出的复演版本"),
    field("乙组改动稿", right, "与甲组不同的另一份"),
    errorText(), el("button", {type: "submit"}, "发起合入"));
  submit(form, async values => {
    const merge = await api.openMerge(caseItem.id, {
      left_case_id: Number(values.get("left_case_id")),
      right_case_id: Number(values.get("right_case_id")),
    });
    await reload(merge.id);
  });
  return el("details", {class: "merge-new"},
    el("summary", {}, "两个班组各改了一份？发起合入核对"), form);
}

export function mergeBlock(caseItem, allCases, user) {
  const container = el("div", {class: "merge-block"});
  let viewing = null;
  async function render(show) {
    if (show !== undefined) viewing = show;
    try {
      const sessions = await api.caseMerges(caseItem.id);
      const blocks = [];
      if (user.role === "operator") {
        const form = openForm(caseItem, allCases, render);
        if (form) blocks.push(form);
      }
      blocks.push(sessions.length ? table(
        ["编号", "甲组 / 乙组", "状态", "冲突核定", "发起时间", "操作"],
        sessions.map(item => [
          item.code, `${item.left_title} / ${item.right_title}`, badge(item.status),
          `${item.decided}/${item.conflict_total}`, time(item.created_at),
          el("a", {href: "#cases", onclick: event => { event.preventDefault(); render(item.id); }}, "查看"),
        ]), "合入批次") :
        empty("还没有合入批次。两个班组从同一份资料各保存一份复演改动稿后，在此发起合入。"));
      if (viewing) {
        try {
          const merge = await api.merge(viewing);
          blocks.push(el("h3", {}, `合入批次 ${merge.code}`), mergeDetail(merge, user, render));
        } catch {
          viewing = null;
        }
      }
      container.replaceChildren(...blocks);
    } catch (error) {
      container.replaceChildren(el("p", {class: "feedback", role: "alert"}, error.message));
    }
  }
  render();
  return container;
}
