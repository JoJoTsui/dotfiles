import assert from "node:assert/strict"
import { spawnSync } from "node:child_process"
import { copyFileSync, linkSync, mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import test from "node:test"
import { fileURLToPath } from "node:url"

const command = fileURLToPath(new URL("../deployment/orca/outbound.mjs", import.meta.url))

function fixture(t, installation = "local") {
  const home = mkdtempSync(join(tmpdir(), "orca lark-"))
  t.after(() => rmSync(home, { recursive: true }))
  const bin = join(home, installation === "local" ? ".local/bin" : "tools")
  mkdirSync(bin, { recursive: true })
  const cli = join(bin, process.platform === "win32" ? "lark-cli.exe" : "lark-cli")
  if (installation !== "missing") {
    if (process.platform === "win32") {
      try { linkSync(process.execPath, cli) } catch { copyFileSync(process.execPath, cli) }
    } else {
      // Pixi's Node resolves libnode relative to its original executable.
      symlinkSync(process.execPath, cli)
    }
  }
  for (const name of ["docs", "im"]) writeFileSync(join(home, name), `
    const fs = require("node:fs")
    fs.appendFileSync("requests", JSON.stringify(process.argv.slice(2)) + "\\n")
    const { response, code } = JSON.parse(fs.readFileSync("case.json"))
    if (code) console.error(JSON.stringify(response))
    else console.log(JSON.stringify(response))
    process.exitCode = code
  `)
  return (args, response, code = 0) => {
    writeFileSync(join(home, "case.json"), JSON.stringify({ response, code }))
    writeFileSync(join(home, "requests"), "")
    const result = spawnSync(process.execPath, [command, ...args], {
      cwd: home, encoding: "utf8", timeout: 12000, windowsHide: true,
      env: { HOME: home, USERPROFILE: home, SystemRoot: process.env.SystemRoot, PATH: bin },
    })
    assert.ifError(result.error)
    assert.equal(result.stderr, "")
    const calls = readFileSync(join(home, "requests"), "utf8").split("\n").filter(Boolean).map(JSON.parse)
    return { value: JSON.parse(result.stdout), code: result.status, calls }
  }
}

test("read a Feishu document as the user, retaining the content and reference map", t => {
  const run = fixture(t)
  const data = { document: { document_id: "demoDoc", content: "检查 🔎", reference_map: { comments: {} } } }
  const doc = "https://example.feishu.cn/docx/demoDoc"
  const result = run(["doc", doc], { ok: true, identity: "user", data, _notice: "device details" })
  assert.equal(result.code, 0)
  assert.deepEqual(result.value, { state: "read", data })
  assert.deepEqual(result.calls, [["+fetch", "--as", "user", "--doc", doc, "--doc-format", "markdown"]])
})

test("reuse a native PATH installation and report missing setup without a fallback identity", t => {
  const data = { messages: [] }
  const pathRead = fixture(t, "path")(["history", "oc_pair"], { ok: true, identity: "user", data })
  assert.equal(pathRead.code, 0)
  assert.deepEqual(pathRead.value, { state: "read", data })
  const missing = fixture(t, "missing")(["history", "oc_pair"], {})
  assert.notEqual(missing.code, 0)
  assert.deepEqual(missing.value, { state: "setup-required" })
  assert.deepEqual(missing.calls, [])
})

test("fetch a bounded history or search for literal text as the signed-in user", t => {
  const run = fixture(t)
  const query = "交付 ' & $(echo x) 🔎"
  const data = { messages: [{ content: query, chat_id: "oc_pair" }], has_more: true, page_token: "next" }
  for (const [args, action, flag] of [
    [["history", "oc_pair"], "+chat-messages-list", "--chat-id"],
    [["search", query], "+messages-search", "--query"],
  ]) {
    const result = run(args, { ok: true, identity: "user", data })
    assert.equal(result.code, 0)
    assert.deepEqual(result.value, { state: "read", data })
    assert.deepEqual(result.calls, [[action, "--as", "user", flag, args[1], "--page-size", "20", "--no-reactions"]])
  }
})

test("invalid targets cannot turn a read into another operation", t => {
  const run = fixture(t)
  for (const args of [["doc"], ["doc", "--help"], ["doc", "https://feishu.cn.example.org/docx/abc"],
    ["history", "other"], ["history", "oc_a,oc_b"], ["search", " "], ["search", "doc", "--as", "bot"]]) {
    const { code, calls, value } = run(args, {})
    assert.notEqual(code, 0)
    assert.deepEqual(calls, [])
    assert.deepEqual(value, { state: "invalid" })
  }
})

test("auth and permission problems give an actionable state without printing service diagnostics", t => {
  const run = fixture(t)
  for (const [type, subtype, expected] of [
    ["config", "not_configured", "setup-required"],
    ["authentication", "token_expired", "login-required"],
    ["authorization", "missing_scope", "permission-required"],
    ["api", "unknown", "unavailable"],
  ]) {
    const failure = { ok: false, error: { type, subtype, hint: "private URL" } }
    const { code, calls, value } = run(["history", "oc_pair"], failure, 3)
    assert.notEqual(code, 0)
    assert.equal(calls.length, 1)
    assert.deepEqual(value, { state: expected })
  }
})

test("no implicit bot access or false success for missing or failed results", t => {
  const run = fixture(t)
  for (const response of [
    { ok: true, identity: "bot", data: { messages: [] } },
    { ok: true, identity: "user", data: { other: "private" } },
    { ok: false, identity: "user", data: { messages: [] } },
  ]) {
    const { code, calls, value } = run(["history", "oc_pair"], response)
    assert.notEqual(code, 0)
    assert.equal(calls.length, 1)
    assert.deepEqual(value, { state: "unavailable" })
  }
})
