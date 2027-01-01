import { win32 } from "node:path"

const providerID = "orca-minimax"
const modelID = "minimax-cn/DeepSeek-Flash"

export default {
  id: "dotfiles.orca-minimax",
  async setup(ctx) {
    const { ORCA_STRUCTURED_SESSION, ORCA_APP_VERSION, OPENCODE_CLIENT, USERPROFILE } = process.env
    const discovery = ORCA_APP_VERSION && OPENCODE_CLIENT === "acp"
    const bot = USERPROFILE && win32.join(USERPROFILE, ".orca", "bots", "feishu-dispatch")
    if (!ORCA_STRUCTURED_SESSION && !discovery && (!bot || win32.relative(bot, ctx.location.directory) !== "")) return

    let registered = false
    await ctx.provider.transform(editor => {
      registered = false
      const catalog = editor.get("minimax-cn")?.models.get("DeepSeek-Flash")
      if (catalog?.name !== "DeepSeek V4.1 Flash 1214" || editor.get(providerID)) return
      const { name, type, family, time, cost, limit, capabilities, status } = catalog
      editor.add({
        info: {
          id: providerID, name: "MiniMax via Magpie", activation: "enabled",
          package: "@opencode/ai/providers/openai-compatible",
          settings: { baseURL: "http://127.0.0.1:3425/v1" },
        },
        models: [{
          providerID, id: modelID, modelID, name, type, family, time, cost, limit, capabilities, status,
          enabled: true,
          settings: { reasoningEffort: "max" },
          variants: ["low", "high", "max"].map(id => ({ id, settings: { reasoningEffort: id } })),
        }],
      })
      registered = true
    })
    await ctx.model.transform(editor => {
      if (registered && editor.get(providerID, modelID)) editor.default.set(providerID, modelID)
    })
  },
}
