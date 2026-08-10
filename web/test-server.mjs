import { readFileSync, readdirSync } from "node:fs";
import { createServer } from "node:http";
import { extname, resolve } from "node:path";

const PORT = 4173;
const HOST = "127.0.0.1";
const CSRF_PLACEHOLDER = "__EQUITY_RISK_CSRF_TOKEN__";
const CSRF_TOKEN = "browser-test-csrf-token-0000000000000001";
const distRoot = resolve(process.cwd(), "web/dist");
const indexTemplate = readFileSync(resolve(distRoot, "index.html"), "utf8");
if (indexTemplate.split(CSRF_PLACEHOLDER).length !== 2) {
  throw new Error("browser-test dashboard bootstrap is invalid");
}
const index = Buffer.from(indexTemplate.replace(CSRF_PLACEHOLDER, CSRF_TOKEN));
const assets = new Map(
  readdirSync(resolve(distRoot, "assets")).map((name) => [
    `/assets/${name}`,
    readFileSync(resolve(distRoot, "assets", name)),
  ]),
);
const mediaTypes = new Map([
  [".css", "text/css; charset=utf-8"],
  [".js", "text/javascript; charset=utf-8"],
  [".svg", "image/svg+xml"],
  [".woff2", "font/woff2"],
]);
const securityHeaders = {
  "Cache-Control": "no-store",
  "Content-Security-Policy":
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; frame-src 'none'; worker-src 'none'; manifest-src 'self'",
  "Referrer-Policy": "no-referrer",
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
};

createServer((request, response) => {
  const url = new URL(request.url ?? "/", `http://${HOST}:${PORT.toString()}`);
  let body;
  let mediaType;
  if (request.method === "GET" && url.search === "" && url.pathname === "/") {
    body = index;
    mediaType = "text/html; charset=utf-8";
  } else if (request.method === "GET" && url.search === "" && assets.has(url.pathname)) {
    body = assets.get(url.pathname);
    mediaType = mediaTypes.get(extname(url.pathname));
  }
  if (body === undefined || mediaType === undefined) {
    response.writeHead(404, securityHeaders);
    response.end();
    return;
  }
  response.writeHead(200, { ...securityHeaders, "Content-Type": mediaType });
  response.end(body);
}).listen(PORT, HOST);
