import { spawn } from "node:child_process"
import { createHash } from "node:crypto"
import { mkdirSync, readFileSync, writeFileSync } from "node:fs"
import { homedir } from "node:os"
import { dirname, join } from "node:path"
import { createInterface } from "node:readline"
import { setTimeout as delay } from "node:timers/promises"
import { fileURLToPath } from "node:url"

const directory = dirname(fileURLToPath(import.meta.url))
const digest = value => createHash("sha256").update(value).digest("hex")
const approval = Symbol("approval")
const replyWindow = 150_000
const clockSkew = 120_000
const dotAddress = /^[a-z0-9_+-]+(?:\.[a-z0-9_+-]+)*@(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)?dotmail\.com$/i
const validId = id => typeof id === "string" && /^[a-zA-Z0-9_-]{1,128}$/.test(id)
const validHash = hash => typeof hash === "string" && /^[a-f0-9]{64}$/.test(hash)
const validComputer = name => typeof name === "string" && name.length <= 128 &&
  name === name.trim() && /^[\p{L}\p{N}][\p{L}\p{N} ._-]*$/u.test(name)

function readRequest() {
  const input = JSON.parse(readFileSync(0, "utf8"))
  const { op, receipt, task } = input
  if (typeof receipt !== "string" || !/^[0-9a-f]{16}$/.test(receipt)) throw new Error()
  if (op === "send") {
    if (Object.keys(input).some(key => !["op", "receipt", "task", "host"].includes(key)) ||
        typeof task !== "string" ||
        !task.trim() || /[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/u.test(task)) throw new Error()
  } else if (op !== "status" || Object.keys(input).length !== 2) throw new Error()

  const raw = readFileSync(join(directory, "dot-mail.json"), "utf8")
  const config = JSON.parse(raw)
  const { recipient, computer, macComputer, gmailSha256, ownerSessionSha256, helperSha256, legacyWindowsSha256 } = config
  if (typeof recipient !== "string" || recipient.length > 254 || recipient.indexOf("@") > 64 ||
      !dotAddress.test(recipient) || !validComputer(computer) ||
      (macComputer !== undefined && (!validComputer(macComputer) || macComputer.toLowerCase() === computer.toLowerCase())) ||
      ![gmailSha256, ownerSessionSha256, helperSha256].every(validHash) ||
      (legacyWindowsSha256 !== undefined && !validHash(legacyWindowsSha256))) {
    throw new Error()
  }
  const record = join(directory, "dispatch-receipts", `dot-${receipt}.json`)
  const sent = op === "status" ? JSON.parse(readFileSync(record, "utf8")) : undefined
  const { host = "windows" } = op === "send" ? input : sent
  if (host !== "windows" && host !== "mac") throw new Error()
  const selected = host === "mac" ? macComputer : computer
  if (!selected) throw new Error()
  const machine = host === "mac" ? "Mac" : "Windows"
  const subject = `Dot ${machine} request ${receipt}`
  const binding = digest(JSON.stringify([recipient, ownerSessionSha256, gmailSha256, host, selected]))
  if (op === "status") {
    if (sent.state !== "sent" || !validHash(sent.binding) || !validId(sent.id) || !validId(sent.thread_id)) throw new Error()
    if (sent.host === undefined) {
      if (sent.binding !== digest(raw) && sent.binding !== legacyWindowsSha256) throw new Error()
    } else if (sent.binding !== binding) throw new Error()
  }
  return { op, task, receipt, record, config, host, machine, selected, binding, subject, sent }
}

async function send(gmail, { config, subject, task, receipt, record, host, machine, selected, binding }) {
  const content = [
    `Do the task directly on the ${machine} computer named "${selected}". Use only that computer.`,
    "Use Orca only for requested read-only checks. Do not delegate to workers or reroute to another computer or service.",
    "Never approve on my behalf, change permissions, or bypass an approval.",
    "Stop if the computer is unavailable. If permission or approval is needed, stop and report it instead of declining.",
    "Reply only to the owner who sent this email, by email in this same thread. Do not add recipients.",
    "Only if you cannot do the task at all, made no attempt and caused no side effect,",
    `reply with exactly DOT_DECLINED ${receipt} on its own line and no other text.`,
    "", "TASK", task,
  ].join("\n")
  mkdirSync(dirname(record), { recursive: true, mode: 0o700 })
  try {
    // A lost send response cannot distinguish delivery from failure. Never replay this receipt.
    writeFileSync(record, JSON.stringify({ state: "unknown" }), { flag: "wx", mode: 0o600, flush: true })
    const { id, thread_id } = await gmail("gmail.send_email", {
      to: config.recipient, subject, payload: { mime_type: "text/plain", body: { content } },
    })
    if (!validId(id) || !validId(thread_id)) throw new Error()
    const sent = { state: "sent", host, binding, id, thread_id }
    writeFileSync(record, JSON.stringify(sent), { flush: true })
    return sent
  } catch (error) {
    if (error === approval) throw error
    return { state: "unknown" }
  }
}

function mailbox(value) {
  if (/[\r\n]/.test(value)) throw new Error()
  const address = value.trim().toLowerCase()
  return /^[^<>,;@\r\n]*<([^<>\s,;]+)>$/.exec(address)?.[1] ?? address
}

function envelope(message) {
  if (!Array.isArray(message.label_ids)) throw new Error()
  const raw = message.internal_date
  const date = Number(raw)
  if (!Number.isSafeInteger(date) || date <= 0 || (raw !== date && raw !== String(date)) ||
      date > Date.now() + clockSkew) throw new Error()
  const fields = new Map()
  for (const { name, value } of message.payload.headers) {
    const key = name.toLowerCase()
    if (key === "cc" || key === "bcc") throw new Error()
    if (!["from", "to", "subject", "authentication-results"].includes(key)) continue
    if (fields.has(key)) throw new Error()
    fields.set(key, value)
  }
  return {
    date, from: mailbox(fields.get("from")), to: mailbox(fields.get("to")),
    subject: fields.get("subject"), authentication: fields.get("authentication-results"),
  }
}

function exactDecline(payload, receipt) {
  const parts = payload.mime_type === "multipart/alternative" ? payload.parts : [payload]
  if (payload.filename || !Array.isArray(parts) || parts.length > 2 ||
      parts.some(part => part?.filename || part?.body?.attachment_id || part?.parts?.length ||
        !["text/plain", "text/html"].includes(part?.mime_type))) return false
  const plain = parts.filter(part => part.mime_type === "text/plain")
  const content = plain[0]?.body?.content
  if (plain.length !== 1 || typeof content !== "string") return false
  const marker = `DOT_DECLINED ${receipt}`
  const html = parts.find(part => part.mime_type === "text/html")
  if (html) {
    const body = html.body?.content
    if (typeof body !== "string") return false
    const block = /^<(div|p)\b[^>]*>([^<>]*)<\/\1>\s*([\s\S]*)$/i.exec(body.trim())
    if (!block || block[2] !== marker) return false
    const signature = /^<p\b[^>]*>由 ChatGPT 中的个人助理 <a\b[^>]*>[Dd]ot<\/a> 发送。<\/p>\s*/
    const quote = /^<br\s*\/?>\s*<div\b[^>]*>\s*<div\b[^>]*>On [^<>]+ wrote:<br\s*\/?>\s*<\/div>\s*<blockquote\b[^>]*>[\s\S]*<\/blockquote>\s*<\/div>$/
    if (block[3] && (!signature.test(block[3]) || !quote.test(block[3].replace(signature, "")))) return false
  }
  const text = content.replace(/\r\n/g, "\n")
  if (text === marker || text === marker + "\n") return true
  // Dot appends a signature and a quoted copy of the request, which contains the marker too.
  const [line, blank, divider, signature, gap, header, ...quote] = text.split("\n")
  return line === marker && blank === "" && divider === "---" &&
    /^由 ChatGPT 中的个人助理 [Dd]ot 发送。$/.test(signature) && gap === "" &&
    /^On .+ wrote:$/.test(header) && quote.some(value => value.startsWith(">")) &&
    quote.every(value => value === "" || value.startsWith(">"))
}

function status(thread, owner, { sent, config, subject, receipt }, startedAt) {
  const [original, ...replies] = thread.messages
  const dot = config.recipient.toLowerCase()
  const out = envelope(original)
  if (thread.id !== sent.thread_id || original.id !== sent.id || original.thread_id !== thread.id ||
      !original.label_ids.includes("SENT") || out.from !== owner || out.to !== dot || out.subject !== subject) {
    throw new Error()
  }
  const ids = new Set([sent.id])
  let latest = out.date
  for (const reply of replies) {
    const incoming = envelope(reply)
    const [server, ...checks] = incoming.authentication.toLowerCase().split(";")
    const dmarc = checks.filter(check => /^\s*dmarc\s*=/.test(check))
    const domain = /^\s*dmarc=pass\s+(?:\([^()]*\)\s+)?header\.from=([a-z0-9.-]+)\s*$/.exec(dmarc[0])?.[1]
    if (reply.thread_id !== thread.id || !validId(reply.id) || ids.has(reply.id) ||
        reply.label_ids.some(label => label === "DRAFT" || label === "SENT") ||
        incoming.date <= latest || incoming.from !== dot || incoming.to !== owner ||
        incoming.subject.replace(/^re:[ \t]*/i, "") !== subject ||
        server.trim() !== "mx.google.com" || dmarc.length !== 1 || domain !== dot.split("@")[1]) {
      throw new Error()
    }
    ids.add(reply.id)
    latest = incoming.date
  }
  if (!replies.length) return { state: "pending" }
  if (replies.length === 1 && latest - out.date <= replyWindow &&
      (startedAt === undefined || out.date >= startedAt - clockSkew) &&
      exactDecline(replies[0].payload, receipt)) return { state: "declined" }
  return { state: "replied" }
}

async function mail(request) {
  const cli = join(homedir(), ".bun/managed/codex/node_modules/@openai/codex/bin/codex.js")
  const app = spawn(process.execPath, [cli, "app-server"], { windowsHide: true, stdio: ["pipe", "pipe", "ignore"] })
  const reader = createInterface({ input: app.stdout })
  const lines = reader[Symbol.asyncIterator]()
  const controller = new AbortController()
  const stop = () => {
    controller.abort()
    reader.close()
  }
  app.on("error", stop)
  app.stdin.on("error", stop)
  reader.on("error", stop)
  let deadline = setTimeout(stop, 25_000)
  const write = message => app.stdin.write(JSON.stringify(message) + "\n")
  let sequence = 0

  async function ask(method, params) {
    const id = ++sequence
    write({ id, method, params })
    for (;;) {
      const line = await lines.next()
      if (line.done || controller.signal.aborted) throw new Error()
      const message = JSON.parse(line.value)
      if (message.method && message.id != null) throw approval
      if (message.id !== id) continue
      if (message.error) throw new Error()
      return message.result
    }
  }

  try {
    await ask("initialize", {
      clientInfo: { name: "dot_mail", version: "1.0" }, capabilities: { explicitGatewayOauth: true },
    })
    write({ method: "initialized" })
    const { thread } = await ask("thread/start", { ephemeral: true, cwd: process.cwd(), sandbox: "read-only" })
    if (!thread.id) throw new Error()
    async function gmail(tool, args) {
      const response = await ask("mcpServer/tool/call", {
        server: "codex_apps", threadId: thread.id, tool, arguments: args,
      })
      const result = response.structuredContent?.structuredContent ?? response.structuredContent
      if (response.isError || response.structuredContent?.isError || result?.isError) throw new Error()
      return result
    }

    const profile = await gmail("gmail.get_profile", {})
    const owner = profile.email.trim().toLowerCase()
    if (!/^[^\s@<>,;]+@[^\s@<>,;]+$/.test(owner)) throw new Error()
    const gmailSha256 = digest(owner)
    if (!request) return { gmailSha256 }
    if (gmailSha256 !== request.config.gmailSha256) throw new Error()
    const readThread = sent => gmail("gmail.read_email_thread", { thread_id: sent.thread_id })
    if (request.op === "status") return status(await readThread(request.sent), owner, request)

    const startedAt = Date.now()
    const sent = await send(gmail, request)
    if (sent.state !== "sent") return { state: sent.state }

    clearTimeout(deadline)
    const until = performance.now() + replyWindow
    deadline = setTimeout(stop, replyWindow)
    try {
      while (performance.now() < until) {
        const result = status(await readThread(sent), owner, { ...request, sent }, startedAt)
        if (performance.now() >= until) break
        if (result.state !== "pending") return result
        await delay(10_000, undefined, { signal: controller.signal })
      }
    } catch {
      // A failed read or an approval prompt cannot undo a confirmed send or authorize fallback.
    }
    return { state: "sent" }
  } finally {
    clearTimeout(deadline)
    app.stdin.end()
    reader.close()
    setTimeout(() => {
      app.kill()
      app.stdout.destroy()
    }, 1000).unref()
  }
}

async function main() {
  try {
    if (process.argv.length === 3 && process.argv[2] === "--profile") return await mail()
    if (process.argv.length === 2) return await mail(readRequest())
  } catch (error) {
    if (error === approval) return { state: "approval" }
  }
  return { state: "unavailable" }
}

console.log(JSON.stringify(await main()))
