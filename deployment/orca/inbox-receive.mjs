import { spawnSync } from "node:child_process"
import { createPublicKey, verify } from "node:crypto"
import { existsSync, lstatSync, mkdirSync, readFileSync, readdirSync, realpathSync, renameSync, unlinkSync, writeFileSync } from "node:fs"
import { homedir } from "node:os"
import { dirname, join } from "node:path"
import { fileURLToPath, pathToFileURL } from "node:url"

const forbidden = /[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}@＠<>\[\]`*#]|:\/\/|www\.|\b[a-z0-9-]+\.[a-z]{2,}\b|\b(?:mailto|javascript|data):/iu
const sensitive = /password|passwd|credential|secret|token|bearer|(?:api|access|private)[ _-]?key|authorization|\.env\b|密码|密钥|私钥|令牌|验证码|凭据/i
const privateNote = /\b(?:private(?:ly)?|personal|confidential|between (?:us|you and me)|off the record|keep (?:it|this|that) to yourself|drafts?)\b|私信|隐私|私密|保密|机密|私聊|草稿|起草|仅本地|只在本[机地]/i

export function safeText(text) {
  return typeof text === "string" && !!text.trim() && [...text].length <= 2600 &&
    !forbidden.test(text.replaceAll("\n", " ")) && !sensitive.test(text) && !privateNote.test(text)
}

function contents(path) {
  const info = lstatSync(path)
  if (info.isFile() && info.nlink === 1 && info.size <= 32768) return readFileSync(path)
}

function authenticated(raw, id, key, now) {
  const item = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(raw))
  const { created, expires, text, signature } = item
  if (item.id !== id || Object.keys(item).length !== 5 ||
      !Number.isSafeInteger(created) || !Number.isSafeInteger(expires) ||
      created > now + 120000 || expires <= created || expires - created > 36 * 3600000 ||
      !safeText(text) || !text.startsWith("Dot Inbox · ") ||
      typeof signature !== "string" || !/^[A-Za-z0-9+/]{86}==$/.test(signature)) return
  const bytes = Buffer.from(JSON.stringify([id, created, expires, text]))
  if (verify(null, bytes, key, Buffer.from(signature, "base64"))) return item
}

function deliver({ id, text }, stateDir, post, now) {
  const receipt = join(stateDir, id + ".json")
  const claim = join(stateDir, id + ".pending")
  // An interrupted call can have reached Feishu. Leave its pending claim for manual review.
  try {
    writeFileSync(claim, JSON.stringify({ state: "unknown", at: now }), { flag: "wx", mode: 0o600 })
  } catch (error) {
    if (error.code === "EEXIST") return
    throw error
  }
  if (existsSync(receipt)) {
    const { state, at } = JSON.parse(readFileSync(receipt))
    if (state !== "unavailable" || !Number.isSafeInteger(at) || now - at < 60000) {
      unlinkSync(claim)
      return state
    }
  }
  let state = "unknown"
  try {
    const result = post(text)
    if (result === "queued" || result === "unavailable") state = result
  } catch {}
  writeFileSync(claim, JSON.stringify({ state, at: now }))
  renameSync(claim, receipt)
  return state
}

export function receive({ downloads, stateDir, publicKey, post, now = Date.now() }) {
  const key = createPublicKey(publicKey)
  if (key.asymmetricKeyType !== "ed25519" || !Number.isSafeInteger(now)) throw Error("Invalid receiver settings")
  mkdirSync(stateDir, { recursive: true, mode: 0o700 })
  let errors = 0
  for (const name of readdirSync(downloads)) {
    const match = /^dot-inbox-v1-([a-f0-9]{64})(?: \([0-9]+\))?\.json$/.exec(name)
    if (!match) continue
    const path = join(downloads, name)
    let raw, item
    try {
      raw = contents(path)
      if (raw) item = authenticated(raw, match[1], key, now)
    } catch { continue }
    if (!item) continue
    try {
      if (item.expires <= now || deliver(item, stateDir, post, now) === "queued") {
        if (contents(path)?.equals(raw)) unlinkSync(path)
      }
    } catch { errors++ }
  }
  if (errors) throw Error("Check private receipt directory")
}

const directory = dirname(fileURLToPath(import.meta.url))
function send(text) {
  const child = spawnSync(process.execPath, [join(directory, "outbound.mjs"), "feishu"], {
    input: text, encoding: "utf8", timeout: 80000, windowsHide: true,
  })
  if (child.error || child.signal) return "unknown"
  const { state } = JSON.parse(child.stdout)
  if (child.status === 0 && state === "queued") return state
  return child.status === 1 && state === "unavailable" ? state : "unknown"
}

if (process.argv[1] && existsSync(process.argv[1]) && pathToFileURL(realpathSync(process.argv[1])).href === import.meta.url) {
  const watch = process.argv[2] === "--watch"
  if (process.argv.length !== (watch ? 3 : 2)) process.exit(2)
  const settings = {
    downloads: join(homedir(), "Downloads"), stateDir: join(directory, "receipts"),
    publicKey: readFileSync(join(directory, "sender.pem"), "utf8"), post: send,
  }
  function scan() {
    try { receive(settings) } catch {
      console.error("Dot Inbox receiver unavailable")
      if (!watch) process.exitCode = 1
    }
  }
  scan()
  if (watch) setInterval(scan, 10000)
}
