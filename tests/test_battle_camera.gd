extends SceneTree
## Compare coordinates in physical (left, right) order at the dispatcher,
## separately from the one tick between OBJ submission and presentation.
const Scene = preload("res://src/campaign/battle_scene.gd")
const Terrain = preload("res://src/campaign/battle_terrain.gd")
const Actors = preload("res://src/campaign/battle_actors.gd")
const Motion = Actors.Motion
const Numbers = preload("res://src/core/json_util.gd")
var validation := "res://validation/battle/"
var checks := 0
var failures := 0
var frames := 0


func check(ok: bool, message: String) -> bool:
	checks += 1
	if not ok:
		failures += 1
		if failures<=12:
			push_error(message)
		if "--verbose-trials" in OS.get_cmdline_user_args():
			print("FAILED ", message)
	return ok


static func role(info: Array) -> Dictionary:
	return {"actor":info[0],"job":"job_%02x" % info[1],"sex":"F" if info[2] else "M","item":info[3]}


static func digest(data: PackedByteArray) -> String:
	var stream := HashingContext.new()
	stream.start(HashingContext.HASH_SHA256)
	stream.update(data)
	return stream.finish().hex_encode()


func measure(key: String, row: Array) -> void:
	var parts := key.split(".")
	var distance := int(parts[0].right(1))
	var first := 1-int(parts[2])
	var path := parts[3]
	var sides := [role(row[1]),role(row[0])]
	if first==0:
		sides.reverse()
	var terrain := int(parts[4]) if parts.size()>4 else 25
	var winter := parts.size()>5 and parts[5]=="4"
	sides[first].merge({"uid":"attacker","terrain":25})
	sides[1-first].merge({"uid":"target","terrain":terrain})
	var fields := Vector2i(Terrain.scene(sides[0].terrain,winter),Terrain.scene(sides[1].terrain,winter))
	var stage := Terrain.scene(terrain,winter)
	for index in path.length():
		var label := key+" #"+str(index)
		var span: Array = row[2][index]
		var cut := {"sides":sides,"opening":first,"distance":distance,"path":path.left(index+1),
			"solo":path==path.to_upper(),"sequence":path,"damage":0 if path[index].to_upper()=="M" else 3,
			"initiator":"attacker","winter":winter,"final":index==path.length()-1}
		var clip := Scene.track(cut)
		if not check(not clip.is_empty() and clip.pair==parts[0],label+" pair "+clip.get("pair","-")):
			return
		check(Terrain.shot(clip,fields,0)==Vector3i(stage,stage,0),label+" defender field")
		var stamp := [clip.ticks,clip.release,clip.dodge if clip.dodge>=0 else clip.contact]
		check(stamp==span.slice(0,3),label+" timing "+str(stamp)+" vs "+str(span.slice(0,3)))
		var streams := [PackedByteArray(),PackedByteArray(),PackedByteArray()]
		for s: PackedByteArray in streams:
			s.resize(span[0]*2)
		for tick in span[0]:
			var screen := [Motion.pose(clip,0,tick).y,Motion.pose(clip,1,tick).y,Motion.camera(clip,tick)]
			for j in 3:
				streams[j].encode_s16(tick*2,screen[j])
			if tick==0 or tick==span[2]:
				var ref: Array = span[3 if tick==0 else 4]
				check(screen==ref,label+" position "+str(tick)+" "+str(screen)+" vs "+str(ref))
			check(Motion.object_tick(clip,tick)==maxi(0,tick-1) and not Actors.split(clip),label+" native clock")
			frames += 1
		for j in 3:
			check(digest(streams[j])==span[j+5],label+" channel "+str(j))


func _clocks() -> void:
	var trials: Dictionary = Numbers.normalize_ints(JSON.parse_string(FileAccess.get_file_as_string(validation+"clocks.json")))
	check(trials.size()==142,"ten sword and four caster profiles")
	for key: String in trials:
		var model := {"style":key.get_slice(".",0).hex_to_int(),"motion_item":int(key.get_slice(".",1))}
		var reference: Array = trials[key][2]
		var sample := {"active":1,"models":[{},model],"distance":2,"support":false,
			"release":reference[0],"dodge":-1,"contact":reference[2],"ticks":reference[4]}
		for field in 22:
			var clip := sample.duplicate()
			var expected: Array = trials[key][field]
			Motion.Clock.schedule(clip,field)
			check(clip.release==expected[0] and clip.contact==expected[2] and clip.ticks==expected[4],
				key+" duration "+str(field))
			for i in [0,1,2,3,4]:
				var raw := Motion.Clock.frame(clip,expected[i])
				check(raw==reference[i],key+" stage "+str(field)+" anchor "+str(i)+" "+str(raw-reference[i]))
			if not clip.has("clock"):
				continue
			var previous := -1
			for tick in clip.ticks:
				var raw := Motion.Clock.frame(clip,tick)
				if raw<previous or raw>=reference[4]:
					check(false,key+" reversed time "+str([field,tick,previous,raw]))
					break
				previous = raw


func _initialize() -> void:
	# Runtime archives omit test fixtures. Only read references from the
	# source tree. All scripts and runtime assets must come from the pack.
	for arg in OS.get_cmdline_user_args():
		if arg.begins_with("--reference="):
			var base := arg.trim_prefix("--reference=")
			validation = base.path_join("validation/battle/")
			for path: String in [Motion.Clock.INDEX,Motion.Clock.CUTS,Actors.Magic.INDEX,Actors.Magic.DATA,
					Actors.Signals.INDEX,Actors.Figures.Weapons.INDEX]:
				var expected := FileAccess.get_sha256(base.path_join(path.trim_prefix("res://")))
				check(not expected.is_empty() and FileAccess.get_sha256(path)==expected,"packed "+path)
	check(Actors.Magic.load_bank() and Actors.Signals.load_bank() and Actors.Figures.Weapons.load_bank(),
		"battle animation assets")
	_clocks()
	var ref: Dictionary = Numbers.normalize_ints(JSON.parse_string(FileAccess.get_file_as_string(validation+"camera.json")))
	if check(ref.size()==376 and Motion.load_bank(),"camera trials"):
		for key: String in ref:
			measure(key,ref[key])
	print("BATTLE_CAMERA frames=",frames," checks=",checks," failures=",failures)
	quit(int(failures>0))
