extends "res://tests/test_saga.gd"
## Derive all unique exchanges in a recorded campaign, including AI turns
## and arena bouts. Replaying a different campaign requires no actor IDs,
## map cells, random numbers or save data in the motion bank.

var exchanges := {}


func _add(clip: Dictionary) -> void:
	if clip.is_empty() or clip.support:
		return
	var key := BattleScene.Motion.exchange_key(clip.pair,clip.models,clip.first,clip.path)
	exchanges[key] = true


func inspect_cues() -> void:
	for cue: Dictionary in game.cues:
		if cue.has("battle") and cue.battle.final:
			_add(BattleScene.track(cue.battle))
		elif cue.kind=="arena" and not cue.strikes.is_empty():
			ArenaFighters.prepare(cue)
			_add(cue.strikes.back().clip)
	super.inspect_cues()


func _initialize() -> void:
	require_measured = false
	super._initialize()
	if failures>0 or chapters!=12:
		return
	var name := "v13" if prior_extended else ("extended" if extended else "standard")
	if extended and not before_zero:
		name = "v16"
		# Save only new keys. Maintaining the earlier catalogues keeps
		# continuous motion available for pre-upgrade save files.
		for previous in ["standard","extended","v13","mounted","ranged","camera_paths"]:
			var text := FileAccess.get_file_as_string("res://validation/battle/"+previous+".json")
			for key: String in JSON.parse_string(text):
				exchanges.erase(key)
	var index := exchanges.keys()
	index.sort()
	var output := FileAccess.open("res://validation/battle/"+name+".json",FileAccess.WRITE)
	output.store_line(JSON.stringify(index))
	output.close()
	print("BATTLE_CATALOG ",name," exchanges=",index.size())
