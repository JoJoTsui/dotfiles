import assert from "node:assert/strict"
import { spawnSync } from "node:child_process"
import { generateKeyPairSync, randomBytes, sign } from "node:crypto"
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, symlinkSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import test from "node:test"
import { receive, safeText } from "../deployment/orca/inbox-receive.mjs"

const text = "Dot Inbox · 2027-01-07 09:00\n- 明天闭馆。\nIdeas · A reading room"
function fixture(t) {
  const home = mkdtempSync(join(tmpdir(), "dot DM-"))
  t.after(() => rmSync(home, { recursive: true, force: true }))
  const downloads = join(home, "Downloads")
  mkdirSync(downloads)
  const stateDir = join(home, "receipts")
  const { privateKey, publicKey } = generateKeyPairSync("ed25519")
  const now = Date.now()
  function packet(fields = {}) {
    const item = { id: randomBytes(32).toString("hex"), created: now, expires: now + 600_000, text, ...fields }
    const data = Buffer.from(JSON.stringify([item.id, item.created, item.expires, item.text]))
    return { ...item, signature: sign(null, data, privateKey).toString("base64") }
  }
  function drop(item, suffix = "") {
    const path = join(downloads, "dot-inbox-v1-" + item.id + suffix + ".json")
    writeFileSync(path, JSON.stringify(item))
    return path
  }
  const calls = []
  const settings = {
    downloads, stateDir, now, publicKey: publicKey.export({ type: "spki", format: "pem" }),
    post(value) { calls.push(value); return "queued" },
  }
  return { home, packet, drop, calls, settings, run: overrides => receive({ ...settings, ...overrides }) }
}

test("authenticated single delivery, atomic claim, and Taildrop replay suppression", t => {
  const { packet, drop, calls, run, settings } = fixture(t)
  const item = packet()
  const original = drop(item)
  run({ post(value) { calls.push(value); run(); return "queued" } })
  assert.equal(existsSync(original), false)
  const duplicate = drop(item, " (1)")
  run()
  assert.equal(existsSync(duplicate), false)
  assert.deepEqual(calls, [text])
  const receipt = join(settings.stateDir, item.id + ".json")
  assert.deepEqual(JSON.parse(readFileSync(receipt)), { state: "queued", at: settings.now })
})

test("refuse tampering, wrong sender, renamed, unsafe, oversized and unrelated files", t => {
  const { packet, drop, run, settings, calls } = fixture(t)
  const good = packet()
  const stranger = fixture(t)
  const files = [
    drop({ ...packet(), text: text + "!" }), drop(stranger.packet()),
    drop({ ...good, recipient: "other" }), drop({ ...packet(), signature: "" }),
    drop(packet({ text: "wrong prefix" })), drop(packet({ expires: settings.now + 36 * 3600_000 + 1 })),
    drop(packet({ created: settings.now + 120_001 })), drop(packet({ text: text + " https://example.org" })),
    drop(packet({ text: text + "e".repeat(33000) })),
  ]
  const other = join(settings.downloads, "unrelated.json")
  writeFileSync(other, JSON.stringify(packet()))
  const mismatch = drop(packet())
  writeFileSync(mismatch, JSON.stringify(packet()))
  const broken = drop(packet())
  writeFileSync(broken, "{")
  if (process.platform !== "win32") {
    const target = join(settings.downloads, "dot-inbox-v1-" + JSON.parse(readFileSync(other)).id + ".json")
    symlinkSync(other, target)
    files.push(target)
  }
  const stale = drop(packet({ created: settings.now - 4000, expires: settings.now }))
  run()
  assert.deepEqual(calls, [])
  assert.equal(existsSync(stale), false)
  for (const path of [...files, other, mismatch, broken]) assert.equal(existsSync(path), true)
})

test("a definite offline failure gets a delayed retry, an uncertain send never does", t => {
  const { packet, drop, run, settings, calls } = fixture(t)
  const path = drop(packet())
  run({ post() { return "unavailable" } })
  run({ now: settings.now + 10000 })
  assert.equal(existsSync(path), true)
  assert.deepEqual(calls, [])
  run({ now: settings.now + 61000 })
  assert.deepEqual(calls, [text])
  for (const post of [() => "unknown", () => { throw Error("untrusted diagnostic") }]) {
    drop(packet())
    run({ post })
    run({ now: settings.now + 90000 })
  }
  assert.deepEqual(calls, [text])
  assert.equal(readdirSync(settings.stateDir).length, 3)
})

test("a file replaced during post is left alone", t => {
  const { packet, drop, run } = fixture(t)
  const path = drop(packet())
  run({ post() { writeFileSync(path, "someone else's file"); return "queued" } })
  assert.equal(readFileSync(path, "utf8"), "someone else's file")
})

test("plain notifications exclude credentials, private markers, mentions, URLs and markup", () => {
  assert.ok(safeText(text))
  assert.ok(safeText("🍎".repeat(2600)))
  for (const unsafe of ["", " ", "x".repeat(2601), "@all", "a\rb", "x\u202ey", "密码", "api-key", "test.io", "https://fake",
    "keep this between us", "保密", "<at>", "[link]", "**bold**", "# test", "secret", "draft", "私信"]) {
    assert.equal(safeText(unsafe), false, unsafe)
  }
})

test("CLI invokes only the sibling owner helper with literal stdin and emits no message text", t => {
  const { home, drop, packet, settings } = fixture(t)
  const cmd = join(home, "inbox-receive.mjs")
  copyFileSync(new URL("../deployment/orca/inbox-receive.mjs", import.meta.url), cmd)
  writeFileSync(join(home, "sender.pem"), settings.publicKey)
  writeFileSync(join(home, "outbound.mjs"), `
    import { readFileSync, writeFileSync } from "node:fs"
    writeFileSync(new URL("calls", import.meta.url), JSON.stringify([process.argv.slice(2), readFileSync(0, "utf8")]))
    console.error("sensitive diagnostics")
    console.log('{"state":"queued"}')
  `)
  const item = packet()
  drop(item)
  const result = spawnSync(process.execPath, [cmd], {
    cwd: home, encoding: "utf8", timeout: 10000,
    env: { HOME: home, USERPROFILE: home, SystemRoot: process.env.SystemRoot },
  })
  assert.equal(result.status, 0)
  assert.equal(result.stderr, "")
  assert.ok(!result.stdout.includes("明天"))
  assert.deepEqual(JSON.parse(readFileSync(join(home, "calls"))), [["feishu"], text])
})
