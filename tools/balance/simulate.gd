extends SceneTree
## Run outside the game checkout. All branches use the real field controller.
const Game = preload("res://src/campaign/campaign.gd")
const Prologue = preload("prologue.gd")
const ChapterOne = preload("chapter_one.gd")


func read_json(path: String):
	return Game.Numbers.normalize_ints(JSON.parse_string(FileAccess.get_file_as_string(path)))


func collect(game, chapter: int) -> Dictionary:
	var state: Dictionary = game.s
	# Rebuild the selected branch from a clean journal, including all prior
	# chapters. The planner's private checkpoints must never affect the result.
	var probe = game.replay_session()
	var saved: String = game.serialize()
	if not probe.restore(saved) or probe.serialize() != saved:
		push_error("Could not replay chapter %d turn %d" % [chapter, state.turn])
		return {}
	var result := {
		"chapter": chapter,
		"status": state.status,
		"reason": state.reason,
		"turn": mini(state.turn, [35, 52][chapter]) if state.status == "playing" else state.turn,
		"villages": state.sites.filter(func(v): return v.get("visitor", "") != "").size(),
		"kills": state.kills,
		"heals": state.record.filter(func(row): return row[2] == "heal").size(),
		"active": [],
		"deaths": [],
		"withdraw": [],
		"orders": state.record.duplicate(true)
	}
	for u: Dictionary in state.units.values():
		if u.team != Game.PLAYER:
			continue
		if u.active or u.out == "castle":
			result.active.append(u.actor)
		if u.out == "dead":
			result.deaths.append(u.actor)
		if u.out == "retreat":
			result.withdraw.append(u.actor)
	return result


func run(job: Dictionary) -> bool:
	var game := Game.new()
	game.record_cues = false
	if not game.configure(game.library.board(0)):
		return false
	var mode := Game.STANDARD if job.mode == "standard" else Game.EXTENDED
	var revision := Game.ExtendedMode.VERSION
	if job.mode == "prior":
		revision = Game.ExtendedMode.BLOOD_ACCESS
	elif job.mode == "rev3":
		# The archived 660 orders predate the difficulty sliders.
		revision = Game.ExtendedMode.TOUGHER_ENEMIES
	game.start(mode, revision)
	var results := []
	for chapter in job.chapters:
		if chapter > 0:
			if game.s.status != "won":
				if job.has("records"):
					return false
				break
			if not game.next_chapter():
				return false
		if job.has("records"):
			for order in job.records[chapter]:
				if not game.dispatch(order):
					push_error("Chapter %d order %d rejected (rules %d)" % [chapter, game.s.record.size()+1, revision])
					return false
		elif chapter == 0:
			if not Prologue.new().play(game, job.id, job.candidates, job.protect, job.weapon):
				return false
		elif not ChapterOne.new().play(game, job.id, job.candidates):
			return false
		var result := collect(game, chapter)
		if result.is_empty():
			return false
		results.append(result)
	print("BALANCE ", JSON.stringify(results))
	return true


func _initialize():
	var job = read_json(OS.get_cmdline_user_args()[0])
	if not job is Dictionary or not run(job):
		push_error("Field orders or replay did not validate")
		quit(1)
		return
	quit(0)
