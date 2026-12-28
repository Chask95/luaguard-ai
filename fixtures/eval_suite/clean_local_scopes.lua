Mod = Mod or {}
local function helper(x, y)
    local total = x + y
    Mod.lastTotal = total
    for i = 1, 3 do
        total = total + i
    end
    return total
end
return helper
