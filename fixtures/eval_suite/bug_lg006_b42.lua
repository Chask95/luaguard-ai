local function spawn()
    local item = InventoryItemFactory.CreateItem("Base.Axe")
    getSpecificPlayer(0):getInventory():AddItem(item)
end
