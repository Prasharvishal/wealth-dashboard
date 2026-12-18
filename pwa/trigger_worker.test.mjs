import test from "node:test";
import assert from "node:assert/strict";
import {checkAndDispatch} from "./trigger_worker.mjs";
test("dispatch only the Vault workflow on main, skipping active and recent jobs", async()=>{
  const original=global.fetch, now=Date.parse("2027-01-01T00:00:00Z");
  const env={GITHUB_DISPATCH_TOKEN:"synthetic"};
  let runs=[], calls=[];
  global.fetch=async(url,options)=>{
    calls.push({url,options});
    assert.equal(options.headers.authorization,"Bearer synthetic");
    if(url.includes("/runs?"))return Response.json({workflow_runs:runs});
    assert.equal(options.method,"POST");
    assert.deepEqual(JSON.parse(options.body),{ref:"main"});
    return new Response(null,{status:204});
  };
  try{
    runs=[{status:"in_progress"}];assert.equal(await checkAndDispatch(env,now),"already running");
    runs=[{status:"completed",conclusion:"success",updated_at:"2026-12-31T23:58:00Z"}];
    assert.equal(await checkAndDispatch(env,now),"recently completed");
    runs=[{status:"completed",conclusion:"success",updated_at:"2026-12-31T23:50:00Z"}];
    assert.equal(await checkAndDispatch(env,now),"dispatched");
    assert.equal(calls.filter(c=>c.options.method==="POST").length,1);
  }finally{global.fetch=original;}
});
