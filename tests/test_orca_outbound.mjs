import assert from "node:assert/strict"
import { spawnSync } from "node:child_process"
import { createHash } from "node:crypto"
import { copyFileSync, mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { dirname, join } from "node:path"
import test from "node:test"
import { fileURLToPath } from "node:url"

const command = fileURLToPath(new URL("../deployment/orca/outbound.mjs", import.meta.url))
const identity = { name: "Feishu Dispatch", id: "local-id" }
const active = { ...identity, paused: false, linked: ["Feishu · private-link"] }
const local = ["--environment", "local", "--json"]
const queued = '{"ok":true,"result":{"status":"queued","source":"lark","place":"private"}}'

function orca() {
  const { appendFileSync, readFileSync } = require("node:fs")
  const { bots, post } = JSON.parse(readFileSync("orca.json"))
  const args = process.argv.slice(2)
  appendFileSync("calls", JSON.stringify({ args, input: readFileSync(0, "utf8") }) + "\n")
  console.error("private CLI diagnostics")
  console.log(args[0] === "list" ? JSON.stringify({ ok: true, result: { bots } }) : post)
}

function fixture(t) {
  const home = mkdtempSync(join(tmpdir(), "outbound orca-"))
  t.after(() => rmSync(home, { recursive: true }))
  const bot = join(home, ".orca/bots/feishu-dispatch")
  const config = join(bot, ".opencode")
  mkdirSync(config, { recursive: true })
  writeFileSync(join(bot, "bot.json"), JSON.stringify(identity))
  writeFileSync(join(home, "bot"), `(${orca})()`)
  function run(args, input = "", { bots = [active], post = queued } = {}) {
    writeFileSync(join(home, "orca.json"), JSON.stringify({ bots, post }))
    const log = join(home, "calls")
    writeFileSync(log, "")
    const result = spawnSync(process.execPath, [command, ...args], {
      cwd: home, input, encoding: "utf8", windowsHide: true, timeout: 12000,
      env: { HOME: home, USERPROFILE: home, SystemRoot: process.env.SystemRoot, ORCA_CLI_COMMAND: process.execPath },
    })
    assert.ifError(result.error)
    assert.equal(result.stderr, "")
    const calls = readFileSync(log, "utf8").split("\n").filter(Boolean).map(JSON.parse)
    return { output: JSON.parse(result.stdout), code: result.status, calls }
  }
  return { run, home, config }
}

test("Feishu posts literal UTF-8 once to the paired local owner, never as a shell argument", t => {
  const { run } = fixture(t)
  const message = "构建成功 🔎\n'& $(echo hi) %PATH%  "
  const { output, code, calls } = run(["feishu"], message + "\r\n")
  assert.equal(code, 0)
  assert.deepEqual(output, { state: "queued" })
  assert.deepEqual(calls, [
    { args: ["list", ...local], input: "" },
    { args: ["post", "--bot", identity.name, "--to", "owner", "--text-file", "-", ...local], input: message },
  ])
})

test("Feishu refuses missing, ambiguous, paused, replaced and mixed-channel bots", t => {
  const { run } = fixture(t)
  for (const bots of [[], [active, active], [{ ...active, paused: true }], [{ ...active, id: "replacement" }],
    [{ ...active, linked: ["Telegram"] }], [{ ...active, linked: ["Feishu", "Lark"] }]]) {
    const { code, output, calls } = run(["feishu"], "hello", { bots })
    assert.notEqual(code, 0)
    assert.deepEqual(output, { state: "unavailable" })
    assert.deepEqual(calls.map(call => call.args[0]), ["list"])
  }
})

test("an unclear acknowledgment never retries or echoes service details", t => {
  const { run } = fixture(t)
  for (const post of ["private diagnostic", '{"ok":false,"error":"private"}', '{"ok":true,"result":{"sent":false}}',
    queued.replace("queued", "failed"), queued.replace("lark", "telegram")]) {
    const { code, output, calls } = run(["feishu"], "hello", { post })
    assert.notEqual(code, 0)
    assert.deepEqual(output, { state: "unknown" })
    assert.equal(calls.filter(call => call.args[0] === "post").length, 1)
  }
})

test("bad arguments, empty text and sensitive material never reach a service", t => {
  const { run } = fixture(t)
  for (const [args, input] of [
    [["feishu", "other"], "hello"], [["feishu"], " \r\n"], [["feishu"], "密钥 example"],
    [["feishu"], "https://name:example@example.invalid"], [["feishu"], "part\0hidden"], [["feishu"], Buffer.of(255)],
    [["dot"], "check .env"], [["dot"], "two\nlines"], [["dot", "linux"], "hello"],
    [["dot-status", "../other"], ""], [["dot-status"], ""],
  ]) {
    const { code, output, calls } = run(args, input)
    assert.notEqual(code, 0)
    assert.deepEqual(output, { state: "invalid" })
    assert.deepEqual(calls, [])
  }
})

function gmail() {
  const { appendFileSync, readFileSync, writeFileSync } = require("node:fs")
  const { join } = require("node:path")
  const file = name => join(require("node:os").homedir(), name)
  const sent = { id: "mail-id", thread_id: "thread-id" }
  const owner = "owner@example.org"
  const mode = readFileSync(file("response"), "utf8")
  let submitted = false
  require("node:readline").createInterface({ input: process.stdin }).on("line", line => {
    const { method, id, params } = JSON.parse(line)
    const reply = result => console.log(JSON.stringify({ id, result }))
    if (method === "initialized") return
    if (method === "initialize") return reply({})
    if (method === "thread/start") return reply({ thread: { id: "temporary" } })
    const { tool, arguments: args } = params
    appendFileSync(file("calls"), JSON.stringify({ tool, args }) + "\n")
    const respond = structuredContent => reply({ structuredContent })
    if (tool === "gmail.get_profile") return respond({ email: owner })
    if (tool === "gmail.send_email") {
      if (mode === "approval") return console.log(JSON.stringify({ method: "approval", id: 99 }))
      if (mode === "unknown") return respond({ private: "incomplete delivery receipt" })
      writeFileSync(file("original"), JSON.stringify(args))
      submitted = true
      return respond(sent)
    }
    if (tool === "gmail.read_email_thread") {
      if (submitted && !mode) return reply({ isError: true })
      const { subject, to } = JSON.parse(readFileSync(file("original")))
      const headers = { from: owner, to, subject }
      const original = {
        ...sent, label_ids: ["SENT"], internal_date: Date.now() - 1000,
        payload: { headers: Object.entries(headers).map(([name, value]) => ({ name, value })) },
      }
      const messages = [original]
      if (mode === "declined" || mode === "replied") {
        const fields = { from: to, to: owner, subject: "Re: " + subject,
          "authentication-results": "mx.google.com; dmarc=pass header.from=team.dotmail.com" }
        const content = mode === "declined" ? "DOT_DECLINED " + subject.split(" ").at(-1) : "private reply"
        messages.push({ ...sent, id: "reply-id", label_ids: ["INBOX"], internal_date: Date.now(),
          payload: { headers: Object.entries(fields).map(([name, value]) => ({ name, value })),
            mime_type: "text/plain", body: { content } } })
      }
      return respond({ id: sent.thread_id, messages })
    }
  })
}

function dotFixture(t) {
  const { home, config, run } = fixture(t)
  const helper = join(config, "dot-mail.mjs")
  const codex = join(home, ".bun/managed/codex/node_modules/@openai/codex/bin/codex.js")
  mkdirSync(dirname(codex), { recursive: true })
  writeFileSync(codex, `(${gmail})()`)
  copyFileSync(new URL("../deployment/orca/dot-mail.mjs", import.meta.url), helper)
  const digest = value => createHash("sha256").update(value).digest("hex")
  const ownerSessionSha256 = digest("paired owner")
  writeFileSync(join(config, "owner-dispatch.json"), JSON.stringify({ ownerSessionSha256 }))
  function bind(options) {
    writeFileSync(join(config, "dot-mail.json"), JSON.stringify({
      recipient: "dot+desk@team.dotmail.com", computer: "PC Windows", ownerSessionSha256,
      gmailSha256: digest("owner@example.org"), helperSha256: digest(readFileSync(helper)), ...options,
    }))
  }
  bind()
  const respond = mode => writeFileSync(join(home, "response"), mode)
  respond("")
  return { home, helper, bind, run, respond }
}

test("Dot sends through the installed mail helper and status only reads its original thread", t => {
  const { run } = dotFixture(t)
  const task = "检查 ‘Windows’ & $(echo hello) 🔎  "
  const { output, code, calls } = run(["dot"], task + "\r\n")
  assert.equal(code, 0)
  assert.match(output.receipt, /^[a-f0-9]{16}$/)
  assert.deepEqual(output, { state: "sent", receipt: output.receipt })
  const sent = calls.filter(call => call.tool === "gmail.send_email")
  assert.equal(sent.length, 1)
  assert.equal(sent[0].args.to, "dot+desk@team.dotmail.com")
  assert.equal(sent[0].args.subject, "Dot Windows request " + output.receipt)
  assert.ok(sent[0].args.payload.body.content.endsWith("\n" + task))
  const status = run(["dot-status", output.receipt])
  assert.equal(status.code, 0)
  assert.deepEqual(status.output, { state: "pending", receipt: output.receipt })
  assert.deepEqual(status.calls.map(item => item.tool), ["gmail.get_profile", "gmail.read_email_thread"])
  assert.deepEqual(status.calls[1].args, { thread_id: "thread-id" })
})

test("Dot rejects a different owner, unpinned helper or wrong Gmail account before sending", t => {
  const { run, bind, helper } = dotFixture(t)
  for (const mismatch of [{ ownerSessionSha256: "a".repeat(64) }, { helperSha256: "b".repeat(64) },
    { gmailSha256: "c".repeat(64) }]) {
    bind(mismatch)
    const { code, output, calls } = run(["dot"], "check the build")
    assert.notEqual(code, 0)
    assert.equal(output.state, "unavailable")
    assert.ok(calls.every(call => call.tool === "gmail.get_profile"))
  }
  writeFileSync(helper, 'console.log(JSON.stringify({state:"sent"}))')
  bind()
  assert.deepEqual(run(["dot"], "check the build").output, { state: "unavailable" })
})

test("a linked helper cannot select a different binding relative to its own location", t => {
  const { home, helper, run } = dotFixture(t)
  const source = join(home, "other.mjs")
  copyFileSync(helper, source)
  copyFileSync(join(dirname(helper), "dot-mail.json"), join(home, "dot-mail.json"))
  rmSync(helper)
  try { symlinkSync(source, helper) } catch (error) {
    if (error.code === "EPERM") return t.skip("file symlinks unavailable")
    throw error
  }
  const result = run(["dot"], "check the build")
  assert.equal(result.output.state, "unavailable")
  assert.deepEqual(result.calls, [])
})

test("help describes both send routes, status and the no-retry rule", () => {
  const { status, stdout } = spawnSync(process.execPath, [command, "--help"], { encoding: "utf8", windowsHide: true })
  assert.equal(status, 0)
  for (const term of ["feishu", "dot [windows|mac]", "dot-status", "UTF-8", "Do not retry"]) {
    assert.ok(stdout.includes(term))
  }
})

test("Mac requires a binding and stays on the Mac when Dot replies", t => {
  const { run, bind, respond } = dotFixture(t)
  const attempt = run(["dot", "mac"], "check the build")
  assert.equal(attempt.output.state, "unavailable")
  assert.deepEqual(attempt.calls, [])
  bind({ macComputer: "MacBook-1" })
  respond("replied")
  const { output, calls, code } = run(["dot", "mac"], "check the build")
  assert.equal(code, 0)
  assert.deepEqual(output, { state: "replied", receipt: output.receipt })
  const [email] = calls.filter(call => call.tool === "gmail.send_email")
  assert.equal(email.args.subject, "Dot Mac request " + output.receipt)
  assert.match(email.args.payload.body.content, /MacBook-1/)
  assert.doesNotMatch(email.args.payload.body.content, /PC Windows/)
})

test("decline, approval and uncertain sends preserve the receipt without a retry or fallback", t => {
  const { run, respond } = dotFixture(t)
  for (const state of ["declined", "approval", "unknown"]) {
    respond(state)
    const { output, calls, code } = run(["dot", "windows"], "check the build")
    assert.notEqual(code, 0)
    assert.match(output.receipt, /^[a-f0-9]{16}$/)
    assert.deepEqual(output, { state, receipt: output.receipt })
    assert.equal(calls.filter(call => call.tool === "gmail.send_email").length, 1)
    assert.ok(calls.every(call => call.tool.startsWith("gmail.")))
    const status = run(["dot-status", output.receipt])
    assert.equal(status.output.state, state === "declined" ? "declined" : "unavailable")
    assert.ok(status.calls.every(call => ["gmail.get_profile", "gmail.read_email_thread"].includes(call.tool)))
  }
})
