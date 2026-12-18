import test from "node:test";
import assert from "node:assert/strict";
import { trustedClaims, authorized, handle } from "./worker_relay.mjs";
const seconds=()=>Math.floor(Date.now()/1000);
const claims={
  iss:"https://token.actions.githubusercontent.com",aud:"mavi-vault-telegram-worker",
  repository_id:"1264336473",repository_owner_id:"292226449",
  repository:"Prasharvishal/wealth-dashboard",workflow_ref:"Prasharvishal/wealth-dashboard/.github/workflows/vault-worker.yml@refs/heads/main",
  ref:"refs/heads/main",runner_environment:"github-hosted",event_name:"schedule",
  nbf:seconds()-1,iat:seconds()-1,exp:seconds()+300,
};
test("exact repo, workflow, branch, event, and time",()=>{
  assert.equal(trustedClaims(claims,seconds()),true);
  for(const patch of [{repository_id:"1"},{repository_owner_id:"1"},{ref:"refs/heads/evil"},{event_name:"pull_request"},{exp:seconds()-5},{workflow_ref:"another"},{aud:"other"},{runner_environment:"self-hosted"}])
    assert.equal(trustedClaims({...claims,...patch},seconds()),false);
});
test("signed identity required and database credential never returned",async()=>{
  const key=await crypto.subtle.generateKey({name:"RSASSA-PKCS1-v1_5",modulusLength:2048,publicExponent:new Uint8Array([1,0,1]),hash:"SHA-256"},true,["sign","verify"]);
  const pub=await crypto.subtle.exportKey("jwk",key.publicKey); pub.kid="test-key";pub.alg="RS256";
  const oldFetch=global.fetch;let forwarded=false;
  global.fetch=async(url,options)=>{
    if(url.includes("token.actions.githubusercontent.com"))return Response.json({keys:[pub]});
    assert.equal(url,"https://synthetic-db.example/v1/execute");
    assert.equal(options.headers.authorization,"Bearer synthetic-test-token");
    forwarded=true;return Response.json({result:"synthetic"});
  };
  try {
    const encode=o=>Buffer.from(JSON.stringify(o)).toString("base64url");
    const prefix=encode({alg:"RS256",kid:pub.kid})+"."+encode(claims);
    const sig=await crypto.subtle.sign("RSASSA-PKCS1-v1_5",key.privateKey,new TextEncoder().encode(prefix));
    const token=prefix+"."+Buffer.from(sig).toString("base64url");
    assert.equal(await authorized(token),true);
    assert.equal(await authorized(prefix+"."+Buffer.from("bad signature").toString("base64url")),false);
    const env={TURSO_AUTH_TOKEN:"synthetic-test-token",TURSO_DATABASE_URL:"libsql://synthetic-db.example"};
    const auth={authorization:"Bearer "+token};
    assert.equal((await handle(new Request("https://relay.example/derived-key"),env)).status,401);
    const derived=await handle(new Request("https://relay.example/derived-key",{headers:auth}),env);
    assert.equal(derived.status,200);assert.equal((await derived.json()).key.length,44);
    const response=await handle(new Request("https://relay.example/v1/execute",{method:"POST",headers:auth,body:'{}'}),env);
    assert.equal(response.status,200);assert.equal(forwarded,true);assert.equal((await response.json()).result,"synthetic");
    assert.equal((await handle(new Request("https://relay.example/other",{headers:auth}),env)).status,404);
  } finally {global.fetch=oldFetch}
});
