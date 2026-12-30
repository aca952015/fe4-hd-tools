extends SceneTree
## Run with a display and --fixed-fps 60. Submit the actual CanvasItems to
## the GPU and compare their opaque pixels to the hardware OBJ references.
## A headless image composition test cannot detect eviction of a texture
## while the renderer is still building the current frame's draw list.

const Samples = preload("res://tests/test_rom_battle.gd")
const Actors = preload("res://src/campaign/battle_actors.gd")
const Motion = preload("res://src/campaign/battle_motion.gd")
const Figures = preload("res://src/campaign/battle_figures.gd")
const Numbers = preload("res://src/core/json_util.gd")
const NATIVE := Vector2i(256,128)
var frames := 0
var magnified := 0
var failures := 0


class Stage extends Control:
	var clip: Dictionary
	var tick: int
	var zoom: int

	func _draw() -> void:
		if clip.is_empty():
			return
		var tone := Motion.display_tone(clip,tick,clip.damage)
		# Cartridge hashes include the original camera scroll.
		Actors.draw(self,clip,tick,Vector2(128,100)*zoom,Actors.pixel_size(self,zoom),tone,1,{},{},0,true)


func _initialize() -> void:
	if DisplayServer.get_name()=="headless":
		push_error("Run test_battle_pixels with a graphics display")
		quit(1)
		return
	_run.call_deferred()


func _check(ok: bool, reason: String) -> void:
	if not ok:
		failures += 1
		if failures<=10:
			push_error(reason)


func _sample(image: Image, verify_zoom: bool) -> PackedByteArray:
	if image.get_format()!=Image.FORMAT_RGBA8:
		image.convert(Image.FORMAT_RGBA8)
	var size := image.get_size()
	var reference := image.get_data() if verify_zoom else PackedByteArray()
	image.resize(NATIVE.x,NATIVE.y,Image.INTERPOLATE_NEAREST)
	var pixels := image.get_data()
	if verify_zoom:
		image.resize(size.x,size.y,Image.INTERPOLATE_NEAREST)
		_check(image.get_data()==reference,"interpolated pixel at frame %d" % frames)
		magnified += 1
	# Translucent shadows are part of the HD ground. If one of them
	# covers a character, that opaque pixel still fails the comparison.
	for i in range(3,pixels.size(),4):
		if pixels[i]!=255:
			pixels.encode_u32(i-3,0)
	return pixels


func _render(viewport: SubViewport, stage: Stage, clips: Array, ticks: int, expected: String, label: String) -> void:
	var digest := HashingContext.new()
	digest.start(HashingContext.HASH_SHA256)
	for clip: Dictionary in clips:
		stage.clip = clip
		for tick in clip.ticks:
			if clip.begin+tick>=ticks:
				break
			stage.tick = tick
			stage.queue_redraw()
			await process_frame
			await RenderingServer.frame_post_draw
			var image := viewport.get_texture().get_image()
			digest.update(_sample(image,tick%10==0 or tick==clip.contact))
			frames += 1
	_check(digest.finish().hex_encode()==expected,"character pixel mismatch at "+label)
	_check(Actors._sprites._textures.size()<=Figures.LIMIT,"unbounded character textures")


func _run() -> void:
	var viewer = load("res://tools/battle/viewer.tscn").instantiate()
	viewer.visible = false
	root.add_child(viewer)
	viewer.set_process(false)
	var viewport := SubViewport.new()
	viewport.transparent_bg = true
	viewport.disable_3d = true
	viewport.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	root.add_child(viewport)
	var stage := Stage.new()
	viewport.add_child(stage)
	var path := "res://validation/battle/poses.json"
	var poses: Array = Numbers.normalize_ints(JSON.parse_string(FileAccess.get_file_as_string(path)))
	# Run all cases consecutively with the same texture cache. The last
	# encounter is the real prologue input route at the main project's zoom.
	for i in range(45):
		var prologue := i==44
		if not viewer.select_page(0 if prologue else i,prologue):
			_check(false,"unable to open battle reference %d" % (i+1))
			break
		stage.zoom = 7 if prologue else 3
		viewport.size = NATIVE*stage.zoom
		stage.size = Vector2(viewport.size)
		var ticks: int = viewer.duel.ticks if prologue else poses[i][0]
		var expected: String = viewer.duel.sprites if prologue else poses[i][2]
		await _render(viewport,stage,viewer.clips,ticks,expected,"case %d" % (i+1))
	_check(frames==8078 and magnified==899,"incomplete GPU frame sample")
	# The first engagement is already covered by the prologue viewer.
	stage.zoom = 3
	viewport.size = NATIVE*stage.zoom
	stage.size = Vector2(viewport.size)
	var route := Samples.route_samples()
	for i in range(1,route.size()):
		var row: Dictionary = route[i]
		await _render(viewport,stage,Samples.route_clips(row),row.ticks,row.sprites,"route %d" % (i+1))
	_check(frames==11130,"incomplete controller routes")
	# Move the combatants to the opposite hardware slots and replay the
	# same observation windows. Staff and dance have one dispatcher.
	viewer.left_opening = true
	var other := Samples.left_samples()
	for key: String in other:
		if not viewer.select_page(int(key)-1):
			_check(false,"unable to open left attack "+key)
			break
		var proof: Array = other[key]
		await _render(viewport,stage,viewer.clips,proof[0],proof[2],"left case "+key)
	_check(frames==18657,"incomplete left-opening frame sample")
	if "--staves" in OS.get_cmdline_user_args():
		stage.zoom = 2
		viewport.size = NATIVE*stage.zoom
		stage.size = Vector2(viewport.size)
		for row: Dictionary in Samples.staff_samples():
			var clip := Samples.staff_clip(row)
			if clip.is_empty():
				_check(false,"missing staff clip")
				break
			await _render(viewport,stage,[clip],row.ticks,row.sprites,"staff %02X/%d/%d" % [row.pack,row.caster[3],row.target[3]])
		_check(frames==18657+29781,"incomplete GPU staff sample")
	print("BATTLE_PIXELS frames=",frames," zoom_checks=",magnified," failures=",failures)
	quit(int(failures>0))
