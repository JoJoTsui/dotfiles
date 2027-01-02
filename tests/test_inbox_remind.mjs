import { test } from "node:test"
import assert from "node:assert/strict"
import { mkdtempSync, readFileSync, rmSync, writeFileSync, mkdirSync, existsSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { plan, initialize, tick } from "../deployment/orca/inbox-remind.mjs"
import { receive } from "../deployment/orca/inbox-receive.mjs"

const inbox = `# Inbox
## To-dos
- [ ] Return book by 2027-01-02 09:20
- [x] Finished by 2027-01-02 09:20
- [ ] Call aunt
## Notices
- Office closes on 2027-01-03 at 09:20
- 会议改到2027-01-05
## Ideas
- Borrow a printer
## Completed
- Call dentist on 2027-01-02
`
const at = stamp => Date.parse("2027-01-" + stamp + ":00+08:00")

test("China 09:00 summary includes each category, no checked items or private contents", () => {
  const mixed = inbox.replace("Call aunt", "Call aunt\n- [ ] 保密材料\n- [ ] private HEALTHREPORT\n- [ ] https://example.com")
  assert.equal(plan(mixed, at("02T08:59")).events.length, 0)
  const [digest] = plan(mixed, at("02T09:00")).events
  assert.match(digest.text, /Daily summary.*2027-01-02/)
  assert.match(digest.text, /To-dos.*2[\s\S]*Return book[\s\S]*Call aunt/)
  assert.match(digest.text, /Notices.*2[\s\S]*会议/)
  assert.match(digest.text, /Ideas.*1[\s\S]*Borrow/)
  assert.doesNotMatch(digest.text, /Finished|dentist|保密|HEALTHREPORT|example.com/)
  assert.equal(plan(mixed, at("02T12:03")).events[0].id, digest.id)
})

test("to-do at deadline and notice exactly 24 hours beforehand, including 09:00 defaults", () => {
  assert.equal(plan(inbox, at("02T09:19")).events.length, 1)
  const due = plan(inbox, at("02T09:20")).events
  assert.equal(due.length, 3)
  assert.match(due[1].text, /To-do due[\s\S]*Return book/)
  assert.match(due[2].text, /Upcoming notice[\s\S]*2027-01-03 09:20/)
  assert.equal(new Set(due.map(e => e.id)).size, 3)
  assert.equal(plan(inbox, at("02T18:00")).events[2].id, due[2].id)
  assert.ok(!plan(inbox, at("03T10:00")).events.some(e => e.id === due[2].id))
  const noTime = inbox.replace("Call aunt","Call aunt on 2027-01-04")
  assert.equal(plan(noTime, at("04T08:59")).events.length, 0)
  assert.equal(plan(noTime, at("04T09:00")).events.length, 3)
})

test("first encounter anchors tomorrow across midnight, overdue items and undated items stay in summaries", () => {
  const notes = inbox.replace("2027-01-02 09:20", "tomorrow at 10:20").replace("2027-01-03 at 09:20", "2026-12-31 at 09:20")
  const { seen } = plan(notes, at("02T23:59"))
  const next = plan(notes, at("03T10:20"), seen)
  assert.equal(next.events.length, 2)
  assert.match(next.events[1].text, /2027-01-03 10:20/)
  const later = plan(notes, at("08T11:00"), next.seen)
  assert.equal(later.events.length, 1)
  assert.match(later.events[0].text, /overdue/i)
  assert.doesNotMatch(later.events[0].text,/Office closes/)
  assert.equal(plan(notes.replace("[ ] Return","[x] Return"), at("03T10:20"), seen).events.length, 1)
})

test("explicit opt-outs stay on the Mac even if a local edit bypasses inbound filtering", () => {
  for (const note of ["do not send to Feishu", "local only", "don't post this", "不要发到飞书", "别推送", "不发送"]) {
    const {events} = plan("## To-dos\n- [ ] 2027-01-02 09:00 SAFELOCAL " + note, at("02T09:01"))
    assert.equal(events.length, 1, note)
    assert.doesNotMatch(events[0].text, /SAFELOCAL/)
  }
})

test("long summaries keep counts and fit in the signed receiver limit", () => {
  const lines = ["To-dos","Notices","Ideas"].map(section =>
    "## " + section + "\n" + Array.from({length:9},(_,i)=>"- " + i + " 长".repeat(120)).join("\n"))
  const [message] = plan(lines.join("\n"), at("02T09:00")).events
  assert.match(message.text,/To-dos \(9\)/)
  assert.ok(message.text.length <= 2600)
  assert.ok(!message.text.includes("Inbox.md"))
})

test("simulated homes pass signed notifications once, retry offline and preserve sender privacy", {skip: process.platform === "win32"}, async t => {
  const dir = mkdtempSync(join(tmpdir(),"inbox-dm-"))
  t.after(() => rmSync(dir,{recursive:true,force:true}))
  const downloads = join(dir,"downloads"), stateDir = join(dir,"receipts"), file = join(dir,"Inbox.md")
  mkdirSync(downloads)
  writeFileSync(file,inbox,{mode:0o600})
  initialize(dir,"conundrum")
  const publicKey = readFileSync(join(dir,"sender.pem"),"utf8")
  const now = at("02T09:20")
  const sent = []
  const opts = {dir,file,now,transfer:() => false}
  assert.equal(tick(opts).sent,0)
  const transfer = (peer, name, packet) => {
    assert.equal(peer,"conundrum")
    writeFileSync(join(downloads,name),packet)
    return true
  }
  assert.equal(tick({...opts,transfer}).sent,3)
  assert.equal(tick({...opts,transfer}).sent,0)
  const recv = {downloads,stateDir,now,publicKey,post:text=>{sent.push(text);return "queued"}}
  await receive(recv)
  await receive(recv)
  assert.equal(sent.length,3)
  assert.equal(new Set(sent).size,3)
  assert.ok(sent.every(x=>x.startsWith("Dot Inbox · ")))
  assert.equal(readFileSync(file,"utf8"),inbox)
  assert.doesNotMatch(readFileSync(join(dir,"state.json"),"utf8"),/aunt|Return book|Office/)
  assert.ok(existsSync(join(dir,"sender.pem")))
})
