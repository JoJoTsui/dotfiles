import { execFile } from "node:child_process"
import { createHash } from "node:crypto"
import { readFile } from "node:fs/promises"
import { isAbsolute, join } from "node:path"
import { promisify } from "node:util"

export default {
  id: "feishu-herdr-status",
  async setup(ctx) {
    if (process.platform !== "win32") return
    const config = join(ctx.location.directory, ".opencode", "herdr-status.json")
    await ctx.tool.transform((editor) => {
      editor.add({
        name: "herdr_status",
        description: "Check T9K agent sessions and Herdr progress. Returns live UTC counts and pane states. No arguments.",
        input: { type: "object", properties: {}, additionalProperties: false },
        options: { codemode: false },
        async execute(input, { signal }) {
          if (Object.keys(input).length) throw new Error("herdr_status takes no arguments")
          const { directory, hashes } = JSON.parse(await readFile(config, "utf8"))
          if (!isAbsolute(directory)) throw new Error("Set an absolute monitor directory")
          for (const file of ["status.cmd", "snapshot.sh"]) {
            const bytes = await readFile(join(directory, file))
            if (createHash("sha256").update(bytes).digest("hex") !== hashes[file]) {
              throw new Error("Monitor changed. Ask the owner to review it before use.")
            }
          }
          try {
            const { stdout } = await promisify(execFile)(
              join(process.env.SystemRoot, "System32", "cmd.exe"),
              ["/d", "/c", ".\\status.cmd"],
              { cwd: directory, signal, windowsHide: true, timeout: 30000 }
            )
            if (stdout.trim()) return { content: stdout.trim() }
          } catch (error) {
            if (signal?.aborted) throw error
          }
          throw new Error("Live T9K status unavailable. Check the SSH tunnel and Herdr session.")
        },
      })
    })
  },
}
