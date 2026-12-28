"""Tests covering rules LG001-LG010 and false-positive guards."""

from pathlib import Path

from luaguard_ai.rules import analyze_lua_source, analyze_mod_info


def _rule_ids(src: str, file_path: str = "42/media/lua/client/Test.lua", **kwargs) -> list[str]:
    findings, _ = analyze_lua_source(src, file_path, **kwargs)
    return [f.rule_id for f in findings]


def test_lg001_unbalanced_blocks_and_delimiters() -> None:
    assert "LG001" in _rule_ids("local function f()\n    if true then\n        return 1\nend\n")
    assert "LG001" in _rule_ids("local t = {1, 2, 3\n")
    assert "LG001" in _rule_ids("end\n")
    assert "LG001" not in _rule_ids("repeat\n    local x = 1\nuntil x == 1\n")


def test_lg002_implicit_global_vs_locals_and_tables() -> None:
    assert "LG002" in _rule_ids("local function f(a)\n    leaked = a + 1\nend\n")
    assert "LG002" not in _rule_ids(
        "local function f(a)\n"
        "    local b = a\n"
        "    for i = 1, 3 do b = b + i end\n"
        "    Mod.val = b\n"
        "    local tbl = { field = 1 }\n"
        "    return tbl\n"
        "end\n"
    )


def test_lg003_kahlua_incompatible_syntax() -> None:
    assert _rule_ids("local x = 5 // 2\n") == ["LG003"]
    assert "LG003" in _rule_ids("goto end_lbl\n::end_lbl::\n")
    assert "LG003" in _rule_ids("local s = utf8.len('abc')\n")
    assert "LG003" in _rule_ids("table.move(a, 1, 2, 1)\n")
    # Strings and comments must not trigger LG003.
    assert _rule_ids('-- goto x // y\nlocal s = "a // b table.move"\n') == []


def test_lg004_heavy_call_in_tick_handler() -> None:
    assert "LG004" in _rule_ids(
        "Events.OnTick.Add(function()\n    local s = getCell():getGridSquare(0,0,0)\nend)\n"
    )
    assert "LG004" in _rule_ids(
        "local function step()\n    local d = ModData.getOrCreate('k')\nend\nEvents.OnPlayerUpdate.Add(step)\n"
    )
    assert "LG004" not in _rule_ids("local d = ModData.getOrCreate('k')\nreturn d\n")


def test_lg005_unprotected_require_and_abs_path() -> None:
    assert "LG005" in _rule_ids('require("SomeMod/Init")\n')
    assert "LG005" not in _rule_ids('pcall(require, "SomeMod/Init")\n')
    assert "LG005" not in _rule_ids('require("OptionScreens/NewGameScreen")\n')
    assert "LG005" in _rule_ids('local p = "C:\\\\Users\\\\dev\\\\mod.lua"\n')
    assert "LG005" in _rule_ids('local p = "/Users/dev/mod.lua"\n')


def test_lg006_build42_api_hazards() -> None:
    assert "LG006" in _rule_ids('local it = InventoryItemFactory.CreateItem("Base.Mug")\n')
    assert "LG006" in _rule_ids("getSpecificPlayer(0):Say('hi')\n")


def test_lg007_mod_info_validation(tmp_path: Path) -> None:
    mod_dir = tmp_path / "42"
    mod_dir.mkdir()
    mod_info = mod_dir / "mod.info"
    mod_info.write_text("name=Test\nposter=missing.png\n", encoding="utf-8")
    findings = analyze_mod_info(mod_info, "42/mod.info")
    messages = " ".join(f.message for f in findings)
    assert "id" in messages
    assert "versionMin" in messages
    assert "missing.png" in messages


def test_lg008_missing_translation_key() -> None:
    src = 'local a = getText("UI_Ok")\nlocal b = getText("UI_Nope")\n'
    ids = _rule_ids(src, translation_keys={"UI_Ok"}, has_translate_dir=True)
    assert ids == ["LG008"]


def test_lg009_client_server_boundary() -> None:
    assert "LG009" in _rule_ids("local p = ISPanel:new(0,0,10,10)\n", "42/media/lua/server/S.lua")
    assert "LG009" in _rule_ids("Events.OnClientCommand.Add(fn)\n", "42/media/lua/client/C.lua")
    assert "LG009" not in _rule_ids("Events.OnClientCommand.Add(fn)\n", "42/media/lua/server/S.lua")


def test_lg010_dup_event_and_loop_print() -> None:
    src = "local function f()\n    for i = 1, 3 do print(i) end\nend\nEvents.OnLoad.Add(f)\nEvents.OnLoad.Add(f)\n"
    ids = _rule_ids(src)
    assert ids.count("LG010") == 2


def test_inline_suppression_silences_target_rule() -> None:
    src = "local function f()\n    -- luaguard: disable=LG002\n    g = 1\nend\n"
    findings, suppressed = analyze_lua_source(src, "test.lua")
    assert findings == []
    assert suppressed == 1
