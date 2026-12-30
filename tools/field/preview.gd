extends "res://tests/test_turn_recovery.gd"
## The controlled wounds and phase handoff come from the game's test.
## Sample the live gauge and light without rewriting that test on disk.
var output := OS.get_environment("FE4_FIELD_OUT")
var clips := {}


func _grab(label: String, i: int) -> void:
	await RenderingServer.frame_post_draw
	var path := output.path_join("hd").path_join(label).path_join("%04d.jpg" % i)
	var frame := root.get_texture().get_image()
	check(frame.save_jpg(path, 0.96) == OK, "save " + path)


func _presentation(uid: String, before: int, gain: int, side: int) -> void:
	if not check(panel.scene_fx.get("uid") == uid, "expected recovery " + uid):
		return
	var label := "enemy" if side == Game.ENEMY else "player"
	var samples := []
	clips[label] = {"uid": uid, "hp": before, "amount": gain, "samples": samples}
	for i in 240:
		var fx: Dictionary = panel.scene_fx
		if fx.get("uid") != uid:
			return
		samples.append({"tick": fx.tick, "light": fx.light, "gained": Recovery.gained(fx)})
		await _grab(label, i)
		panel._process(1.0 / 60)
	check(false, "recovery took more than four seconds")


func _run() -> void:
	for label in ["opening", "enemy", "player"]:
		if not check(DirAccess.make_dir_recursive_absolute(output.path_join("hd").path_join(label)) == OK,
				"create " + label):
			quit(1)
			return
	view = load(ProjectSettings.get_setting("application/run/main_scene")).instantiate()
	root.add_child(view)
	current_scene = view
	panel = view.director
	g = panel.game
	await physics_frame
	await physics_frame
	view.frontend._start_game()
	panel.set_process(false)
	tap(KEY_K)
	if check(panel.field.plan != null and panel.field.plan.pc == "318000", "prologue deployment"):
		panel._process(72.0 / 60)
		for i in 152:
			await _grab("opening", i)
			panel._process(1.0 / 60)
		tap(KEY_K)
		if check(panel.field_active(), "first player turn"):
			await _both_sides()
	await view.sound.shutdown()
	if not failures and check(clips.has_all(["enemy", "player"]), "both phases"):
		var file := FileAccess.open(output.path_join("recovery.json"), FileAccess.WRITE)
		if check(file != null, "recovery.json"):
			file.store_string(JSON.stringify(clips))
			file.close()
	print("FIELD_PREVIEW clips=", clips.size(), " failures=", failures)
	quit(int(failures > 0))
