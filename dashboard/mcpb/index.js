#!/usr/bin/env node
"use strict";
// FermentiMcFermentiFace - Claude Desktop extension.
// Passes the MCP messages between Claude (stdio, one JSON message per line)
// and the dashboard's /mcp endpoint, where the tools are. Node only, no
// packages (Claude Desktop brings Node). Settings from the extension dialog:
// FERMENTER_URL (dashboard address), FERMENTER_TOKEN (API token).

const http = require("http");
const https = require("https");
const readline = require("readline");

const BASE = (process.env.FERMENTER_URL || "http://localhost:8080").trim().replace(/\/+$/, "");
const TOKEN = (process.env.FERMENTER_TOKEN || "").trim();
const TIMEOUT = 60000;
let protocol = null;                       // MCP-Protocol-Version, once negotiated

function post(body) {
  return new Promise((resolve, reject) => {
    let url;
    try { url = new URL(BASE + "/mcp"); }
    catch (e) { reject(new Error(`"${BASE}" is not an address like http://192.168.1.20:8080`)); return; }
    const headers = { "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                      "Content-Length": Buffer.byteLength(body) };
    if (TOKEN) headers.Authorization = "Bearer " + TOKEN;
    if (protocol) headers["MCP-Protocol-Version"] = protocol;
    const req = (url.protocol === "https:" ? https : http).request(url, { method: "POST", headers, timeout: TIMEOUT }, res => {
      let data = "";
      res.setEncoding("utf8");
      res.on("data", c => { data += c; });
      res.on("end", () => resolve({ status: res.statusCode, type: res.headers["content-type"] || "", data }));
    });
    req.on("timeout", () => req.destroy(new Error(`no answer within ${TIMEOUT / 1000} s`)));
    req.on("error", reject);
    req.end(body);
  });
}

function send(msg) {
  process.stdout.write(JSON.stringify(msg) + "\n");
}

// A request (method + id) gets an error answer; notifications and responses nothing.
function fail(msg, text) {
  for (const m of Array.isArray(msg) ? msg : [msg]) {
    if (m && m.method && m.id !== undefined) send({ jsonrpc: "2.0", id: m.id, error: { code: -32000, message: text } });
  }
}

async function forward(line) {
  let msg;
  try { msg = JSON.parse(line); }
  catch (e) { send({ jsonrpc: "2.0", id: null, error: { code: -32700, message: "parse error" } }); return; }
  let res;
  try { res = await post(line); }
  catch (e) { fail(msg, `FermentiMcFermentiFace dashboard not reachable at ${BASE}: ${e.message}`); return; }
  if (res.status === 202) return;
  if (res.status >= 400) {
    let err = "";
    try { err = JSON.parse(res.data).error || ""; } catch (e) { /* not JSON */ }
    if (typeof err !== "string") err = err.message || "";
    const hint = res.status === 401 ? " - check the API token in the extension settings" : "";
    fail(msg, `dashboard: ${err || "HTTP " + res.status}${hint}`);
    return;
  }
  const parts = res.type.includes("text/event-stream")
    ? res.data.split(/\r?\n/).filter(l => l.startsWith("data:")).map(l => l.slice(5).trim())
    : [res.data.trim()];
  for (const p of parts) {
    if (!p) continue;
    let r;
    try { r = JSON.parse(p); } catch (e) { continue; }
    if (r && r.result && r.result.protocolVersion) protocol = r.result.protocolVersion;
    send(r);
  }
}

process.stderr.write(`FermentiMcFermentiFace extension: dashboard ${BASE}${TOKEN ? "" : " (no token)"}\n`);
let chain = Promise.resolve();             // one message after the other, in order
readline.createInterface({ input: process.stdin, terminal: false })
  .on("line", line => { if (line.trim()) chain = chain.then(() => forward(line)); })
  .on("close", () => { chain.then(() => process.exit(0)); });
