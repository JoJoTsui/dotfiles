import { spawnSync } from "node:child_process"
import { createHash, randomBytes } from "node:crypto"
import { existsSync, lstatSync, readFileSync } from "node:fs"
import { homedir } from "node:os"
import { join } from "node:path"

const bot = join(homedir(), ".orca/bots/feishu-dispatch")
const documentTarget = /^(?:[a-zA-Z0-9]+|https:\/\/(?:[\w-]+\.)*(?:feishu\.cn|larksuite\.com|larkoffice\.com)\/(?:docx|wiki)\/[a-zA-Z0-9]+(?:[?#][^\s]*)?)$/
const readJson = file => JSON.parse(readFileSync(file, "utf8"))
const sensitive = /password|passwd|credential|secret|token|bearer|(?:api|access|private)[ _-]?key|authorization|\.env\b|:\/\/[^\s/]+@|密码|密钥|私钥|令牌|验证码|凭据/i

function run(file, args, input = "", timeout = 30_000) {
  const child = spawnSync(file, args, { input, timeout, windowsHide: true, encoding: "utf8" })
  if (child.error || child.status !== 0) throw new Error()
  return JSON.parse(child.stdout)
}

function feishu(text) {
  const cli = process.env.ORCA_CLI_COMMAND || (process.platform === "win32"
    ? join(process.env.LOCALAPPDATA, "Programs/Orca/resources/bin/orca.exe")
    : process.platform === "darwin" ? "orca" : "orca-ide")
  const local = ["--environment", "local", "--json"]
  const identity = readJson(join(bot, "bot.json"))
  const list = run(cli, ["bot", "list", ...local])
  if (identity.name !== "Feishu Dispatch" || typeof identity.id !== "string" || !identity.id ||
      list.ok !== true || !Array.isArray(list.result.bots)) return { state: "unavailable" }
  const matches = list.result.bots.filter(item => item.name === identity.name)
  const [current] = matches
  if (matches.length !== 1 || current.id !== identity.id || current.paused !== false ||
      !Array.isArray(current.linked) || current.linked.length !== 1 ||
      typeof current.linked[0] !== "string" || !/^(?:Feishu|Lark)\b/i.test(current.linked[0])) {
    return { state: "unavailable" }
  }
  try {
    const post = run(cli, ["bot", "post", "--bot", identity.name, "--to", "owner", "--text-file", "-", ...local], text)
    const target = post.result
    if (post.ok === true && target?.status === "queued" && target.source === "lark" &&
        typeof target.place === "string" && target.place.trim()) return { state: "queued" }
  } catch {}
  return { state: "unknown" }
}

function dot(request) {
  const folder = join(bot, ".opencode")
  const helper = join(folder, "dot-mail.mjs")
  const binding = readJson(join(folder, "dot-mail.json"))
  const owner = readJson(join(folder, "owner-dispatch.json"))
  // Node resolves a helper symlink before looking up the adjacent mail binding.
  if (!lstatSync(helper).isFile()) return { state: "unavailable" }
  const installed = readFileSync(helper)
  const digest = createHash("sha256").update(installed).digest("hex")
  if (typeof owner.ownerSessionSha256 !== "string" || !/^[a-f0-9]{64}$/.test(owner.ownerSessionSha256) ||
      binding.ownerSessionSha256 !== owner.ownerSessionSha256 || binding.helperSha256 !== digest ||
      !installed.equals(readFileSync(new URL("./dot-mail.mjs", import.meta.url)))) {
    return { state: "unavailable" }
  }
  const { receipt, op } = request
  try {
    const result = run(process.execPath, [helper], JSON.stringify(request), op === "send" ? 210_000 : 60_000)
    const allowed = ["declined", "approval", "unavailable", "replied", op === "send" ? "sent" : "pending"]
    if (Object.keys(result).length === 1 && allowed.includes(result.state)) return { state: result.state, receipt }
  } catch {}
  return { state: "unknown", receipt }
}

function lark(args) {
  const binary = process.platform === "win32" ? "lark-cli.exe" : "lark-cli"
  const installed = join(homedir(), ".local/bin", binary)
  const result = spawnSync(existsSync(installed) ? installed : binary, args, {
    encoding: "utf8", windowsHide: true, timeout: 60_000, maxBuffer: 16 * 1024 * 1024,
    env: { ...process.env, LARKSUITE_CLI_NO_UPDATE_NOTIFIER: "1", LARKSUITE_CLI_NO_SKILLS_NOTIFIER: "1" },
  })
  if (result.error?.code === "ENOENT") return { state: "setup-required" }
  if (result.status !== 0) {
    const { error } = JSON.parse(result.stderr)
    if (error?.subtype === "not_configured") return { state: "setup-required" }
    if (error?.type === "authentication") return { state: "login-required" }
    if (error?.type === "authorization") return { state: "permission-required" }
    return { state: "unavailable" }
  }
  const { ok, identity, data } = JSON.parse(result.stdout)
  const valid = args[0] === "docs" ? typeof data?.document?.content === "string" : Array.isArray(data?.messages)
  if (ok !== true || identity !== "user" || !valid) return { state: "unavailable" }
  return { state: "read", data }
}

function main([route, option, ...extra]) {
  if (extra.length) return { state: "invalid" }
  if (route === "doc" && option && documentTarget.test(option)) {
    return lark(["docs", "+fetch", "--as", "user", "--doc", option, "--doc-format", "markdown"])
  }
  if (route === "history" && /^oc_[a-zA-Z0-9_-]+$/.test(option)) {
    return lark(["im", "+chat-messages-list", "--as", "user", "--chat-id", option, "--page-size", "20", "--no-reactions"])
  }
  if (route === "search" && option?.trim() && !/\p{Cc}/u.test(option)) {
    return lark(["im", "+messages-search", "--as", "user", "--query", option, "--page-size", "20", "--no-reactions"])
  }
  if (route === "dot-status" && /^[a-f0-9]{16}$/.test(option)) return dot({ op: "status", receipt: option })
  const feishuPost = route === "feishu" && option === undefined
  const host = option ?? "windows"
  if (!feishuPost && (route !== "dot" || !["windows", "mac"].includes(host))) return { state: "invalid" }
  let text
  try { text = new TextDecoder("utf-8", { fatal: true }).decode(readFileSync(0)).replace(/\r?\n$/, "") }
  catch { return { state: "invalid" } }
  if (!text.trim() || sensitive.test(text) || text.includes("\0")) return { state: "invalid" }
  if (feishuPost) return feishu(text)
  if (/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/u.test(text)) return { state: "invalid" }
  return dot({ op: "send", receipt: randomBytes(8).toString("hex"), host, task: text })
}

if (process.argv.length === 3 && process.argv[2] === "--help") {
  console.log(`node deployment/orca/outbound.mjs feishu             Post to your paired Feishu DM
node deployment/orca/outbound.mjs dot [windows|mac]  Email one task to your bound Dot
node deployment/orca/outbound.mjs dot-status RECEIPT  Check for a reply without sending
node deployment/orca/outbound.mjs doc URL_OR_ID       Read a Feishu or Lark document
node deployment/orca/outbound.mjs history CHAT_ID     Read up to 20 recent messages
node deployment/orca/outbound.mjs search "WORDS"      Search up to 20 matching messages

Pipe UTF-8 text on stdin for sends. Keep Dot tasks on one line. Windows is the default.
Queued means Orca accepted the message. A reply alone cannot prove task completion.
Do not retry an uncertain send. Check Feishu or Gmail before sending again.`)
} else {
  let result
  try { result = main(process.argv.slice(2)) } catch { result = { state: "unavailable" } }
  console.log(JSON.stringify(result))
  if (!["queued", "sent", "pending", "replied", "read"].includes(result.state)) process.exitCode = 1
}
