import { request } from "./http.js";

export const api = {
  config: () => request("/workbench"),
  login: data => request("/auth/login", {method: "POST", data}),
  cases: () => request("/cases"),
  createCase: data => request("/cases", {method: "POST", data}),
  caseMerges: id => request(`/cases/${id}/merges`),
  openMerge: (id, data) => request(`/cases/${id}/merges`, {method: "POST", data}),
  merge: id => request(`/merges/${id}`),
  decideMerge: (id, data) => request(`/merges/${id}/decisions`, {method: "POST", data}),
  rebaseMerge: id => request(`/merges/${id}/rebase`, {method: "POST"}),
  applyMerge: id => request(`/merges/${id}/apply`, {method: "POST"}),
  cancelMerge: id => request(`/merges/${id}/cancel`, {method: "POST"}),
  runs: () => request("/runs"),
  run: (id, signal) => request(`/runs/${id}`, {signal}),
  enqueue: (id, data) => request(`/cases/${id}/runs`, {method: "POST", data}),
  review: id => request(`/runs/${id}/review`),
  submitReview: (id, data) => request(`/runs/${id}/review`, {method: "POST", data}),
  export: id => request(`/runs/${id}/export`, {raw: true}),
  audit: () => request("/audit", {signal: AbortSignal.timeout(5000)}),
};
