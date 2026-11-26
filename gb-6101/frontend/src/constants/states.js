export const States = Object.freeze({
  queued: "等待执行", done: "已完成", failed: "执行失败",
});

export const MergeStates = Object.freeze({
  open: "核对中", applied: "已生效", cancelled: "已撤销",
});

export const Actions = Object.freeze({
  create_case: "登记资料", enqueue: "提交执行", done: "执行完成", failed: "执行失败", review: "复核签署",
  open_merge: "发起合入", decide_merge: "核定冲突", rebase_merge: "同步核对",
  apply_merge: "切换生效", cancel_merge: "撤销合入",
});
