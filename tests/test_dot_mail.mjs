import assert from "node:assert/strict"
import { spawnSync } from "node:child_process"
import { createHash } from "node:crypto"
import { copyFileSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { dirname, join } from "node:path"
import test from "node:test"

const digest = text => createHash("sha256").update(text).digest("hex")
const gmail = "owner@example.org"
const binding = {
  recipient: "dot+desk@team.dotmail.com", computer: "Windows PC-1", gmailSha256: digest(gmail),
  ownerSessionSha256: digest("session"), helperSha256: digest("helper"),
}
const receipt = "bcdef12345678901"
const request = { op: "send", receipt, task: "检查 'a b' & $(echo hello) %PATH% 🔎  " }
const windows = { ...request, host: "windows" }
const sent = { id: "187ceff1269ae35a", thread_id: "187ceff1269ae35b" }
const status = { op: "status", receipt }
const proof = "WINDOWS-ABCDEF12345678"
const decline = `DOT_DECLINED ${receipt}`
const footer = "\r\n\r\n---\r\n由 ChatGPT 中的个人助理 Dot 发送。\r\n\r\nOn Monday, Owner wrote:\r\n> TASK\r\n> Private\r\n"

function fakeServer() {
  const { appendFileSync, readFileSync } = require("node:fs")
  const replies = JSON.parse(readFileSync("replies.json"))
  const reply = message => console.log(JSON.stringify(message))
  console.error("private app-server diagnostics")
  require("node:readline").createInterface({ input: process.stdin }).on("line", line => {
    appendFileSync("calls.jsonl", line + "\n")
    const { method, id, params } = JSON.parse(line)
    if (method === "initialized") return
    if (method === "initialize") return reply({ id, result: {} })
    if (method === "thread/start") return reply({ id, result: { thread: { id: "temporary" } } })
    if (method !== "mcpServer/tool/call" || params.server !== "codex_apps" ||
        params.threadId !== "temporary") throw new Error()
    reply({ method: "notification" })
    const responses = replies[params.tool]
    const result = Array.isArray(responses) ? responses.shift() : responses
    if (result === "approval") return reply({ id: 100, method: "mcpServer/elicitation/request" })
    if (result === "timeout") return
    reply({ id, result })
  })
}

function fixture(t) {
  const home = mkdtempSync(join(tmpdir(), "dot mail-"))
  t.after(() => rmSync(home, { recursive: true }))
  const config = join(home, ".opencode")
  const helper = join(config, "dot-mail.mjs")
  const bin = join(home, ".bun/managed/codex/node_modules/@openai/codex/bin/codex.js")
  mkdirSync(config)
  mkdirSync(dirname(bin), { recursive: true })
  copyFileSync(new URL("../deployment/orca/dot-mail.mjs", import.meta.url), helper)
  writeFileSync(bin, `(${fakeServer})()`)

  function run(request, replies = {}, shortDeadline = false) {
    writeFileSync(join(home, "calls.jsonl"), "")
    writeFileSync(join(home, "replies.json"), JSON.stringify({
      "gmail.get_profile": { structuredContent: { email: "  Owner@Example.ORG " } },
      "gmail.send_email": { structuredContent: { structuredContent: sent } },
      ...replies,
    }))
    const args = request === "--profile" ? [helper, request] : [helper]
    if (shortDeadline) {
      const preload = `const timer = globalThis.setTimeout
        globalThis.setTimeout = (fn, ms, ...args) => timer(fn, Math.min(ms, 2000), ...args)`
      args.unshift("--import", "data:text/javascript," + encodeURIComponent(preload))
    }
    const result = spawnSync(process.execPath, args, {
      cwd: home, input: JSON.stringify(request), encoding: "utf8", windowsHide: true, timeout: 32000,
      env: { HOME: home, USERPROFILE: home, SystemRoot: process.env.SystemRoot },
    })
    assert.ifError(result.error)
    assert.equal(result.stderr, "")
    assert.equal(result.status, 0)
    const calls = readFileSync(join(home, "calls.jsonl"), "utf8").trim().split("\n").filter(Boolean).map(JSON.parse)
    return { output: JSON.parse(result.stdout), calls }
  }
  const bind = options => writeFileSync(join(config, "dot-mail.json"), JSON.stringify({ ...binding, ...options }))
  return { run, bind, record: join(config, "dispatch-receipts", `dot-${receipt}.json`) }
}

test("setup returns the normalized Gmail fingerprint without a binding or a model turn", t => {
  const { run } = fixture(t)
  const { output, calls } = run("--profile")
  assert.deepEqual(output, { gmailSha256: digest(gmail) })
  assert.deepEqual(calls.map(c => c.method), ["initialize", "initialized", "thread/start", "mcpServer/tool/call"])
  assert.equal(calls[2].params.ephemeral, true)
  assert.equal(calls[2].params.sandbox, "read-only")
  assert.equal(calls[3].params.tool, "gmail.get_profile")
})

test("a send creates one new private thread and preserves the owner's literal task", t => {
  const { run, bind, record } = fixture(t)
  bind()
  const { calls, output } = run(request)
  assert.deepEqual(output, { state: "sent" })
  assert.deepEqual(calls.slice(3).map(c => c.params.tool), ["gmail.get_profile", "gmail.send_email", "gmail.read_email_thread"])
  const { to, subject, payload, ...others } = calls.find(c => c.params?.tool === "gmail.send_email").params.arguments
  assert.equal(to, binding.recipient)
  assert.equal(subject, `Dot Windows request ${receipt}`)
  assert.deepEqual(others, {})
  assert.equal(payload.mime_type, "text/plain")
  assert.match(payload.body.content, /Windows PC-1/)
  assert.match(payload.body.content, /directly/i)
  assert.match(payload.body.content, /do not .*workers/i)
  assert.match(payload.body.content, /permission/i)
  assert.match(payload.body.content, /no attempt.*no side effect/i)
  assert.match(payload.body.content, new RegExp(`DOT_DECLINED ${receipt}`))
  assert.match(payload.body.content, /stop/i)
  assert.match(payload.body.content, /same (?:email )?thread/i)
  assert.ok(payload.body.content.endsWith("\n" + request.task))
  const persisted = readFileSync(record, "utf8")
  assert.doesNotMatch(persisted, /@|检查|Windows PC/)
  assert.equal(JSON.parse(persisted).thread_id, sent.thread_id)
  assert.equal(JSON.parse(persisted).host, "windows")
  const replay = run(request)
  assert.deepEqual(replay.output, { state: "unknown" })
  assert.ok(!replay.calls.some(c => c.params?.tool === "gmail.send_email"))
})

test("Mac requires its own computer and reads use the recorded host", t => {
  const { run, bind, record } = fixture(t)
  const mac = { ...request, host: "mac" }
  for (const macComputer of [undefined, null, "", "Mac\nsecond", "windows pc-1", "Windows PC-1"]) {
    bind({ macComputer })
    assert.deepEqual(run(mac), { output: { state: "unavailable" }, calls: [] })
  }
  const macComputer = "Joey Mac-1"
  bind({ macComputer })
  const { output, calls } = run(mac)
  assert.deepEqual(output, { state: "sent" })
  const { subject, payload } = calls.find(c => c.params?.tool === "gmail.send_email").params.arguments
  assert.equal(subject, `Dot Mac request ${receipt}`)
  assert.match(payload.body.content, /Mac computer named "Joey Mac-1"/)
  assert.doesNotMatch(payload.body.content, /Windows/)
  const saved = JSON.parse(readFileSync(record, "utf8"))
  assert.equal(saved.host, "mac")
  assert.equal(saved.binding, digest(JSON.stringify([
    binding.recipient, binding.ownerSessionSha256, binding.gmailSha256, "mac", macComputer,
  ])))
  const read = { "gmail.read_email_thread": { structuredContent: threadFor(subject) } }
  bind({ macComputer, computer: "Other PC", helperSha256: digest("new") })
  assert.deepEqual(run(status, read).output, { state: "replied" })
  bind({ macComputer: "Other Mac" })
  assert.deepEqual(run(status, read), { output: { state: "unavailable" }, calls: [] })
})

test("old Windows receipts survive the matching migration and cannot become Mac receipts", t => {
  const { run, bind, record } = fixture(t)
  bind()
  const legacyWindowsSha256 = digest(JSON.stringify(binding))
  const old = { state: "sent", ...sent, binding: legacyWindowsSha256 }
  mkdirSync(dirname(record))
  writeFileSync(record, JSON.stringify(old))
  const read = { "gmail.read_email_thread": { structuredContent: threadFor(`Dot Windows request ${receipt}`) } }
  assert.deepEqual(run(status, read).output, { state: "replied" })
  bind({ macComputer: "Mac", helperSha256: digest("new"), legacyWindowsSha256 })
  assert.deepEqual(run(status, read).output, { state: "replied" })
  for (const change of [{ binding: digest("other") }, { binding: undefined }, { host: "mac" }, { host: null }]) {
    writeFileSync(record, JSON.stringify({ ...old, ...change }))
    assert.deepEqual(run(status), { output: { state: "unavailable" }, calls: [] })
  }
})

function threadFor(subject) {
  return {
    id: sent.thread_id,
    messages: [{
      ...sent, label_ids: ["SENT"], internal_date: "100",
      payload: { headers: [
        { name: "From", value: `Owner <${gmail}>` },
        { name: "To", value: binding.recipient },
        { name: "Subject", value: subject },
      ] },
    }, {
      id: "187ceff1269ae35c", thread_id: sent.thread_id, label_ids: ["INBOX"], internal_date: "101",
      payload: {
        headers: [
          { name: "from", value: `Dot <${binding.recipient}>` },
          { name: "To", value: gmail },
          { name: "Subject", value: "Re: " + subject },
          { name: "Authentication-Results", value: "mx.google.com;\r\n dkim=pass; dmarc=pass (p=REJECT) header.from=team.dotmail.com" },
        ],
        mime_type: "multipart/alternative",
        parts: [
          { mime_type: "text/plain", body: { content: `private reply\r\n${proof}\r\nprivate details` } },
          { mime_type: "text/html", body: { content: "<p>Private</p>" } },
        ],
      },
    }],
  }
}

function declinedThread(content = decline) {
  const thread = threadFor(`Dot Windows request ${receipt}`)
  thread.messages[1].payload.parts[0].body.content = content
  thread.messages[1].payload.parts[1].body.content = `<div dir="ltr">${decline}</div>` +
    (content?.endsWith(footer) ? '<p>由 ChatGPT 中的个人助理 <a href="https://example.org">dot</a> 发送。</p>' +
      '<br><div><div>On Monday, Owner wrote:<br></div><blockquote><div>request</div></blockquote></div>' : "")
  return thread
}

function recentReply(content = decline) {
  const thread = declinedThread(content)
  const now = Date.now()
  thread.messages[0].internal_date = String(now - 50000)
  thread.messages[1].internal_date = String(now - 30000)
  return { structuredContent: thread }
}

test("an ordinary task checks for an explicit decline and keeps only the receipt", t => {
  const { run, bind, record } = fixture(t)
  bind()
  const read = { "gmail.read_email_thread": recentReply(decline + footer) }
  const { output, calls } = run(request, read)
  assert.deepEqual(output, { state: "declined" })
  assert.deepEqual(calls.slice(3).map(c => c.params.tool), [
    "gmail.get_profile", "gmail.send_email", "gmail.read_email_thread",
  ])
  assert.deepEqual(calls.at(-1).params.arguments, { thread_id: sent.thread_id })
  const persisted = readFileSync(record, "utf8")
  assert.doesNotMatch(persisted, /@|检查|Windows PC|Private|DOT_DECLINED/)
  assert.equal(JSON.parse(persisted).state, "sent")
  assert.deepEqual(run(status, read).output, { state: "declined" })
  assert.deepEqual(run(windows, read).output, { state: "unknown" })
})

test("Windows fallback polls a pending thread without resending", t => {
  const { run, bind } = fixture(t)
  bind()
  const pending = recentReply()
  pending.structuredContent.messages.pop()
  const { output, calls } = run(windows, { "gmail.read_email_thread": [pending, recentReply()] })
  assert.deepEqual(output, { state: "declined" })
  assert.deepEqual(calls.slice(3).map(c => c.params.tool), [
    "gmail.get_profile", "gmail.send_email", "gmail.read_email_thread", "gmail.read_email_thread",
  ])
})

test("approval or an unconfirmed send never starts a fallback read", t => {
  for (const [send, state] of [["approval", "approval"], [{ isError: true }, "unknown"]]) {
    const { run, bind } = fixture(t)
    bind()
    const { output, calls } = run(windows, { "gmail.send_email": send })
    assert.deepEqual(output, { state })
    assert.equal(calls.at(-1).params.tool, "gmail.send_email")
  }
})

test("after a confirmed send, unreadable or pending mail preserves sent and cannot authorize fallback", t => {
  const pending = recentReply()
  pending.structuredContent.messages.pop()
  const forged = recentReply()
  forged.structuredContent.messages[1].payload.headers[3].value = "mx.google.com; dmarc=fail"
  for (const read of ["approval", { isError: true }, forged, "timeout", pending]) {
    const { run, bind, record } = fixture(t)
    bind()
    const { output, calls } = run(windows, { "gmail.read_email_thread": read }, true)
    assert.deepEqual(output, { state: "sent" })
    assert.equal(calls.at(-1).params.tool, "gmail.read_email_thread")
    assert.equal(JSON.parse(readFileSync(record, "utf8")).state, "sent")
  }
})

test("a normal, stale, quoted, or competing reply cannot authorize fallback", t => {
  const competition = recentReply()
  const messages = competition.structuredContent.messages
  messages.push({ ...messages[1], id: "second", internal_date: String(Date.now() - 10000) })
  for (const read of [
    recentReply("I need approval."), { structuredContent: declinedThread() }, recentReply("> " + decline), competition,
  ]) {
    const { run, bind } = fixture(t)
    bind()
    assert.deepEqual(run(windows, { "gmail.read_email_thread": read }).output, { state: "replied" })
  }
})

test("status reads only the confirmed thread and never returns the Dot reply contents", t => {
  const { run, bind, record } = fixture(t)
  bind()
  const outbound = run(request).calls.find(c => c.params?.tool === "gmail.send_email").params.arguments
  const thread = threadFor(outbound.subject)
  const reply = thread.messages.pop()
  const check = () => run(status, { "gmail.read_email_thread": { structuredContent: thread } })
  const pending = check()
  assert.deepEqual(pending.output, { state: "pending" })
  assert.deepEqual(pending.calls.at(-1).params.arguments, { thread_id: sent.thread_id })
  thread.messages.push(reply)
  assert.deepEqual(check().output, { state: "replied" })
  assert.doesNotMatch(readFileSync(record, "utf8"), /@|private|WINDOWS-/)
})

test("only the exact plain decline for this receipt counts, with or without Dot's quoted footer", t => {
  const { run, bind } = fixture(t)
  bind()
  run(request)
  const check = thread => run(status, { "gmail.read_email_thread": { structuredContent: thread } }).output
  const plain = declinedThread(decline + "\n")
  const payload = plain.messages[1].payload
  plain.messages[1].payload = { headers: payload.headers, ...payload.parts[0] }
  assert.deepEqual(check(plain), { state: "declined" })
  assert.deepEqual(check(declinedThread()), { state: "declined" })
  assert.deepEqual(check(declinedThread(decline + footer)), { state: "declined" })
  for (const content of [
    "DOT_DECLINED 0123456789abcdef", "> " + decline, "On Monday, Owner wrote:\n" + decline,
    decline + " ", " " + decline, decline + "\nNeed approval", decline + "\n> Task",
    decline + footer + "I already tried", decline + footer.replace("Dot", "Someone"),
    "Please approve.", null,
  ]) {
    assert.deepEqual(check(declinedThread(content)), { state: "replied" })
  }
  for (const change of [
    reply => { reply.payload.parts[0].mime_type = "text/html" },
    reply => { reply.payload.parts[0].filename = "log" },
    reply => { reply.payload.parts[0].body.attachment_id = "file" },
    reply => { reply.payload.parts[1].body.content = "<p>Approval required</p>" },
    reply => { reply.payload.parts[1].body.content += "<div>I already tried.</div>" },
    reply => { reply.payload.parts[1].body.content = `<blockquote>${decline}</blockquote>` },
    reply => { reply.payload.parts[1].body.content = null },
    reply => { reply.payload.filename = "mail" },
    reply => { reply.payload.parts.push(reply.payload.parts[1]) },
    reply => { reply.payload.parts.push(reply.payload.parts[0]) },
    reply => { reply.payload.mime_type = "multipart/mixed" },
    reply => { reply.internal_date = "150101" },
    (reply, thread) => { thread.messages.push({ ...reply, id: "second", internal_date: "102" }) },
  ]) {
    const thread = declinedThread()
    change(thread.messages[1], thread)
    assert.deepEqual(check(thread), { state: "replied" })
  }
})

test("the helper closes on an approval request without answering or resending", t => {
  const { run, bind } = fixture(t)
  bind()
  const { output, calls } = run(request, { "gmail.send_email": "approval" })
  assert.deepEqual(output, { state: "approval" })
  assert.equal(calls.at(-1).params.tool, "gmail.send_email")
  assert.deepEqual(run(status).output, { state: "unavailable" })
  assert.deepEqual(run(request).output, { state: "unknown" })
})

test("only one-line owner requests and exact Dot mailboxes may start a session", t => {
  const { run, bind } = fixture(t)
  bind()
  for (const change of [
    { task: "" }, { task: "  " }, { task: "one\ntwo" }, { task: "one\u2028two" },
    { op: "gmail.search_emails" }, { receipt: "../wrong" }, { to: gmail }, { op: "status" },
    { host: null }, { host: "Mac" }, { host: "linux" }, { fallback: false }, { fallback: "true" },
    { host: "mac", fallback: true }, { host: "windows", fallback: true }, { host: "windows", to: gmail },
  ]) {
    assert.deepEqual(run({ ...request, ...change }), { output: { state: "unavailable" }, calls: [] })
  }
  for (const change of [{ host: "windows" }, { fallback: true }]) {
    assert.deepEqual(run({ ...status, ...change }), { output: { state: "unavailable" }, calls: [] })
  }
  for (const change of [
    { recipient: "dot@dotmail.com.evil" }, { recipient: "dot@dotmail.com,other@example.org" },
    { recipient: "Dot <dot@dotmail.com>" }, { recipient: "dot@a.b.dotmail.com" },
    { computer: "PC\r\nTask" }, { computer: "PC " }, { gmailSha256: null }, { legacyWindowsSha256: "other" },
  ]) {
    bind(change)
    assert.deepEqual(run(request), { output: { state: "unavailable" }, calls: [] })
  }
  bind({ recipient: "dot@dotmail.com" })
  assert.deepEqual(run({ ...request, host: "windows" }).output, { state: "sent" })
})

test("an account switch blocks both sending and reading, and a binding change invalidates old receipts", t => {
  const { run, bind } = fixture(t)
  bind()
  const other = { "gmail.get_profile": { structuredContent: { email: "other@example.org" } } }
  for (const action of [request, status]) {
    const { output, calls } = run(action, other)
    assert.deepEqual(output, { state: "unavailable" })
    assert.deepEqual(calls.slice(3).map(c => c.params.tool), ["gmail.get_profile"])
    if (action === request) assert.deepEqual(run(request).output, { state: "sent" })
  }
  bind({ computer: "other" })
  assert.deepEqual(run(status), { output: { state: "unavailable" }, calls: [] })
})

test("a stalled send is unknown and cannot be repeated", t => {
  const { run, bind } = fixture(t)
  bind()
  const { output } = run(request, { "gmail.send_email": "timeout" }, true)
  assert.deepEqual(output, { state: "unknown" })
  assert.deepEqual(run(status).output, { state: "unavailable" })
  assert.deepEqual(run(request).output, { state: "unknown" })
})

test("status rejects a different conversation, original, sender, recipient, or authentication result", t => {
  const { run, bind } = fixture(t)
  bind()
  run(request)
  for (const change of [
    thread => { thread.id = "foreign" },
    thread => { thread.messages[0].id = "foreign" },
    thread => { thread.messages[0].payload.headers[2].value = "different task" },
    thread => { thread.messages[1].thread_id = "foreign" },
    thread => { thread.messages[1].payload.headers[0].value = "Other <fake@team.dotmail.com>" },
    thread => { thread.messages[1].payload.headers[1].value = gmail + ", other@example.org" },
    thread => { thread.messages[1].payload.headers[3].value = "mx.google.com; dmarc=fail header.from=team.dotmail.com" },
    thread => { thread.messages[1].payload.headers[3].value = "mx.google.com; dmarc=pass header.from=team.dotmail.com.evil" },
    thread => { thread.messages[1].payload.headers[3].value += "; dmarc=fail header.from=team.dotmail.com" },
    thread => { thread.messages[1].payload.headers[3].value = "other; dmarc=pass header.from=team.dotmail.com" },
    thread => { thread.messages[1].payload.headers[3].value = "mx.google.com; dmarc=pass ( header.from=team.dotmail.com ) header.from=evil.com" },
    thread => { thread.messages[1].payload.headers.push({ name: "Cc", value: "other@example.org" }) },
    thread => { thread.messages[1].payload.headers.push({ name: "From", value: binding.recipient }) },
    thread => { thread.messages[0].internal_date = null },
    thread => { thread.messages[1].internal_date = "invalid" },
    thread => { thread.messages[1].internal_date = "1e3" },
    thread => { thread.messages[1].internal_date = String(Date.now() + 600000) },
    thread => { thread.messages[1].internal_date = "100" },
    thread => { thread.messages[1].id = sent.id },
    thread => { thread.messages[1].label_ids = ["DRAFT"] },
    thread => { thread.messages[1].label_ids = null },
    thread => { thread.messages.push({ ...thread.messages[1], internal_date: "102" }) },
  ]) {
    const thread = declinedThread()
    change(thread)
    assert.deepEqual(run(status, { "gmail.read_email_thread": { structuredContent: thread } }).output,
      { state: "unavailable" })
  }
})

test("send needs structured confirmation of both Gmail IDs and ignores text or error claims", t => {
  for (const result of [
    { content: [{ text: JSON.stringify(sent) }] }, { structuredContent: { id: sent.id } },
    { structuredContent: { thread_id: sent.thread_id } }, { isError: true, structuredContent: sent },
    { structuredContent: { isError: true, structuredContent: sent } },
    { structuredContent: { structuredContent: { isError: true, ...sent } } },
  ]) {
    const { run, bind } = fixture(t)
    bind()
    assert.deepEqual(run(request, { "gmail.send_email": result }).output, { state: "unknown" })
    assert.deepEqual(run(status).output, { state: "unavailable" })
  }
})
