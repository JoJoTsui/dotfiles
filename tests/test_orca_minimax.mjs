import assert from "node:assert/strict"
import test from "node:test"
import plugin from "../deployment/orca/orca-minimax.js"

const providerID = "orca-minimax"
const modelID = "minimax-cn/DeepSeek-Flash"
const source = {
  name: "DeepSeek V4.1 Flash 1214", type: "chat", status: "active", time: { released: 1797206400000 },
  cost: [], limit: { context: 1000000, output: 393216 }, capabilities: { tools: true }, family: "deepseek-flash",
  settings: { baseURL: "https://do-not-inherit.invalid" }, headers: { custom: "do-not-inherit" },
}

async function launch(t, env, template = source, conflict = false, directory = "C:\\repo") {
  const before = process.env
  process.env = { ...env }
  t.after(() => { process.env = before })
  const selection = { provider: "opencode-go", model: "other" }
  const providers = new Map([["minimax-cn", { models: new Map([["DeepSeek-Flash", template]]) }]])
  if (conflict) providers.set(providerID, { models: new Map() })
  let created
  await plugin.setup({
    location: { directory },
    provider: { transform(edit) {
      edit({
        get: id => providers.get(id),
        add({ info, models }) {
          assert.ok(!providers.has(info.id))
          providers.set(info.id, { models: new Map(models.map(m => [m.id, m])) })
          created = { info, models }
        },
      })
    } },
    model: { transform(edit) {
      edit({
        get: (provider, model) => providers.get(provider)?.models.get(model),
        default: { set(provider, model) { Object.assign(selection, { provider, model }) } },
      })
    } },
  })
  return { created, selection }
}

test("new Orca OpenCode chats use MiniMax DeepSeek with Max on the local gateway", async t => {
  const { created, selection } = await launch(t, { ORCA_STRUCTURED_SESSION: "1" })
  assert.deepEqual(selection, { provider: providerID, model: modelID })
  assert.equal(created.info.settings.baseURL, "http://127.0.0.1:3425/v1")
  assert.equal(created.models.length, 1)
  const [model] = created.models
  assert.equal(model.name, source.name)
  assert.equal(model.modelID, modelID)
  assert.equal(model.settings.reasoningEffort, "max")
  assert.ok(model.variants.some(v => v.id === "max" && v.settings.reasoningEffort === "max"))
  assert.doesNotMatch(JSON.stringify(created), /do-not-inherit|apiKey|authorization/i)
})

test("standalone OpenCode keeps its default", async t => {
  const { selection, created } = await launch(t, {})
  assert.equal(created, undefined)
  assert.deepEqual(selection, { provider: "opencode-go", model: "other" })
})

test("the Feishu bot's model probe finds MiniMax before a chat exists", async t => {
  const env = { USERPROFILE: "C:\\Users\\Test", OPENCODE_CLIENT: "acp" }
  const bot = "c:/users/test/.orca/bots/feishu-dispatch"
  const { selection } = await launch(t, env, source, false, bot)
  assert.deepEqual(selection, { provider: providerID, model: modelID })
  const other = await launch(t, env, source, false, bot + "-other")
  assert.equal(other.created, undefined)
})

test("an Orca terminal without a structured chat keeps its OpenCode default", async t => {
  for (const env of [
    { ORCA_APP_VERSION: "1.4.326", ORCA_CLI_COMMAND: "orca.exe", ORCA_OPENCODE_AGENT: "opencode" },
    { OPENCODE_CLIENT: "acp", OPENCODE_ENABLE_QUESTION_TOOL: "false" },
  ]) assert.equal((await launch(t, env)).created, undefined)
})

test("Orca refreshes its ACP catalog independently of the chat process", async t => {
  const env = { ORCA_APP_VERSION: "1.4.326", OPENCODE_CLIENT: "acp", OPENCODE_ENABLE_QUESTION_TOOL: "false" }
  const { selection } = await launch(t, env)
  assert.deepEqual(selection, { provider: providerID, model: modelID })
})

test("a changed catalog or an existing provider cannot silently redirect the default", async t => {
  for (const [template, conflict] of [[{ ...source, name: "DeepSeek Next" }, false], [source, true]]) {
    const { selection, created } = await launch(t, { ORCA_STRUCTURED_SESSION: "1" }, template, conflict)
    assert.equal(created, undefined)
    assert.deepEqual(selection, { provider: "opencode-go", model: "other" })
  }
})
