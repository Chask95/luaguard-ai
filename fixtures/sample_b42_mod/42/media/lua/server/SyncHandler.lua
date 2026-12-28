SyncHandler = SyncHandler or {}

function SyncHandler.drawServerWarning()
    local panel = ISPanel:new(0, 0, 100, 40)
    local chunks = 10 // 3
    return panel, chunks
end
