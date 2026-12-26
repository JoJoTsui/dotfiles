local init = assert(io.popen([[""%PIXI_HOME%\bin\starship.exe" init cmd"]]))
local script = init:read("*a")
assert(init:close())

-- CMD strips the outer quotes passed by popen. Keep Starship's inner quotes
-- around its executable, including a home like A&B. Scope this to its script.
local function popen(command)
    return io.popen('"' .. command .. '"')
end
local env = setmetatable({io = {popen = popen}}, {__index = _G})
assert(load(script, "starship", "t", env))()
