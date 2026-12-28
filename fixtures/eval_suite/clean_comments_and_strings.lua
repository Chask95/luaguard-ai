-- goto label; x = 1 // 2; require("BadMod")
--[=[
getText("Missing_Key")
InventoryItemFactory.CreateItem("Base.Mug")
]=]
local msg = "not code: goto foo // bar getText('Nope')"
return msg
