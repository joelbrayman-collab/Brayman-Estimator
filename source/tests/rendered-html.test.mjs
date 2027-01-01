import assert from "node:assert/strict";
import test from "node:test";

test("renders the Website's production metadata", async () => {
  let html;
  if (process.env.STATIC_EXPORT === "1") {
    const { readFile } = await import("node:fs/promises");
    html = await readFile(new URL("../out/index.html", import.meta.url), "utf8");
  } else {
  const workerUrl = new URL("../dist/server/index.js", import.meta.url);
  workerUrl.searchParams.set("test", `${process.pid}-${Date.now()}`);
  const { default: worker } = await import(workerUrl.href);

  const response = await worker.fetch(
    new Request("http://localhost/", {
      headers: { accept: "text/html" },
    }),
    {
      ASSETS: {
        fetch: async () => new Response("Not found", { status: 404 }),
      },
    },
    {
      waitUntil() {},
      passThroughOnException() {},
    },
  );

  assert.equal(response.status, 200);
  assert.match(
    response.headers.get("content-type") ?? "",
    /^text\/html\b/i,
  );
  html = await response.text();
  }
  assert.match(
    html,
    /<title>CalibraytAI V2 \| Construction and service management<\/title>/,
  );
  assert.match(
    html,
    /<meta(?=[^>]*\bname=["']description["'])(?=[^>]*\bcontent=["']Manage service calls, Quick Quotes and construction projects\. Track crew time, supplier orders, invoices and projected profit with CalibraytAI V2\.["'])[^>]*>/i,
  );
  assert.match(html, /<link(?=[^>]*\brel=["']icon["'])(?=[^>]*\bhref=["']\/favicon\.svg["'])[^>]*>/i);
  assert.doesNotMatch(html, /\bname=["']codex-preview["']/i);
});
