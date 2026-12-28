require("OptionalCompanionMod/Helper")

HudTracker = HudTracker or {}

local function updateHud()
    local label = getText("UI_Tracker_MissingKey")
    local item = InventoryItemFactory.CreateItem("Base.GolfBall")
    counter = 1
    local sq = getCell():getGridSquare(6000, 6240, 0)
    getSpecificPlayer(0):getStats():getEndurance()
    for i = 1, 3 do
        print(label, item, sq, i)
    end
end

Events.OnTick.Add(updateHud)
Events.OnTick.Add(updateHud)
