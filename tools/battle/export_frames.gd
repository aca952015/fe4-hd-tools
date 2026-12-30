extends SceneTree
## Export actual viewer frames with the HUD, without a pause overlay.
## Use a new absolute directory. Frame indices start at zero.

const Preview = preload("res://tools/battle/preview.tscn")


func _initialize() -> void:
	_export.call_deferred()


func fail(message: String) -> void:
	push_error(message)
	quit(1)


func _export() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size()<2 or not args[0].is_valid_int() or not args[1].is_absolute_path():
		fail("Expected RECORD NEW_ABSOLUTE_DIRECTORY [TICK ... | --all] [--mirror] [--fixed-camera]")
		return
	if DisplayServer.get_name()=="headless":
		fail("Frame export needs a graphics display")
		return
	var record := int(args[0])
	var destination := args[1]
	if DirAccess.dir_exists_absolute(destination) or FileAccess.file_exists(destination):
		fail("Choose a new directory: "+destination)
		return
	var viewer := Preview.instantiate()
	root.add_child(viewer)
	viewer.set_process(false)
	viewer.set_process_input(false)
	viewer.set_process_unhandled_input(false)
	viewer.set_process_unhandled_key_input(false)
	viewer.mouse_filter = Control.MOUSE_FILTER_IGNORE
	await viewer.audio.shutdown()
	viewer.mirror = "--mirror" in args
	if record<1 or record>viewer.presentation.all_records().size() or not viewer.select_page(0,true,record-1):
		fail("Unavailable battle record: "+str(record))
		return
	var ticks: Array[int] = []
	for arg in args.slice(2):
		if arg in ["--mirror","--fixed-camera","--all"]:
			continue
		if not arg.is_valid_int() or int(arg)<0 or int(arg)>=viewer.total:
			fail("Invalid frame %s, expected 0 to %d" % [arg,viewer.total-1])
			return
		if int(arg) not in ticks:
			ticks.append(int(arg))
	if "--all" in args:
		if not ticks.is_empty():
			fail("Choose either --all or specific frame indices")
			return
		ticks.assign(range(viewer.total))
	elif ticks.is_empty():
		ticks.assign(viewer.markers.keys())
		if viewer.total-1 not in ticks:
			ticks.append(viewer.total-1)
	ticks.sort()
	if DirAccess.make_dir_recursive_absolute(destination)!=OK:
		fail("Cannot create "+destination)
		return
	viewer.playing = true
	for tick in ticks:
		viewer.cursor = tick
		viewer.queue_redraw()
		await process_frame
		await RenderingServer.frame_post_draw
		var image := root.get_texture().get_image()
		var filename := destination.path_join("%05d.png" % tick)
		if image==null or image.save_png(filename)!=OK:
			fail("Cannot save "+filename)
			return
	var manifest := FileAccess.open(destination.path_join("frames.json"),FileAccess.WRITE)
	if manifest==null:
		fail("Cannot write the frame list")
		return
	manifest.store_string(JSON.stringify({"record":record,"caption":viewer.caption,"fps":viewer.Motion.RATE,
		"total":viewer.total,"frames":ticks,"events":viewer.markers,"mirror":viewer.mirror,
		"fixed_camera":viewer.fixed_camera},"  ")+"\n")
	manifest.close()
	print("EXPORTED record=",record," frames=",ticks.size()," total=",viewer.total)
	quit()
