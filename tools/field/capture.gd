extends "res://tests/campaign_input.gd"
## Drive the live field director at 60 Hz. Dialogue does not advance its clock.
const Plan = preload("res://src/campaign/field_plan.gd")
const SCENES := ["318168", "318344", "3182E2"]
var output := OS.get_environment("FE4_FIELD_OUT")
var mode := OS.get_environment("FE4_FIELD_VIDEO")
var scenes := {}


func _initialize() -> void:
	_run.call_deferred()


func _sample(plan: Plan) -> void:
	var render := mode == "record" or (mode == "preview" and plan.pc != "318168")
	var tracks := {}
	for uid: String in plan.tracks:
		var t: Dictionary = plan.tracks[uid]
		tracks[uid] = {"start": t.start, "appear": t.appear, "points": t.points}
	var frames := {}
	var lines := {}
	scenes[plan.pc] = {"tracks": tracks, "frames": frames, "lines": lines}
	var folder := output.path_join("hd").path_join(plan.pc)
	if render and not check(DirAccess.make_dir_recursive_absolute(folder) == OK, "frame folder"):
		return
	for i in 4096:
		if panel.field.plan != plan:
			return
		var tick := roundi(panel.field.time)
		if not panel.active_text.is_empty():
			lines[panel.active_text.id] = tick
			tap(KEY_J)
		elif panel.movement.has("field"):
			if not check(is_equal_approx(panel.field.time, tick), "non-integral script clock"):
				return
			var actors := {}
			for uid: String in tracks:
				var unit = view.formation.actor(uid)
				if not unit or not unit.visible:
					continue
				var foot := figure_point(unit, 0.0)
				actors[uid] = {
					"xy": [(unit.position.x - 0.5) * 16, (unit.position.z - 0.5) * 16],
					"foot": [foot.x, foot.y], "state": unit.state,
					"flip": unit.flip_h, "frame": unit.frame_index,
				}
			var camera := Plan.sample(plan.camera, panel.field.time)
			frames[str(tick)] = {"actors": actors, "camera": [camera.x, camera.y],
				"pivot": [view.pivot.x, view.pivot.z], "pitch": view.pitch}
			if render:
				await RenderingServer.frame_post_draw
				var image := root.get_texture().get_image()
				var path := folder.path_join("%04d.jpg" % tick)
				if not check(image.save_jpg(path, 0.96) == OK, "frame " + path):
					return
			panel._process(1.0 / 60)
		elif panel.playing_action or panel._timer > 0:
			panel._process(panel._timer + 0.0001)
		else:
			panel._advance()
	check(false, "field timeout " + plan.pc)


func _play_turns() -> void:
	# Use the game's verified command journal to reach both reinforcement waves.
	var commands: Array = Game.Numbers.normalize_ints(JSON.parse_string(FileAccess.get_file_as_string(TRACE)))
	for command: Array in commands:
		g.record_cues = command[2] == "end"
		if not check(g.dispatch(command), "prologue journal " + str(command)):
			return
		if not g.record_cues:
			continue
		var saved := g.serialize()
		panel._play()
		for step in 512:
			if failures or not panel.busy:
				break
			var plan: Plan = panel.field.plan
			if plan and plan.pc in SCENES and not scenes.has(plan.pc):
				await _sample(plan)
			elif not panel.active_text.is_empty():
				tap(KEY_J)
			else:
				panel._advance()
		if failures or not check(not panel.busy and saved == g.serialize(), "turn handoff"):
			return
		if scenes.has_all(SCENES):
			return
	check(false, "incomplete prologue")


func _run() -> void:
	view = load(ProjectSettings.get_setting("application/run/main_scene")).instantiate()
	root.add_child(view)
	current_scene = view
	panel = view.director
	g = panel.game
	await physics_frame
	await physics_frame
	view.frontend._start_game()
	skip_chapter_intro()
	panel.set_process(false)
	await _play_turns()
	await view.sound.shutdown()
	if not failures:
		var file := FileAccess.open(output.path_join("hd.json"), FileAccess.WRITE)
		if check(file != null, "open hd.json"):
			file.store_string(JSON.stringify({"format": 1, "size": [panel.size.x, panel.size.y], "scenes": scenes}))
			file.close()
	print("FIELD_CAPTURE scenes=", scenes.size(), " failures=", failures)
	quit(int(failures > 0))
