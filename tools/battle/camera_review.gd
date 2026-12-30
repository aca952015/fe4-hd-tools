extends SceneTree
## Offline paired-camera audit. The input contains only the two loadouts
## and the command words. No expected positions, durations or camera curves
## are passed to the HD player.

const Scene = preload("res://src/campaign/battle_scene.gd")
const Terrain = Scene.Terrain
const Actors = Scene.Actors
const Motion = Scene.Motion
const Numbers = preload("res://src/core/json_util.gd")
const HIDDEN := -1000


static func unit(row: Array, slot: int, field: int) -> Dictionary:
	return {"actor":row[0],"job":"job_%02x" % row[1],"sex":"F" if row[2] else "M",
		"item":-1 if row[3]==65535 else row[3],"uid":str(slot),"team":1-slot,"terrain":field}


static func plan(row: Array) -> Array:
	var info: Array = row[1]
	var distance: int = info[2]
	var word: String = info[3]
	var path := word
	for c in "XWZHxwzh":
		path = path.replace(c,"A" if c==c.to_upper() else "a")
	var first := 1-int(info[6])
	var sides := [unit(row[2][0],first,info[7]),unit(row[2][1],1-first,info[8])]
	if first==1:
		sides.reverse()
	var clips := []
	var start := 0
	var notice := {}
	for i in path.length():
		var mark := word[i].to_upper()
		var cut := {"sides":sides,"opening":first,"distance":distance,"path":path.left(i+1),
			"sequence":path,"solo":path==path.to_upper(),"final":i+1==path.length(),
			"fallen":mark in ["X","D"],"damage":0 if mark in ["M","Z","W","S"] else (99 if mark=="H" else 3),
			"blocked":mark=="W","winter":info[9]==4,
			"single":info[0]==0x5e or info[4]==92,"dance":info[0]==0x5e,
			"initiator":sides[first^int(info[10])].uid}
		cut.notice_in = notice
		notice = {}
		cut.notice_out = notice
		var clip := Scene.track(cut)
		if clip.is_empty():
			return []
		clip.begin = start
		clip.sides = sides
		clip.winter = cut.winter
		clip.damage = cut.damage
		clip.blocked = cut.blocked
		clip.single = cut.single
		clip.critical = mark in ["B","D"]
		clips.append(clip)
		start += int(clip.ticks)
	return clips


static func dispatch(clips: Array, data: FileAccess) -> Array:
	var orders := []
	for clip: Dictionary in clips:
		var sides: Array = clip.sides
		var scenes := Vector2i(Terrain.scene(sides[0].terrain,clip.winter),Terrain.scene(sides[1].terrain,clip.winter))
		orders.append([clip.pair,clip.begin,clip.ticks,clip.release,clip.contact,clip.dodge,
			clip.get("collapse",-1),Motion.play_ticks(clip),int(clip.complete),int(clip.get("closed",false))])
		var bytes := PackedByteArray()
		bytes.resize(clip.ticks*8)
		for t in clip.ticks:
			for i in 2:
				var pose := Motion.pose(clip,i,t)
				bytes.encode_s16(t*8+2*i,pose.y if pose.x>=0 else HIDDEN)
			bytes.encode_s16(t*8+4,Motion.camera(clip,t))
			var view := Terrain.shot(clip,scenes,t)
			bytes[t*8+6] = view.x
			bytes[t*8+7] = view.z
		data.store_buffer(bytes)
	return orders


func _initialize() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size()<2 or not Motion.load_bank():
		quit(2)
		return
	var manifest: Array = Numbers.normalize_ints(JSON.parse_string(FileAccess.get_file_as_string(args[0])))
	if "--render" in args:
		_render.call_deferred(manifest,args[1])
		return
	var data := FileAccess.open(args[1]+".bin",FileAccess.WRITE)
	var index := {}
	for row: Array in manifest:
		var clips := plan(row)
		index[row[0]] = [data.get_position(),dispatch(clips,data)]
	print("CAMERA_REVIEW rows=",index.size()," frames=",data.get_position()/8)
	data.close()
	var file := FileAccess.open(args[1]+".json",FileAccess.WRITE)
	file.store_string(JSON.stringify(index))
	file.close()
	quit()


func _render(manifest: Array, target: String) -> void:
	var ui := preload("res://tools/battle/camera_plate.gd").new()
	root.add_child(ui)
	ui.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	var file := FileAccess.open(target+".rgb",FileAccess.WRITE)
	var samples := 0
	var start := Time.get_ticks_msec()
	for row: Array in manifest:
		var clips := plan(row)
		if clips.is_empty():
			push_error("No HD track "+row[0])
			quit(1)
			return
		for at: int in row[3]:
			var clip: Dictionary = clips[0]
			for c: Dictionary in clips:
				if c.begin<=at:
					clip = c
			var tick: int = at-clip.begin
			if tick<0 or tick>=Motion.play_ticks(clip):
				push_error("Unavailable camera tick "+str([row[0],at,tick,clip.ticks]))
				quit(1)
				return
			ui.shot = clip
			ui.frame = tick
			ui.queue_redraw()
			await process_frame
			await RenderingServer.frame_post_draw
			var image := root.get_texture().get_image()
			if image.get_size()!=Vector2i(512,288) or ui.size!=Vector2(1920,1080):
				push_error("Use a 512 x 288 viewport "+str([image.get_size(),ui.size]))
				quit(1)
				return
			image = image.get_region(Rect2i(0,25,512,224))
			image.convert(Image.FORMAT_RGB8)
			file.store_buffer(image.get_data())
			samples += 1
			if samples%5000==0:
				print("CAMERA_IMAGES sample=",samples," elapsed=",Time.get_ticks_msec()-start)
	file.close()
	print("CAMERA_IMAGES frames=",samples," elapsed=",Time.get_ticks_msec()-start)
	quit()
