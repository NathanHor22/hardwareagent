// Open Sunday's 3D guides the way chat apps do and fail on any page error, console error or network request.
// Mode "app": Claude and ChatGPT show the MCP App shell in a sandboxed frame with a strict CSP.
// Mode "file": hosts without MCP Apps (T3, the terminal) show the returned guide file.
import {spawn} from "node:child_process";
import {mkdtempSync, readFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join, dirname} from "node:path";
import {fileURLToPath, pathToFileURL} from "node:url";
import {chromium} from "playwright";

const root = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const builds = JSON.parse(readFileSync(join(root, "tests", "browser", "builds.json"), "utf8"));
const cases = [...builds.map((spec, i) => ({name: spec.title, args: {action: "concept", project: `check-${i + 1}`, spec}})),
               {name: "sample", args: {action: "sample"}}];
const python = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
const problems = [];

function server(apps) {
  const state = mkdtempSync(join(tmpdir(), "sunday-host-"));
  const child = spawn(python, [join(root, "scripts", "mcp_server.py")], {stdio: ["pipe", "pipe", "inherit"],
    env: {...process.env, HARDWARE_AGENT_STATE: state, HARDWARE_AGENT_CAMERA_ENABLED: "0"}});
  const waiting = new Map();
  let buffer = "", id = 0;
  child.stdout.on("data", data => {
    buffer += data;
    for (let i; (i = buffer.indexOf("\n")) >= 0;) {
      const line = buffer.slice(0, i).trim();
      buffer = buffer.slice(i + 1);
      if (!line) continue;
      const message = JSON.parse(line);
      waiting.get(message.id)?.(message);
      waiting.delete(message.id);
    }
  });
  const rpc = (method, params) => new Promise((resolve, reject) => {
    const n = ++id, timer = setTimeout(() => reject(new Error(`${method} timed out`)), 60000);
    waiting.set(n, m => { clearTimeout(timer); resolve(m); });
    child.stdin.write(JSON.stringify({jsonrpc: "2.0", id: n, method, params}) + "\n");
  });
  const start = async () => {
    const extensions = apps ? {"io.modelcontextprotocol/ui": {mimeTypes: ["text/html;profile=mcp-app"]}} : {};
    await rpc("initialize", {protocolVersion: "2025-11-25", capabilities: {extensions}, clientInfo: {name: "host-check", version: "1"}});
    child.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n');
  };
  return {rpc, start, stop: () => child.kill()};
}

function watch(page, where) {
  page.on("pageerror", e => problems.push(`${where}: page error: ${e.message}`));
  page.on("console", m => { if (m.type() === "error") problems.push(`${where}: console error: ${m.text().slice(0, 300)}`); });
}

async function stepThrough(frame, where) {
  let pages = 1;
  for (; pages < 80; pages++) {
    const moved = await frame.evaluate(() => {
      const next = document.getElementById("next");
      if (!next || next.disabled) return false;
      next.click();
      return true;
    });
    if (!moved) break;
    await frame.waitForTimeout(400);
  }
  if (pages < 2) problems.push(`${where}: the guide has no step to move to`);
  return pages;
}

const csp = `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; ` +
            `style-src 'unsafe-inline'; img-src data: blob:; connect-src 'none'">`;

async function appMode(browser) {
  const host = server(true);
  await host.start();
  const tools = (await host.rpc("tools/list", {})).result.tools;
  const uri = tools.find(t => t.name === "show_steps")._meta.ui.resourceUri;
  const shell = (await host.rpc("resources/read", {uri})).result.contents[0].text.replace("<head>", "<head>" + csp);
  for (const c of cases) {
    const where = `app / ${c.name}`;
    const result = (await host.rpc("tools/call", {name: "show_steps", arguments: c.args})).result;
    if (result.isError) { problems.push(`${where}: show_steps failed: ${JSON.stringify(result.content).slice(0, 300)}`); continue; }
    if (/\.html/.test(JSON.stringify(result))) problems.push(`${where}: the result names a file path an app host cannot open`);
    const page = await browser.newPage({viewport: {width: 800, height: 700}});
    watch(page, where);
    await page.route("**/*", route => route.request().url() === "http://host.test/"
      ? route.fulfill({contentType: "text/html", body: '<body style="margin:0"><iframe id="f" sandbox="allow-scripts" style="width:780px;height:600px;border:0"></iframe>'})
      : (problems.push(`${where}: network request ${route.request().url().slice(0, 120)}`), route.abort()));
    await page.exposeFunction("callServer", (name, args) => host.rpc("tools/call", {name, arguments: args}).then(m => m.result));
    await page.goto("http://host.test/");
    await page.evaluate(({html, toolResult}) => {
      const frame = document.getElementById("f");
      const send = message => frame.contentWindow.postMessage({jsonrpc: "2.0", ...message}, "*");
      addEventListener("message", async ({data: m}) => {
        if (m.method === "ui/initialize")
          send({id: m.id, result: {protocolVersion: "2026-01-26", hostInfo: {name: "host-check", version: "1"}, hostCapabilities: {serverTools: {}}, hostContext: {}}});
        else if (m.method === "ui/notifications/initialized") send({method: "ui/notifications/tool-result", params: toolResult});
        else if (m.method === "tools/call") send({id: m.id, result: await window.callServer(m.params.name, m.params.arguments)});
      });
      frame.srcdoc = html;
    }, {html: shell, toolResult: result});
    const frame = await (await page.waitForSelector("#f")).contentFrame();
    try {
      await frame.waitForSelector("#next", {timeout: 30000});
      await frame.waitForTimeout(1500);
      console.log(`${where}: ${await stepThrough(frame, where)} pages`);
    } catch (e) {
      problems.push(`${where}: the 3D guide did not appear (${e.message.split("\n")[0]})`);
    }
    await page.close();
  }
  host.stop();
}

async function fileMode(browser) {
  const host = server(false);
  await host.start();
  for (const c of cases) {
    const where = `file / ${c.name}`;
    const result = (await host.rpc("tools/call", {name: "show_steps", arguments: c.args})).result;
    const text = result.content?.find(x => x.type === "text")?.text || "";
    const path = result.isError ? null : JSON.parse(text).path;
    if (!path) { problems.push(`${where}: show_steps failed: ${text.slice(0, 300)}`); continue; }
    const page = await browser.newPage({viewport: {width: 800, height: 700}});
    watch(page, where);
    await page.route("**/*", route => route.request().url().startsWith("file:")
      ? route.continue() : (problems.push(`${where}: network request ${route.request().url().slice(0, 120)}`), route.abort()));
    await page.goto(pathToFileURL(path).href);
    await page.waitForSelector("#next", {timeout: 30000}).catch(() => problems.push(`${where}: the 3D guide did not appear`));
    await page.waitForTimeout(1500);
    console.log(`${where}: ${await stepThrough(page.mainFrame(), where)} pages`);
    await page.close();
  }
  host.stop();
}

const browser = await chromium.launch({args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]});
try {
  await appMode(browser);
  await fileMode(browser);
} finally {
  await browser.close();
}
if (problems.length) {
  console.error(`\n${problems.length} problem(s):\n` + problems.map(p => `- ${p}`).join("\n"));
  process.exit(1);
}
console.log(`\nAll ${cases.length} guides opened in both modes with no errors.`);
