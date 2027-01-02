import { spawnSync } from "node:child_process"
import { createHash, generateKeyPairSync, sign } from "node:crypto"
import { lstatSync, readFileSync, renameSync, writeFileSync } from "node:fs"
import { homedir } from "node:os"
import { dirname, join, resolve } from "node:path"
import { fileURLToPath } from "node:url"
import { inboxDate } from "./inbox-date.mjs"
import { safeText } from "./inbox-receive.mjs"

const day = 86400000
const stamp = ms => new Date(ms + 8 * 3600000).toISOString().slice(0, 16)
const instant = value => Date.parse(value + ":00+08:00")
const hash = value => createHash("sha256").update(value).digest("hex")
const display = time => time.replace("T", " ")
const optOut = /\b(?:do not|don['’]t|never|no|without)\b.*\b(?:send|post|email|forward|share|remind|notify|notifications?|reminders?|sharing|sending)\b|\b(?:local(?:ly)? only|only local(?:ly)?)\b|(?:不|勿|别|禁止).*(?:提醒|发|推送|转|通知|分享)/i

// Relative dates belong to the first observation of an unchanged line.
export function plan(markdown, now, previous = {}) {
  const today = stamp(now).slice(0, 10)
  const groups = { "To-dos": [], Notices: [], Ideas: [] }
  const seen = {}
  let section, hidden = 0
  for (const line of markdown.split(/\r?\n/)) {
    if (line.startsWith("#")) {
      section = /^## (To-dos|Notices|Ideas)\s*$/.exec(line)?.[1]
      continue
    }
    if (!section) continue
    const entry = /^\s*[-*+] +(?:\[([ xX])\] +)?(.+)$/.exec(line)
    if (!entry || entry[1]?.toLowerCase() === "x") continue
    const body = entry[2].trim()
    const key = hash(section + "\n" + body)
    if (seen[key]) continue
    seen[key] = previous[key] ?? today
    const due = section === "Ideas" ? null : inboxDate(body, seen[key])
    if (section === "Notices" && due && due.slice(0, 10) < today) continue
    const label = body.replace(/^\[([A-Z0-9_-]+)\]\s*/, "$1 · ")
    if (!safeText(label) || optOut.test(label)) {
      hidden++
      continue
    }
    groups[section].push({ key, label, due })
  }
  const events = []
  const add = (key, expires, text) => events.push({ id: hash(key), expires, text: "Dot Inbox · " + text })
  const cut = (s, n) => [...s].length <= n ? s : [...s].slice(0, n - 1).join("") + "…"
  const morning = instant(today + "T09:00")
  if (now >= morning) {
    const lines = ["Daily summary · " + today + " · China time"]
    for (const [name, entries] of Object.entries(groups)) {
      if (name === "Ideas") entries.reverse()
      else entries.sort((a, b) => (a.due ?? "z").localeCompare(b.due ?? "z"))
      lines.push("", name + " (" + entries.length + ")")
      for (const entry of entries.slice(0, 5)) {
        const date = entry.due && display(entry.due)
        const overdue = name === "To-dos" && date && instant(entry.due) < now
        const when = date ? (overdue ? "Overdue · " : "") + date + " · " : ""
        lines.push("• " + when + cut(entry.label, 104))
      }
      if (entries.length > 5) lines.push("… " + (entries.length - 5) + " more in your inbox")
    }
    if (hidden) lines.push("", hidden + " item(s) left on your Mac.")
    add("daily " + today, instant(today + "T00:00") + day, lines.join("\n"))
  }
  for (const name of ["To-dos", "Notices"]) {
    const notice = name === "Notices"
    for (const { due, label, key } of groups[name]) {
      if (!due) continue
      const start = instant(due) - (notice ? day : 0)
      if (now < start || now >= start + day) continue
      const title = notice ? "Upcoming notice" : "To-do due"
      add(key + due, start + day, title + " · " + display(due) + " China time\n" + cut(label, 500))
    }
  }
  return { seen, events }
}

export function initialize(dir, peer) {
  if (!/^[a-zA-Z0-9-]+$/.test(peer)) throw Error("Expected the Windows device name")
  const write = (name, data) => writeFileSync(join(dir, name), data, { mode: 0o600, flag: "wx" })
  const { publicKey, privateKey } = generateKeyPairSync("ed25519")
  write("signing.pem", privateKey.export({type:"pkcs8", format:"pem"}))
  write("sender.pem", publicKey.export({type:"spki", format:"pem"}))
  write("state.json", JSON.stringify({peer,seen:{},sent:{}}))
}

function taildrop(peer, filename, data) {
  const cli = "/usr/local/bin/tailscale"
  const result = spawnSync(cli, ["status", "--json"], {timeout:10000,encoding:"utf8"})
  if (result.status !== 0) return false
  const { Peer, Self, BackendState } = JSON.parse(result.stdout)
  const targets = Object.values(Peer).filter(p => p.HostName.toLowerCase() === peer.toLowerCase() &&
    p.UserID === Self.UserID && p.OS === "windows" && p.Online)
  if (BackendState !== "Running" || targets.length !== 1) return false
  const ip = targets[0].TailscaleIPs.find(v => /^100\.\d+\.\d+\.\d+$/.test(v))
  if (!ip) return false
  return spawnSync(cli, ["file", "cp", "--update-interval=0", "--name=" + filename, "-", ip + ":"],
    { input:data,timeout:45000 }).status === 0
}

export function tick({ dir, file, now, transfer = taildrop }) {
  const info = lstatSync(file)
  if (!info.isFile() || info.nlink !== 1 || info.size > 2**20 || info.uid !== process.getuid() ||
      (info.mode & 0o077) || lstatSync(dirname(file)).isSymbolicLink()) throw Error("Check private inbox")
  const statePath = join(dir, "state.json")
  const raw = readFileSync(statePath, "utf8")
  const state = JSON.parse(raw)
  const { seen, events } = plan(readFileSync(file,"utf8"), now, state.seen)
  state.seen = seen
  for (const [id, expires] of Object.entries(state.sent)) if (expires <= now) delete state.sent[id]
  let sent = 0, pending = 0
  for (const { id, text, expires } of events) {
    if (state.sent[id]) continue
    if (!safeText(text)) throw Error("Unsafe packet")
    const data = Buffer.from(JSON.stringify([id, now, expires, text]))
    const signature = sign(null, data, readFileSync(join(dir,"signing.pem"))).toString("base64")
    const packet = JSON.stringify({id,created:now,expires,text,signature})
    if (transfer(state.peer, "dot-inbox-v1-" + id + ".json", packet)) {
      state.sent[id] = expires
      sent++
    } else pending++
  }
  const next = JSON.stringify(state)
  if (next !== raw) {
    writeFileSync(statePath + ".next", next, {mode:0o600})
    renameSync(statePath + ".next", statePath)
  }
  return {sent,pending}
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const dir = join(homedir(), "Library/Application Support/Dot Inbox")
  const file = join(homedir(), "Dot/Inbox.md")
  if (process.argv[2] === "--initialize") initialize(dir,process.argv[3])
  else if (process.argv.length === 2) {
    const result = tick({dir,file,now:Date.now()})
    if (result.pending) process.exitCode = 2
  } else throw Error("Use --initialize HOST once, then run without arguments")
}
