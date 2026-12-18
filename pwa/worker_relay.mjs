/* Credential-free GitHub job access to the existing Turso database.
   Only a signed GitHub OIDC token for the exact Vault workflow and main
   branch can obtain a database relay response. No DB token is returned. */
const ISSUER = "https://token.actions.githubusercontent.com";
const AUDIENCE = "mavi-vault-telegram-worker";
const REPOSITORY_ID = "1264336473";
const OWNER_ID = "292226449";
const WORKFLOW = "Prasharvishal/wealth-dashboard/.github/workflows/vault-worker.yml@refs/heads/main";
const events = new Set(["schedule", "workflow_dispatch", "push"]);
const routes = new Set(["/v1/execute", "/v1/batch", "/derived-key"]);
const decoder = new TextDecoder();
const encoder = new TextEncoder();

function b64decode(value) {
  return Uint8Array.from(atob(value.replace(/-/g,"+").replace(/_/g,"/")), c => c.charCodeAt(0));
}
function decodePart(part) { return JSON.parse(decoder.decode(b64decode(part))); }
function base64url(bytes) { return btoa(String.fromCharCode(...bytes)).replace(/\+/g,"-").replace(/\//g,"_"); }
function trustedClaims(claims, now) {
  return claims.iss === ISSUER && claims.aud === AUDIENCE
    && String(claims.repository_id) === REPOSITORY_ID
    && String(claims.repository_owner_id) === OWNER_ID
    && claims.workflow_ref === WORKFLOW && claims.repository === "Prasharvishal/wealth-dashboard"
    && claims.ref === "refs/heads/main" && claims.runner_environment === "github-hosted"
    && events.has(claims.event_name) && Number.isFinite(claims.exp) && claims.exp > now
    && Number.isFinite(claims.nbf) && claims.nbf <= now + 30
    && Number.isFinite(claims.iat) && claims.iat <= now + 30 && claims.iat >= now - 600;
}

let keyCache = {expires:0,keys:[]};
async function findKey(kid) {
  if (keyCache.expires > Date.now()) {
    const key = keyCache.keys.find(x => x.kid === kid);
    if (key) return key;
  }
  const response = await fetch(ISSUER + "/.well-known/jwks");
  if (!response.ok) throw Error("identity unavailable");
  const data = await response.json();
  keyCache = {expires:Date.now()+3600000,keys:data.keys};
  return keyCache.keys.find(k => k.kid === kid && k.kty === "RSA");
}

async function authorized(token) {
  if (!token || token.length > 12000) return false;
  try {
    const parts = token.split(".");
    if (parts.length !== 3) return false;
    const header = decodePart(parts[0]);
    const claims = decodePart(parts[1]);
    if (header.alg !== "RS256" || typeof header.kid !== "string") return false;
    if (!trustedClaims(claims,Math.floor(Date.now()/1000))) return false;
    const publicKey = await findKey(header.kid);
    if (!publicKey) return false;
    const key = await crypto.subtle.importKey("jwk",publicKey,
      {name:"RSASSA-PKCS1-v1_5",hash:"SHA-256"},false,["verify"]);
    return await crypto.subtle.verify("RSASSA-PKCS1-v1_5",key,b64decode(parts[2]),encoder.encode(parts[0]+"."+parts[1]));
  } catch {return false;}
}

const json = (data,status=200) => new Response(JSON.stringify(data),{status,headers:{"content-type":"application/json","cache-control":"no-store","x-content-type-options":"nosniff"}});
async function derivedKey(env) {
  const key = await crypto.subtle.importKey("raw",encoder.encode(env.MAVI_VAULT_AGENT_KEY || env.TURSO_AUTH_TOKEN),{name:"HMAC",hash:"SHA-256"},false,["sign"]);
  const bytes = await crypto.subtle.sign("HMAC",key,encoder.encode("MAVI Vault telegram encryption v1"));
  return base64url(new Uint8Array(bytes));
}
async function handle(request,env) {
  const path = new URL(request.url).pathname;
  if (!routes.has(path)) return json({error:"not found"},404);
  const auth = request.headers.get("authorization") || "";
  if (!auth.startsWith("Bearer ") || !await authorized(auth.slice(7))) return json({error:"unauthorized"},401);
  if (path === "/derived-key" && request.method === "GET") return json({key:await derivedKey(env)});
  if (request.method !== "POST" || path === "/derived-key") return json({error:"method"},405);
  if (Number(request.headers.get("content-length") || 0) > 5*1024*1024) return json({error:"too large"},413);
  const body = await request.arrayBuffer();
  if (body.byteLength > 5*1024*1024) return json({error:"too large"},413);
  const url = env.TURSO_DATABASE_URL.replace(/^libsql:\/\//,"https://").replace(/\/$/,"");
  try {
    const result = await fetch(url+path,{method:"POST",headers:{"authorization":"Bearer "+env.TURSO_AUTH_TOKEN,"content-type":"application/json"},body,redirect:"manual"});
    return new Response(result.body,{status:result.status,headers:{"content-type":"application/json","cache-control":"no-store"}});
  } catch {return json({error:"database unavailable"},503);}
}
export { trustedClaims, authorized, handle };
export default {fetch:handle};
