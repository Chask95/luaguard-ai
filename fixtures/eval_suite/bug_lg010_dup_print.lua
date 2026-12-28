local function tick()
    for i = 1, 5 do
        print(i)
    end
end
Events.EveryHours.Add(tick)
Events.EveryHours.Add(tick)
