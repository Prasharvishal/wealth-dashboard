/* Installable entry point for the existing Vault workspace.
   The embedded workspace stays on its original authenticated origin.
   The gateway neither receives nor caches household credentials or records. */
import { assets } from "./pwa_assets.mjs";

const WORKSPACE = "https://wealth-dashboard-vaygxsykpvsiub33tnsysq.streamlit.app/";
const PREFIX = "/__mavi_pwa/";
const PAGE = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#0a121c">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="robots" content="noindex,nofollow">
<title>MAVI Vault 2.0</title>
<link rel="manifest" href="/__mavi_pwa/manifest.webmanifest">
<link rel="apple-touch-icon" href="/__mavi_pwa/icon-192.png">
<link rel="icon" type="image/png" href="/__mavi_pwa/icon-192.png">
<link rel="stylesheet" href="/__mavi_pwa/install.css">
<script defer src="/__mavi_pwa/install.js"></script>
<style>
html,body{height:100%;margin:0;background:#090f19;color:#dcecf6;font-family:system-ui,sans-serif}
body{display:flex;flex-direction:column;min-height:100dvh}
main{flex:1;min-height:0;display:flex}
iframe{border:0;width:100%;height:100%;flex:1;min-height:0;background:#090f19}
footer{display:flex;justify-content:center;align-items:center;min-height:26px;padding:3px 12px calc(3px + env(safe-area-inset-bottom));font-size:12px;background:#101a29;border-top:1px solid #25384b}
footer a{color:#93c6ce;text-decoration:none}
footer a:focus-visible{outline:2px solid #62e4cd}
</style>
</head>
<body>
<main><iframe src="${WORKSPACE}?embed=true" title="Private household Vault" allow="clipboard-write; fullscreen" referrerpolicy="strict-origin-when-cross-origin"></iframe></main>
<footer><a href="${WORKSPACE}" target="_blank" rel="noopener">Open workspace directly ↗</a></footer>
</body></html>`;

function publicAsset(path) {
  const asset = assets[path.slice(PREFIX.length)];
  if (!asset) return new Response("Not found", {status:404});
  const headers={"content-type":asset.type,"cache-control":"no-cache","x-content-type-options":"nosniff"};
  if (path.endsWith("/sw.js")) headers["service-worker-allowed"]="/";
  const body=asset.binary?Uint8Array.from(atob(asset.body),c=>c.charCodeAt(0)):asset.body;
  return new Response(body,{headers});
}

export default {
  async fetch(request) {
    const url=new URL(request.url);
    if (!["GET","HEAD"].includes(request.method)) return new Response("Method not allowed",{status:405});
    if (url.pathname.startsWith(PREFIX)) return publicAsset(url.pathname);
    if (url.pathname!=="/") return new Response("Not found",{status:404});
    return new Response(PAGE,{headers:{
      "content-type":"text/html; charset=utf-8","cache-control":"no-store",
      "x-content-type-options":"nosniff","referrer-policy":"strict-origin-when-cross-origin",
      "content-security-policy":"default-src 'self'; frame-src "+new URL(WORKSPACE).origin+"; style-src 'self' 'unsafe-inline'; img-src 'self'; script-src 'self'; worker-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    }});
  }
};
