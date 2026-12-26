local M = {}

function M:peek(job)
	local script = rt.path.config_dir:join("plugins/dotfiles-office.yazi/preview.py")
	local output = Command("python3"):arg({ "-I", "-S", tostring(script), tostring(job.file.path) }):output()
	if not output or not output.status.success or output.stdout == "" then
		return require("file"):peek(job)
	end

	local lines = ui.lines(output.stdout, {
		ansi = false,
		tab_size = rt.preview.tab_size,
		wrap = rt.preview.wrap,
		width = job.area.w,
	})
	local last = math.max(0, #lines - job.area.h)
	if job.skip > last then
		return ya.emit("peek", { last, only_if = job.file.url, upper_bound = true })
	end
	local page = {}
	for i = job.skip + 1, math.min(#lines, job.skip + job.area.h) do
		page[#page + 1] = lines[i]
	end
	ya.preview_widget(job, ui.Text(page):area(job.area))
end

function M:seek(job)
	require("code"):seek(job)
end

return M
