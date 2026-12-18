/* Independently schedule the exact Vault GitHub workflow with a repo-scoped
   Actions credential. No financial database or Telegram credential is used. */
const WORKFLOW = "https://api.github.com/repos/Prasharvishal/wealth-dashboard/actions/workflows/vault-worker.yml";
const ACTIVE = new Set(["queued", "in_progress", "requested", "waiting", "pending"]);

export async function checkAndDispatch(env, now = Date.now()) {
  const headers = {
    authorization: "Bearer " + env.GITHUB_DISPATCH_TOKEN,
    accept: "application/vnd.github+json",
    "x-github-api-version": "2022-11-28",
    "user-agent": "MAVI-Vault-cloud-scheduler",
  };
  const recent = await fetch(WORKFLOW + "/runs?branch=main&per_page=3", {headers});
  if (!recent.ok) throw Error("Vault scheduling status unavailable: HTTP " + recent.status);
  const data = await recent.json();
  if (data.workflow_runs.some(run => ACTIVE.has(run.status))) return "already running";
  if (data.workflow_runs.some(run => run.conclusion === "success" && now - Date.parse(run.updated_at) < 240000)) return "recently completed";
  const response = await fetch(WORKFLOW + "/dispatches", {
    method: "POST", headers: {...headers, "content-type": "application/json"},
    body: JSON.stringify({ref:"main"}),
  });
  if (!response.ok) throw Error("Vault dispatch failed: HTTP " + response.status);
  return "dispatched";
}

export default {
  async scheduled(controller, env) { await checkAndDispatch(env, controller.scheduledTime); },
  fetch() { return new Response("Not found", {status:404}); }
};
