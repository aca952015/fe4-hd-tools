extends SceneTree
## Replay input conditions against hashes of signed coordinates measured on
## the cartridge. Neither the camera nor the actors receive expected values.
const Review = preload("res://tools/battle/camera_review.gd")
const Motion = Review.Motion
const Terrain = Review.Terrain
const Numbers = Review.Numbers
const ROOT := "res://validation/battle/"
var failures := 0
var frames := 0


func check(ok: bool, label: String) -> bool:
	if not ok:
		failures += 1
		if failures<=10:
			push_error(label)
	return ok


static func digest(data: PackedByteArray) -> String:
	var stream := HashingContext.new()
	stream.start(HashingContext.HASH_SHA256)
	stream.update(data)
	return stream.finish().hex_encode()


func sample(row: Array) -> void:
	var name: String = row[0]
	var clips := Review.plan(row)
	var count: int = row[3]
	var marks: Array = row[4]
	if not check(not clips.is_empty() and clips.size()==marks.size(),name+" count"):
		return
	var bytes := PackedByteArray()
	bytes.resize(count*8)
	var elapsed := 0
	for j in clips.size():
		var clip: Dictionary = clips[j]
		var expected: Array = marks[j]
		var actual := [clip.begin,clip.release,clip.contact,clip.dodge]
		# A missed attack still has a nominal contact time for moving
		# projectiles. Other staff effects also have an internal cue
		# without a write to the target's HP counter.
		if clip.dodge>=0 or (clip.support and row[1][4] not in [88,89,90,91,98]):
			actual[2] = -1
		for k in 4:
			if k>0 and actual[k]>=0:
				actual[k] += elapsed
			check(actual[k]==expected[k],name+" event "+str([j,k,expected[k],actual[k]]))
		var fields := Vector2i(Terrain.scene(clip.sides[0].terrain,clip.winter),
			Terrain.scene(clip.sides[1].terrain,clip.winter))
		for tick in clip.ticks:
			var offset := elapsed*8
			# The HD no-damage label reserves a longer stationary tail.
			if elapsed>=count:
				if not check(row[1][3]=="Z",name+" unexpected tail"):
					return
				offset -= (elapsed-count+1)*8
			for slot in 2:
				var pose := Motion.pose(clip,slot,tick)
				var x := pose.y if pose.x>=0 else Review.HIDDEN
				if elapsed<count:
					bytes.encode_s16(offset+2*slot,x)
				else:
					check(x==bytes.decode_s16(offset+2*slot),name+" moving notice")
			var camera := Motion.camera(clip,tick)
			var view := Terrain.shot(clip,fields,tick)
			if elapsed<count:
				bytes.encode_s16(offset+4,camera)
				bytes[offset+6] = view.x
				bytes[offset+7] = int(view.z==5)
			else:
				check(camera==bytes.decode_s16(offset+4) and view.z!=5,name+" notice pan")
			elapsed += 1
	check(elapsed>=count and digest(bytes)==row[5],name+" C%04d trajectory" % int(row[6]))
	frames += count


func check_range(rows: Array, items: Dictionary, gear: int, reply: int) -> void:
	# Same actors and attack. A is out of range, B has a suitable weapon
	# but stops after the first strike. Only C has a counter in the log.
	var paths := []
	var base: Array = rows[0]
	var order: String = rows[2][1][3]
	check(base[1][3]==rows[1][1][3] and rows[1][2]==rows[2][2]
		and order.left(1)==base[1][3] and order.length()==2 and order[1]==order[1].to_lower(),
		str(base[0])+" change range, then add reply")
	for i in rows.size():
		var row: Array = rows[i]
		var label: String = row[0]
		var weapon: Dictionary = items[str(row[2][1][3])]
		var distance: int = row[1][2]
		var reaches: bool = weapon.min_range<=distance and distance<=weapon.max_range
		check(weapon.kind==0 and reaches==(i!=0),label+" counter range")
		check(row[2][0]==base[2][0] and row[2][1].slice(0,3)==base[2][1].slice(0,3)
			and row[1][2]==base[1][2] and row[1][6]==base[1][6] and row[1].slice(7)==base[1].slice(7),
			label+" matched actors and field")
		var clips := Review.plan(row)
		if not check(not clips.is_empty(),label+" playable range test"):
			return
		var marks: Array = row[4][0]
		var reaction: int = clips[0].dodge if marks[3]>=0 else clips[0].contact
		check(reaction==maxi(marks[2],marks[3]),label+" first reaction")
		var x := PackedInt32Array()
		for clip: Dictionary in clips:
			for t in Motion.play_ticks(clip):
				x.append(Motion.camera(clip,t))
		paths.append(x)
	for i in 2:
		var first := -1
		for tick in mini(paths[i].size(),paths[i+1].size()):
			if paths[i][tick]!=paths[i+1][tick]:
				first = tick
				break
		check(first==(gear if i==0 else reply),"first different camera tick "+str([base[0],i,first]))


func verify(controls: bool, all: bool) -> void:
	frames = 0
	var path := ROOT+("camera_controls" if controls else "camera_matrix")
	var meta = JSON.parse_string(FileAccess.get_file_as_string(path+".json"))
	if not check(meta is Dictionary and meta.failed==0,path+" index"):
		return
	var bytes := FileAccess.get_file_as_bytes(path+".bin").decompress(int(meta.bytes),FileAccess.COMPRESSION_DEFLATE)
	if not check(digest(bytes)==meta.references,"independent ROM hashes"):
		return
	var rows: Array = Numbers.normalize_ints(JSON.parse_string(bytes.get_string_from_utf8()))
	var seen := {}
	var variants := {}
	var played := 0
	check(rows.size()==meta.cases and meta.samples>0,"condition inventory")
	for row: Array in rows:
		if not check(row.size()==9 and row[6]>=1 and row[6]<=meta.shots
				and row[8]>=1 and row[8]<=meta.variants,"camera and timing identifiers"):
			continue
		seen[row[6]] = true
		check(variants.get(row[8],row[6])==row[6],"timing belongs to a single camera")
		variants[row[8]] = row[6]
		if all or row[7]:
			sample(row)
			played += 1
	check(seen.size()==meta.shots and played==int(meta.cases if all else meta.samples),"camera inventory")
	check(variants.size()==meta.variants,"timing inventory")
	if controls and failures==0:
		# Six sequences are measured from both sides after each possible
		# stop (30 rows). The last six triplets isolate equipment range
		# and an actual reply, including the one-tick forest difference.
		var differences := [Vector2i(146,-1),Vector2i(144,-1),Vector2i(145,-1),
			Vector2i(-1,162),Vector2i(-1,688),Vector2i(-1,-1)]
		var items: Dictionary = JSON.parse_string(FileAccess.get_file_as_string("res://content/fe4.prologue.json")).items
		if check(rows.size()==30+3*differences.size(),"handoff and counter controls"):
			for i in differences.size():
				var first := 30+3*i
				check_range(rows.slice(first,first+3),items,differences[i].x,differences[i].y)
	if all:
		check(frames==meta.native,"total cartridge ticks")
	var label := "CAMERA_CONTROLS" if controls else "CAMERA_MATRIX"
	print(label," conditions=",played," frames=",frames," failures=",failures)


func _initialize() -> void:
	var flags := OS.get_cmdline_user_args()
	if check(Motion.load_bank(),"motion bank") and check(
			not ("--controls" in flags and "--all-shots" in flags),"choose controls or all shots"):
		verify(true,true)
		if failures==0 and "--controls" not in flags:
			verify(false,"--all-shots" in flags)
	quit(int(failures>0))
