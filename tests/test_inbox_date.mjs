import assert from "node:assert/strict"
import test from "node:test"
import { inboxDate } from "../deployment/orca/inbox-date.mjs"

const parse = text => inboxDate(text, "2027-01-02")

test("calendar dates and clocks use China wall time, defaulting to 09:00 only for date-only items", () => {
  assert.equal(parse("I need to return the atlas by 2027-01-02 09:49 (TEST)."), "2027-01-02T09:49")
  assert.equal(parse("Library closed on 2027-01-07."), "2027-01-07T09:00")
  assert.equal(parse("The reading room will close early on January 8, 2027 (ROOM02)."), "2027-01-08T09:00")
  assert.equal(parse("Call by Jan 8 at 3 pm"), "2027-01-08T15:00")
  assert.equal(parse("2027年1月5日14:30开会"), "2027-01-05T14:30")
  assert.equal(parse("1月10日闭馆"), "2027-01-10T09:00")
})

test("relative days stay anchored to first observation across weeks and year boundaries", () => {
  assert.equal(parse("交稿 今天 14:00"), "2027-01-02T14:00")
  assert.equal(parse("I need to buy milk tomorrow at 12 AM"), "2027-01-03T00:00")
  assert.equal(parse("The office closes Friday at 12:15 PM."), "2027-01-08T12:15")
  assert.equal(parse("下周一下午三点开会"), "2027-01-04T15:00")
  assert.equal(parse("明天早上八点半交稿"), "2027-01-03T08:30")
  assert.equal(parse("明天上午十点一刻"), "2027-01-03T10:15")
  assert.equal(parse("大后天下午三点三刻"), "2027-01-05T15:45")
  assert.equal(parse("明天上午九点零五分"), "2027-01-03T09:05")
  assert.equal(parse("周日下午3:30开会"), "2027-01-03T15:30")
  assert.equal(parse("明天下午3点30开会"), "2027-01-03T15:30")
  assert.equal(parse("Friday at noon"), "2027-01-08T12:00")
  assert.equal(parse("Due today at 1:30 p.m."), "2027-01-02T13:30")
  assert.equal(parse("后天晚上七点十五分到场"), "2027-01-04T19:15")
  assert.equal(parse("本周一下午2点"), "2026-12-28T14:00")
  assert.equal(inboxDate("明天交报告", "2027-12-31"), "2028-01-01T09:00")
  assert.equal(inboxDate("Return by Jan 1", "2027-12-31"), "2028-01-01T09:00")
})

test("undated, invalid, conflicting or ambiguous requests stay unscheduled", () => {
  for (const note of [
    "I need to return the green atlas (MAP03).", "我有个想法，办一场社区旧书交换会（SWAP02）。",
    "Call Pat at 3pm", "Remind me next week", "Due on 01/02/2027", "2027-02-29", "February 31, 2027",
    "2027-04-00", "明天25点", "tomorrow 24:00", "2027-02-07 10:61", "today 00pm",
    "Tomorrow at 3", "2027-01-02 09:8", "明天上午", "明天凌晨二十五点", "今天八点六十分",
    "January 8–10, 2027", "2027-01-01 to 2027-01-08", "Friday or tomorrow", "明天到后天",
    "明天上午13点", "明天中午十一点半至下午一点", "2027-01-05 10:00-12:00", "tomorrow at 3:30 or 4",
    "tomorrow 9-11 am", "明天下午三到五点", "明天上午10点到下午2点",
    "2027-01-07 09:00 UTC", "tomorrow at 2pm EST", "2027-01-02T10:00Z",
  ]) assert.equal(parse(note), null, note)
})
