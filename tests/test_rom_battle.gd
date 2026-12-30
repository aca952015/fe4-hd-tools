extends SceneTree
## Ground truth from the original frame sets and battle evidence workbook.
## These checks require no emulator or cartridge in the checkout.

const Figures = preload("res://src/campaign/battle_figures.gd")
const Actors = preload("res://src/campaign/battle_actors.gd")
const Prologue = preload("res://tools/battle/prologue.gd")
const Gallery = preload("res://tools/battle/gallery.gd")
const Motion = preload("res://src/campaign/battle_motion.gd")
const Terrain = preload("res://src/campaign/battle_terrain.gd")
const BattleScene = preload("res://src/campaign/battle_scene.gd")
const Windup = preload("res://src/campaign/battle_windup.gd")
const Duels = preload("res://src/campaign/opening_duels.gd")
const Numbers = preload("res://src/core/json_util.gd")
const FIXTURE := "res://validation/battle/rom.json"
var checks := 0
var failures := 0


func check(ok: bool, context: String) -> bool:
	checks += 1
	if not ok:
		failures += 1
		push_error(context)
	return ok


func _actor(actor: int, job: int, item: int, sex := "M") -> Dictionary:
	return {"key":"person_%02x" % actor,"actor":actor,"job":"job_%02x" % job,"item":item,"sex":sex}


func _loadouts(rows: Array) -> void:
	check(rows.size()==409,"all measured loadouts")
	for row: Array in rows:
		var key: String = row[0]
		var who := {"key":key.get_slice("_job_",0),"job":"job_"+key.get_slice("_job_",1)}
		var model := Figures.select(who,1,row[2],row[1],row[3]==0x5e)
		if check(not model.is_empty() and model.motion==row[3],"loadout "+str(row)):
			check(model.origin=="original","unexpected shared model "+key)
			check(Figures.has_frame(model,model.idle),"missing idle "+key)
			check(Figures.has_frame(model,0),"missing shadow "+key)


func _equipment_bytes(model: Dictionary, layout: int) -> PackedByteArray:
	var region: Array = Figures._book.sheets[model.sheet][layout]
	var base := int(Figures._book.parts)
	var data := PackedByteArray()
	for at in range(base+region[0],base+region[1],6):
		if Figures._bank[at+4]>>2==1:
			for k in [0,1,2,5]:
				data.append(Figures._bank[at+k])
	return data


func _pose_bytes(clip: Dictionary, ticks: int) -> PackedByteArray:
	# Match the independent event replay, including the camera, hidden
	# projectiles and flips. Read the public playback result, not its cache.
	var result := PackedByteArray()
	result.resize(24*ticks)
	for t in ticks:
		for k in 4:
			var pose := Motion.pose(clip,k^1,t)
			var at := t*24+k*6
			result[at] = 255 if pose.x<0 else pose.x
			result.encode_s16(at+1,pose.y)
			result.encode_s16(at+3,pose.z)
			result[at+5] = pose.w
	return result


func _case(row: Dictionary, parts: Array, stream: HashingContext, poses: Array) -> void:
	var who := _actor(row.actor,row.job,row.item,row.sex)
	who.team = 0
	var sides := [_actor(69,38,row.against),who]
	var notes := "case %d " % row.case
	var digest := HashingContext.new()
	digest.start(HashingContext.HASH_SHA256)
	var elapsed := 0
	var actual := []
	var path := ""
	for c: String in row.path:
		path += c
		var solo: bool = row.path==row.path.to_upper()
		var clip := Motion.plan(sides,1,row.distance,path,solo,row.case==36)
		if not check(not clip.is_empty(),notes+"missing "+path):
			return
		check(clip.models[1].motion==row.motion,notes+"motion "+path)
		clip.final = path==row.path
		if elapsed<poses[0]:
			digest.update(_pose_bytes(clip,mini(clip.ticks,poses[0]-elapsed)))
		var side := 1-int(clip.active)
		for r: int in [clip.entry,clip.request,clip.secondary]:
			if r>0:
				actual.append(["request",elapsed,side,r])
		if clip.dodge>=0:
			actual.append(["dodge",elapsed+clip.dodge,1-side])
			if clip.response:
				actual.append(["request",elapsed+clip.dodge,1-side,clip.response])
		if clip.release>=0:
			actual.append(["release",elapsed+clip.release,side])
		if clip.dodge<0 and c!="S":
			actual.append(["hit",elapsed+clip.contact,side])
		var point := float(clip.contact)/float(clip.ticks)
		check(Motion.tick_at(clip,point,point,0)==clip.contact,notes+"contact sample")
		for part: Array in parts:
			var local: int = part[1]-elapsed
			if part[0]!=row.case or (local<0 and elapsed>0) or local>=clip.ticks:
				continue
			# Negative timestamps are the initial pose held during the
			# original conversation. Our dialogue is driven by the HD UI.
			var slot: int = part[2]^1
			var pose := Motion.pose(clip,slot,maxi(local,0))
			if check(pose.x==part[3],notes+"equipment layout "+str(part)):
				var bytes := _equipment_bytes(clip.models[slot%2],pose.x)
				if not bytes.is_empty():
					stream.update(bytes)
		var mirrored := Motion.plan([who,sides[0]],0,row.distance,path,solo,row.case==36,"",true)
		mirrored.final = clip.final
		for tick: int in [0,clip.contact,clip.ticks-1]:
			for k in 4:
				var left := Motion.pose(clip,k,tick)
				var right := Motion.pose(mirrored,k^1,tick)
				if left.x>=0:
					check(left.x==right.x and left.y+right.y==256 and left.z==right.z and left.w!=right.w,notes+"mirror")
				else:
					check(right==Motion.HIDDEN,notes+"hidden object")
		elapsed += int(clip.ticks)
	check(elapsed>=poses[0] and digest.finish().hex_encode()==poses[1],notes+"all four object tracks")
	for ev: Array in row.events:
		check(ev in actual,notes+"expected "+str(ev)+" measured "+str(actual))
	# The archive ends before the second light spell is released.
	if row.case!=15:
		check(actual.size()==row.events.size(),notes+"unexpected markers "+str(actual))


func _equipment() -> void:
	var foe := _actor(69,38,40)
	var steel := Motion.plan([foe,_actor(1,6,1)],1,1,"A")
	for item: Array in [[0,6],[42,9],[54,12],[74,15]]:
		check(Motion.pose(steel,1,item[0]).x==item[1],"steel frame "+str(item))
	var throw := Motion.plan([_actor(69,38,45),_actor(1,6,31)],1,2,"A")
	var shot := Motion.plan([foe,_actor(444,8,53)],1,2,"A")
	for clip: Dictionary in [throw,shot]:
		var model: Dictionary = clip.models[1]
		var release: int = clip.release
		var frame := Motion.pose(clip,1,release+1).x
		var bare := Figures.compose(model,frame,true)
		var held := Figures.compose(model,frame)
		var no_gear := Figures.compose(model.merged({"gear":-1},true),frame)
		check(bare.get_used_rect().has_area(),"body stays visible")
		check((held.get_data()==no_gear.get_data())==(model.group==5),"bow stays, spear leaves")
		var missile := Motion.pose(clip,3,release+1)
		check(missile.x>=0 and Figures.compose(model,missile.x).get_used_rect().has_area(),"missile layer")
		check(Motion.pose(clip,3,release-1)==Motion.HIDDEN,"no early missile")
		check(Motion.pose(clip,2,release+1)==Motion.HIDDEN,"enemy projectile slot clear")
		var texture := Figures.new().texture(model,frame)
		check(texture.texture_filter==CanvasItem.TEXTURE_FILTER_NEAREST,"native pixels")
	for job in [0x16,0x17]:
		var model := Figures.select(_actor(19,job,1,"F"),1,1,1)
		var frame := 0x11 if job==0x16 else 0x13
		check(not Figures.compose(model,frame,true).get_used_rect().has_area(),"flash has no body")
		check(Figures.compose(model,frame).get_used_rect().has_area(),"sword flash")


func _extensions(mounted: Dictionary) -> void:
	var steps: Array = Numbers.normalize_ints(Figures._book.actions["19"]["7"][0].duplicate(true))
	check(steps.size()==13 and mounted.roles.size()==11,"M13 dispatch and layout coverage")
	for i in mounted.steps.size():
		check(steps[i].slice(0,3)==mounted.steps[i],"TS30 Q07 step "+str(i))
	for example: Array in mounted.roles:
		var who := _actor(example[0],example[1],75,"F" if example[0] in [59,63] else "M")
		var clip := Motion.plan([_actor(69,38,40),who],1,2,"A",true)
		var model: Dictionary = clip.models[1]
		var origin := "original" if example[1]==0x0d else "ts30"
		if example[3]==35:
			origin = "mounted_shared" if example[1] in [2,11] else "mounted"
		check(model.pack==0x13 and model.origin==origin,"mounted cast "+str(example)+" "+str(model))
		check(clip.release==71 and clip.contact==324,"mounted wind clock")
		for f in range(1,22):
			check(Figures.has_frame(model,f),"mounted layout "+str(f))
	var sword := {"item":21,"weapon":"提尔锋","art":"astra"}
	var stages := Windup.battle_stages(sword,true)
	check(stages.size()==2 and stages[0].key=="astra" and is_equal_approx(stages[0].duration*Motion.RATE,51),
		"sword skill prelude before the seal")
	check(stages[1].key=="relic" and is_equal_approx(stages[1].duration*Motion.RATE,41),"one seal per side")
	check(Windup.battle_stages(sword,false).size()==1,"skip a second seal")
	sword.part = 1
	check(Windup.battle_stages(sword,false).is_empty(),"no repeated activation")
	sword.reaction = "pavise"
	var block := Windup.battle_stages(sword,false)
	check(block.size()==1 and block[0].guard and is_equal_approx(Windup.duration(block)*Motion.RATE,5),
		"shield precedes even a later swing")
	sword.part = 0
	var combined := Windup.battle_stages(sword,false)
	check(combined.size()==2 and combined[0].key=="astra" and combined[1].key=="pavise" and
		is_equal_approx(Windup.duration(combined)*Motion.RATE,56),"sword art before guard")
	var all := Windup.battle_stages(sword,true)
	check(all.size()==3 and is_equal_approx(Windup.duration(all)*Motion.RATE,97) and
		Windup.sample(all,50.0/Motion.RATE).key=="astra" and Windup.sample(all,54.0/Motion.RATE).guard and
		Windup.sample(all,56.5/Motion.RATE).key=="relic","51 sword, five guard, 41 crest")
	for item in [58,59,60,61,66,71,76,82]:
		var who := _actor(1,67,item) if item<62 else _actor(10,52,item)
		var clip := Motion.plan([_actor(69,38,40),who],1,5,"A",true)
		if check(not clip.is_empty(),"siege "+str(item)):
			check(Motion.pose(clip,1,0).x>0 and Motion.pose(clip,0,0)==Motion.HIDDEN,"siege launch")
			check(Motion.pose(clip,1,clip.contact)==Motion.HIDDEN and Motion.pose(clip,0,clip.contact).x>0,"siege cut")


func _identity(key: String) -> Dictionary:
	var generic := key.begins_with("class_")
	var job := key.get_slice("_",1 if generic else 3)
	var who := {"key":"" if generic else key.get_slice("_job_",0),"job":"job_"+job}
	if generic:
		who.sex = key.get_slice("_",2)
		who.team = int(key.get_slice("_",3))
	return who


func _pixels(reference: Dictionary) -> void:
	# Hash only the supplied 128x128 canvases. The extra four rows below
	# the feet and equipment overlays are checked separately.
	var counts := [0,0]
	var book: Dictionary = Figures._book
	for archive: Dictionary in reference.archives:
		var stream := HashingContext.new()
		stream.start(HashingContext.HASH_SHA256)
		for entry: Array in archive.entries:
			var key: String = entry[0]
			var row: Array = book.casting[key] if archive.ts else book.actors[key][str(entry[1])]
			var model := {"sheet":int(row[2]),"palette":int(row[3]),"shield":-1,"gear":-1}
			for f: int in reference.layouts[entry[2]]:
				var img := Gallery.body(model,f)
				if not check(img!=null,"body canvas "+key+" F%02x" % f):
					return
				stream.update(img.get_data())
				counts[int(archive.ts)] += 1
		check(stream.finish().hex_encode()==archive.sha256,"RGBA differs from archive "+str(counts))
	check(counts==[22255,819],"complete image sets")


func _actors() -> Dictionary:
	var gear := {0:1,1:28,2:40,3:49,5:31,6:45,7:62,8:88,10:13}
	var examples := {}
	var book: Dictionary = Figures._book
	check(book.actors.size()==368 and book.casting.size()==39,"native keys and TS profiles")
	for key: String in book.actors:
		var who := _identity(key)
		for k: String in book.actors[key]:
			var row: Array = book.actors[key][k]
			var pack := int(row[0])
			var group := int(k)
			var item: int = 58 if pack==0x5c else gear[group]
			var model := Figures.select(who,1,2,item,group==10)
			if check(not model.is_empty() and model.pack==pack and model.sheet==row[2] and model.palette==row[3],
					"native appearance "+key+" group "+k):
				if not examples.has(pack):
					examples[pack] = who.merged({"item":item})
				if group==0:
					examples[pack+128] = who.merged({"item":15})
	for key: String in book.casting:
		var data: Array = book.casting[key]
		var model := {"sheet":int(data[2]),"palette":int(data[3]),"shield":int(data[4]),"gear":-1}
		var who := _identity(key)
		var cast := Figures.select(who,1,2,77)
		var added: bool = not book.actors.get(key,{}).has("7")
		var expected: Array = data if added else book.actors[key]["7"]
		check(cast.key==key and cast.pack==0x13 and cast.sheet==expected[2] and cast.palette==expected[3],
			"M13 dispatch preserves personal/new and native bodies "+key)
		check(cast.origin==("ts30" if added else "original"),"M13 priority "+key)
		for f in range(1,22):
			var frame := Figures.compose(model,f,true)
			check(frame!=null and frame.get_used_rect().has_area(),"TS30 body "+key+" F%02X" % f)
	return examples


func _recipient(examples: Dictionary, pack: int, distance: int) -> Dictionary:
	# At melee range these three packs are reached only by the original
	# empty-hand search, not by giving the recipient a ranged weapon.
	if distance==1:
		match pack:
			0x10: return _actor(68,6,-1,"F")
			0x1a: return _actor(68,16,-1)
			0x1e: return _actor(68,18,-1,"F")
	return examples[pack]


func _pan_terrain(clip: Dictionary, seen: Dictionary, label: String) -> void:
	# The normal shot follows the cartridge's full 256-column field.
	# Keep the opt-in fixed view bounded for the same set of motions.
	check(not Actors.split(clip),"native view by default "+label)
	clip = clip.merged({"fixed_camera":true})
	check(Actors.split(clip),"two-tile composition "+label)
	var a: int = clip.active
	var b := 1-a
	var returning: bool = clip.models[a].group==6
	var base := Actors.stances(clip,1920,7)
	var other := Vector2(1920-base.y,1920-base.x)
	var small := Actors.stances(clip,1280,5)
	for t in clip.ticks:
		var left := Motion.pose(clip,0,t,true)
		var right := Motion.pose(clip,1,t,true)
		var feet := Vector2i(left.y,right.y)
		var shot := Motion.pose(clip,a+2,t,true)
		var victim := right if b else left
		if clip.dodge>=0 and t>=clip.dodge:
			feet[b] += int(Motion.aim_offset(clip,t).x)
			var x := Actors.body_x(clip,b,t,victim,1280,5)
			var model: Dictionary = clip.models[b]
			var edges := Actors._sprites.texture(model,victim.x).edges
			var min_x := x-(edges.y if victim.w else edges.x)*5
			var max_x := x+(edges.x if victim.w else edges.y)*5
			check(min_x>=b*640 and max_x<=(b+1)*640,"evasion inside half %s tick %d" % [label,t])
			if t==clip.ticks-1 and Motion.aim_offset(clip,t).x==0:
				check(x==small[b],"completed return to stance "+label)
		if shot.x>=0:
			var pos := Actors.projectile_x(shot.y,feet,1920,7,returning,base)
			var back := Actors.projectile_x(256-shot.y,Vector2i(256-feet.y,256-feet.x),1920,7,returning,other)
			check(left.x>=0 and right.x>=0 and feet.x<feet.y and is_equal_approx(pos+back,1920),
				"projectile reflection %s tick %d" % [label,t])
			if returning:
				var x := Actors.projectile_x(shot.y,feet,1280,5,true,small)
				var edges := Actors._sprites.texture(clip.models[a],shot.x).edges
				check(x>=maxi(edges.x,edges.y)*5 and x<=1280-maxi(edges.x,edges.y)*5,
					"returning axe stays visible %s tick %d" % [label,t])
		if seen.has(feet) or clip.dodge>=0 and t>=clip.dodge:
			continue
		seen[feet] = true
		for screen: Vector2 in [Vector2(1280,5),Vector2(1920,6),Vector2(1920,7),Vector2(2560,10)]:
			var x := Actors.body_x(clip,0,t,left,screen.x,screen.y)
			var y := Actors.body_x(clip,1,t,right,screen.x,screen.y)
			var expected := Actors.stances(clip,screen.x,screen.y) if clip.has("stance") else Vector2(0.25,0.75)*screen.x
			check(x==expected.x and y==expected.y,"stationary feet %s tick %d" % [label,t])


func _pairs(examples: Dictionary, first: int) -> void:
	var left := first==0
	var tested := 0
	var exhaustive := "--all-pans" in OS.get_cmdline_user_args()
	var positions := {}
	var ticks := 0
	for key: String in Motion._direction(left).cases:
		if "." in key:
			continue
		var p := key.left(2).hex_to_int()
		var q := key.substr(2,2).hex_to_int()
		var distance := int(key.right(1))
		var target := _recipient(examples,q,distance)
		var sides := [examples[p],target] if left else [target,examples[p]]
		for word: String in ["A","M","B","D","Aa","Am","AaA","AmA","AAA"]:
			if not Motion._get_clip(key,word,left):
				continue
			var clip := Motion.plan(sides,first,distance,word)
			if not check(not clip.is_empty() and clip.pair==key and clip.left_opening==left,"select "+key+word):
				continue
			check(clip.contact<clip.ticks and clip.stop>=clip.contact and clip.release<=clip.contact,
				"markers "+key+word)
			check(clip.active==(first if word.right(1)==word.right(1).to_upper() else 1-first),"acting slot "+key+word)
			check((clip.dodge>=0)==(word.right(1).to_upper()=="M"),"dodge "+key+word)
			if exhaustive and distance==2:
				_pan_terrain(clip,positions,key+word)
				ticks += int(clip.ticks)
			for i in 2:
				var pose := Motion.pose(clip,i,clip.contact)
				check(pose.x>=0 and Figures.has_frame(clip.models[i],pose.x),"contact body "+key+word)
		tested += 1
	check(tested==2080,"one and two space matchups")
	if exhaustive:
		print("TERRAIN_PANS first=",first," frames=",ticks," positions=",positions.size())


func _camera(examples: Dictionary, first: int) -> void:
	var left := first==0
	# Use independently observed attacks that differ only in the next
	# speaker. Compare BOTH directions of the change, on all four slots.
	# With --all-pans this also checks every interchangeable base pair.
	var exhaustive := "--all-pans" in OS.get_cmdline_user_args()
	var pairs := 0
	var frames := 0
	for pair: String in Motion._direction(left).cases:
		if "." in pair or (not exhaustive and pair not in ["02132","02042","3c3c2"]):
			continue
		var models := []
		for i in 2:
			var pack := pair.substr(i*2,2).hex_to_int()
			var who: Dictionary = examples[pack] if i==0 else _recipient(examples,pack,int(pair[4]))
			models.append(Figures.select(who,i,int(pair[4]),who.item))
		for tag: String in ["<AA","<Aa","<Ma",">A",">Mm"]:
			if not exhaustive and tag!="<Aa":
				continue
			var simple := Motion._get_clip(pair,tag.substr(1),left)
			var turn := Motion._get_clip(pair,tag,left)
			if not simple or not turn:
				continue
			for offsets: Array in [[simple,turn],[turn,simple]]:
				var clip := Motion._read(offsets[0])
				var known := Motion._read(offsets[1])
				if clip.contact!=known.contact or clip.release!=known.release or clip.dodge!=known.dodge:
					continue
				if Motion._slot(clip,0,0)!=Motion._slot(known,0,0) or Motion._slot(clip,1,0)!=Motion._slot(known,1,0):
					continue
				for record: Dictionary in [clip,known]:
					record.models = models
					record.pair = pair
					record.first = 0
					record.left_opening = left
					record.support = false
				var end: int = known.ticks-1
				Motion._turn(clip,Motion._slot(known,0,end),Motion._slot(known,1,end))
				if not clip.has("turn_at"):
					continue
				var label := pair+" "+tag
				pairs += 1
				if not check(clip.ticks==known.ticks,"pan length "+label):
					continue
				for i in known.ticks:
					frames += 1
					for j in 4:
						if Motion.pose(clip,j,i)!=Motion.pose(known,j,i):
							check(false,"pan differs "+label+" at tick %d slot %d" % [i,j])
							return
	# On the left M13 vs M0E and M0F start and finish at the same
	# limit. There is no pan to replace in either of those two cases.
	var expected := 7600 if left else 7604
	check(pairs==(expected if exhaustive else 6),"camera cross-checks")
	if exhaustive:
		print("BATTLE_PANS first=",first," pairs=",pairs," frames=",frames)
	# Change the usual Fire counter to a longer spell. Let the same rider
	# cast again and verify that the camera is on the right actor at tick 0.
	var mage: Dictionary = examples[0x13].merged({"item":63},true)
	var sides := [mage,examples[0x02]] if first else [examples[0x02],mage]
	var prev := Motion.plan(sides,first,2,"Aa",false,false,"AaaAaAa")
	var next := Motion.plan(sides,first,2,"Aaa",false,false,"AaaAaAa")
	check(not prev.complete and prev.get("turn_by",0)==128 and prev.contact==254+int(left)
		and prev.ticks==391+int(left),"second spell pan")
	for slot in 4:
		check(Motion.pose(prev,slot,prev.ticks-1)==Motion.pose(next,slot,0),"repeated counter joins")


func _siege(examples: Dictionary, first: int) -> void:
	var left := first==0
	# The first shot cuts from the caster or ballista to the defender.
	# A further shot stays on that far screen, even after two misses.
	var tested := 0
	for key: String in Motion._direction(left).cases:
		if key[4]!="3" or int(key.get_slice(".",1)) not in [58,66,71,76,82]:
			continue
		var p := key.left(2).hex_to_int()
		var q := key.substr(2,2).hex_to_int()
		var item := int(key.get_slice(".",1))
		var actor: Dictionary = examples[p].merged({"item":item},true)
		var sides := [actor,examples[q]] if left else [examples[q],actor]
		for word: String in ["A","M","B","D","AA","MA","AM","MM","AB","AD","MB","MD","BA","DA"]:
			var label := key+" "+word
			var clip := Motion.plan(sides,first,5,word,true)
			if not check(not clip.is_empty() and clip.pair==key.left(5),"siege selection "+label):
				continue
			var fire := Motion.pose(clip,first,clip.release)
			var target := Motion.pose(clip,1-first,clip.contact)
			check(clip.release>=0 and clip.release<=clip.contact and clip.contact<clip.ticks,"siege clock "+label)
			check((fire.x>=0)==(word.length()==1),"siege source cut "+label)
			check(target.x>=0 and Figures.has_frame(clip.models[1-first],target.x),"siege landing "+label)
			var pair := Vector2i(0,12)
			var start := pair[first if word.length()==1 else 1-first]
			var end := pair[1-first]
			check(Terrain.shot(clip,pair,0)==Vector3i(start,start,0),"siege opening terrain "+label)
			check(Terrain.shot(clip,pair,clip.contact)==Vector3i(end,end,0),"visible impact terrain "+label)
			var arrival := Terrain.arrival_tick(clip)
			check((arrival==0)==(word.length()>1),"repeat stays on target "+label)
			if arrival>0:
				check(Motion.pose(clip,1-first,arrival-1).x<0 and Motion.pose(clip,1-first,arrival).x>=0
					and Terrain.shot(clip,pair,arrival).z==5,"switch under fade "+label)
			check((clip.dodge>=0)==word.ends_with("M"),"siege evade "+label)
			if clip.dodge>=0:
				check(clip.response>0 and Motion.pose(clip,1-first,clip.dodge).x>=0,"siege visible dodge "+label)
		tested += 1
	check(tested==880,"long range weapon and target combinations")


func _spell_tracks(examples: Dictionary, first: int) -> void:
	var left := first==0
	# A matching caster on a hit does not establish that the defender
	# uses the same body, camera or evade on a missed follow-up.
	var counts := [0,0]
	for key: String in Motion._direction(left).cases:
		if key[4]=="3" or "." not in key or Motion._get_clip(key,"S",left):
			continue
		var suffix := key.get_slice(".",1)
		if suffix in ["15","62"]:
			continue # These are the default sword and tome in the base pairs.
		var reply := suffix.begins_with("r")
		var item := int(suffix.trim_prefix("r"))
		var side := 1-first if reply else first
		var sides := [examples[key.substr(2,2).hex_to_int()],examples[key.left(2).hex_to_int()]]
		if left:
			sides.reverse()
		sides[side] = sides[side].merged({"item":item},true)
		var paths := ["Aa","Am","Ma","Mm","Aaa","Aam","Mmm"] if reply else ["A","M","AA","MA","AM","MM"]
		for word: String in paths:
			var label := key+" "+word
			var at := Motion._get_clip(key,word,left)
			if not check(at>0,"missing spell track "+label):
				continue
			var clip := Motion.plan(sides,first,int(key[4]),word)
			if not check(not clip.is_empty() and clip.offset==at and clip.active==side,"spell track "+label):
				continue
			check(clip.release>=0 and clip.release<=clip.contact and clip.contact<clip.ticks,"spell timing "+label)
			check((clip.dodge>=0)==word.to_upper().ends_with("M"),"spell evade "+label)
			var target := Motion.pose(clip,1-side,clip.contact)
			check(target.x>=0 and Figures.has_frame(clip.models[1-side],target.x),"spell target "+label)
		counts[int(reply)] += 1
	check(counts==[7832,4576],"measured spell variants by attacking side")


func _triples(first: int) -> void:
	var left := first==0
	# Count unique captured turns separately from playable combinations.
	# The shipped observations cover part of this matrix. A completed
	# capture can additionally be checked with --all-combinations.
	var strict := "--all-combinations" in OS.get_cmdline_user_args()
	var count := 0
	var exact := 0
	var drains := 0
	for key: String in Motion._direction(left).cases:
		var pair := key.left(5)
		var gear := key.get_slice(".",1) if "." in key else ""
		if pair[4]=="3" or gear in ["15","62"] or Motion._get_clip(key,"S",left):
			continue
		var reply := Motion._get_clip(pair,"Aa",left)>0
		var both := gear.is_empty() and Motion._get_clip(pair,"&Aa",left)>0
		if both:
			drains += 1
		for a: String in ["A","M"]:
			for b: String in ["A","M"]:
				for c: String in ["A","M"]:
					var words := [a+b+c]
					if reply:
						words += [a+b.to_lower()+c,a+b+c.to_lower(),a+b.to_lower()+c.to_lower()]
					for word: String in words:
						var answer := word[-1]==word[-1].to_lower()
						if not gear.is_empty() and answer!=gear.begins_with("r"):
							continue
						var offset := Motion._get_clip(key,word,left)
						if offset:
							exact += 1
						elif not strict:
							offset = Motion._lookup(key,word,false,"",left)
						if check(offset>0,"three strikes "+key+" "+word):
							var turn := Motion._read(offset)
							check((turn.dodge>=0)==(word[-1].to_upper()=="M") and turn.contact<turn.ticks,
								"hit or dodge on third strike "+key+" "+word)
						if both and word!=word.to_upper():
							check(Motion._get_clip(pair,"&"+word,left)>0,"draining exchange "+pair+" "+word)
						count += 1
	check(count==217536 and exact>=138621 and drains>=48,"three-strike inventory including unarmed recipients")
	if strict:
		check(exact==count and drains==212,"every third strike independently captured")
	print("BATTLE_TURNS first=",first," indexed=",exact," playable=",count," double_drain=",drains)


func _joins(examples: Dictionary) -> void:
	# The reference observes both weapons together. Playback assembles
	# separately encoded attacks. Never draw the final delimiter command.
	var file := FileAccess.get_file_as_string("res://validation/battle/joins.json")
	var cases: Array = Numbers.normalize_ints(JSON.parse_string(file))
	var ticks := 0
	for sample: Array in cases:
		var pair: String = sample[0]
		var seq: String = sample[3]
		var sides := []
		for i: int in [1,0]:
			var side: Dictionary = examples[pair.substr(2*i,2).hex_to_int()].duplicate()
			if sample[i+1]:
				side.item = sample[i+1]
			sides.append(side)
		for i in 3:
			var expected: Array = sample[4][i]
			var path := seq.left(i+1)
			var label := pair+" "+seq+" "+path
			var clip := Motion.plan(sides,1,int(pair[4]),path,seq==seq.to_upper(),false,seq)
			if not check(not clip.is_empty(),"joined attack "+label):
				continue
			var markers := [clip.ticks,clip.contact if clip.dodge<0 else -1,clip.dodge,clip.request]
			check(markers==expected.slice(0,4),"joined timing "+label)
			var digest := HashingContext.new()
			digest.start(HashingContext.HASH_SHA256)
			digest.update(_pose_bytes(clip,clip.ticks))
			check(digest.finish().hex_encode()==expected[4],"joined object tracks "+label)
			ticks += clip.ticks
	check(cases.size()==110 and ticks==110617,"three-attack reference sample")


static func left_samples() -> Dictionary:
	var path := "res://validation/battle/left.json"
	return Numbers.normalize_ints(JSON.parse_string(FileAccess.get_file_as_string(path)))


func _left_case(clips: Array, proof: Array, example: int) -> int:
	# F opens a new hardware battle. Its original OAM and palette
	# readback must match even when a reflected right attack would not.
	var positions := HashingContext.new()
	var pixels := HashingContext.new()
	for context in [positions,pixels]:
		context.start(HashingContext.HASH_SHA256)
	var elapsed := 0
	for clip: Dictionary in clips:
		var ticks := mini(clip.ticks,proof[0]-elapsed)
		positions.update(_pose_bytes(clip,ticks))
		for tick in ticks:
			pixels.update(_character_pixels(clip,tick))
		elapsed += ticks
		if elapsed==proof[0]:
			break
	check(elapsed==proof[0] and positions.finish().hex_encode()==proof[1],"left object slots "+str(example))
	check(pixels.finish().hex_encode()==proof[2],"left displayed pixels "+str(example))
	return elapsed


func _viewer(data: Dictionary, poses: Array) -> void:
	var other := left_samples()
	var left_ticks := 0
	var stage = load("res://tools/battle/viewer.tscn").instantiate()
	stage.original = data.scenarios
	stage.mounted = data.pixels.archives.back().entries
	stage.gallery.configure(data.pixels)
	var frames := 0
	for i in 83:
		if not check(stage.select_page(i) and stage.total>0,"viewer page "+str(i)):
			continue
		stage.seek(0)
		stage._command(KEY_TAB)
		var time: float = stage.cursor
		check(not stage.playing and stage.markers.has(int(time)),"seek to event "+str(i))
		if i>=44:
			check(stage.clips[0].models[1].key==stage.mounted[i-44][0],"viewer TS30 source "+str(i))
		else:
			var pixels := HashingContext.new()
			pixels.start(HashingContext.HASH_SHA256)
			for clip: Dictionary in stage.clips:
				for tick in clip.ticks:
					if clip.begin+tick>=poses[i][0]:
						break
					pixels.update(_character_pixels(clip,tick))
					frames += 1
			check(pixels.finish().hex_encode()==poses[i][2],"displayed character pixels in case %d" % (i+1))
		stage._command(KEY_M)
		check(stage.cursor==time and stage.clips[0].first==0,"viewer mirror "+str(i))
		stage._command(KEY_M)
		stage._command(KEY_F)
		var support: bool = stage.clips[0].support
		check(stage.left_opening!=support and stage.clips[0].first==int(support),"viewer native side "+str(i))
		if not support:
			if i<44:
				left_ticks += _left_case(stage.clips,other[str(i+1)],i+1)
			var offset: int = stage.clips[0].offset
			stage.seek(stage.total-1)
			stage._command(KEY_M)
			check(stage.clips[0].first==1 and stage.clips[0].left_opening and stage.clips[0].offset==offset
					and stage.cursor==stage.total-1,"preserve left opening on reflection "+str(i))
			stage._command(KEY_F)
			check(not stage.mirror and not stage.left_opening and stage.cursor==0,"new opening "+str(i))
		stage._command(KEY_DOWN)
		check(stage.page==(i+1)%83,"viewer next "+str(i))
	check(frames==7742,"captured character frames across 44 scenes")
	check(other.size()==42 and left_ticks==7527,"additional left-opening battle frames")
	stage._command(KEY_L)
	stage._command(KEY_G)
	stage._command(KEY_ENTER)
	check(stage.page==44 and stage.focus_index<0,"character catalogue")
	stage._command(KEY_R)
	if check(stage.recorded and stage.total==336 and stage.clips.size()==3,"unmodified input route"):
		_prologue(stage)
		_recordings(stage)
		stage._command(KEY_R)
		check(not stage.recorded and stage.page==44,"return to selected case")
		stage._command(KEY_V)
		check(stage.cinematic and stage.recorded and stage.cursor==0,"start HD battle from the TS archive")
		stage._command(KEY_R)
		check(not stage.cinematic and not stage.recorded and stage.page==44,"close HD battle to the TS archive")
	_gallery(stage)
	stage.free()


func _recordings(stage) -> void:
	var frames := 0
	for i in stage.presentation.all_records().size():
		var label := "viewer recording "+str(i+1)
		if not check(stage.recorded and stage.duel.index==i and stage.total==stage.duel.ticks,label):
			return
		frames += int(stage.total)
		stage._command(KEY_V)
		check(stage.cinematic and stage.presentation.portraits.size()==2,label+" HD")
		if stage.duel.pause>=0:
			check(stage.markers.get(166)=="对白" and stage.markers.has(stage.duel.fall),label+" variable hold")
		stage.seek(stage.total-1)
		stage._command(KEY_L)
		check(stage.focus_index==83+i,label+" recording selected in catalogue")
		if i==27:
			stage._command(KEY_HOME)
			stage._command(KEY_END)
			check(stage.focus_index==83+27,"last recording in catalogue")
			stage._command(KEY_UP)
			check(stage.focus_index==83+23,"up one row from the last recording")
			stage._command(KEY_DOWN)
			check(stage.focus_index==83+27 and stage.cursor==stage.total-1,"down retains frame")
		stage._command(KEY_ESCAPE)
		check(stage.focus_index==-1 and stage.cursor==stage.total-1 and stage.cinematic,label+" close catalogue")
		var digits: Vector2i = stage.life(stage.clips[-1],stage.clips[-1].ticks-1)
		var first: int = stage.clips[0].first
		stage._command(KEY_M)
		check(stage.clips[0].first==1-first and stage.cursor==stage.total-1 and
			stage.life(stage.clips[-1],stage.clips[-1].ticks-1)==Vector2i(digits.y,digits.x),label+" reflected end")
		stage._command(KEY_M)
		stage._command(KEY_ESCAPE)
		stage._command(KEY_DOWN)
	check(frames==11221 and stage.duel.index==0,"twenty-eight recordings and wrap")
	stage._command(KEY_L)
	stage._command(KEY_U)
	check(stage.cinematic and stage.level_preview and stage.focus_index<0,"open level preview")
	stage.seek(29)
	stage._command(KEY_M)
	check(stage.level_preview and stage.cursor==29 and stage.clips[-1].sides[0].team==0,"mirror recipient")
	stage._command(KEY_M)
	stage._command(KEY_END)
	check(stage.cursor==59,"one second level preview")
	stage._command(KEY_U)
	check(not stage.level_preview and stage.total==336,"unmodified prologue timing")
	stage._command(KEY_T)
	check(stage.cinematic and stage.duel.mounted and stage.markers.has_all([71,436,535,585,950,1013]),
		"TS30 preview shortcut")
	stage._command(KEY_C)
	check(stage.cinematic and stage.duel.infantry and stage.markers.has_all([24,108])
		and stage.clips[0].models[1].key=="person_39_job_3f","Patty wind shortcut")
	stage._command(KEY_DOWN)
	check(stage.duel.infantry and stage.total==612 and stage.clips[0].models[1].key=="person_39_job_40"
		and stage.clips[2].complete and stage.clips[2].begin+stage.clips[2].contact==463
		and stage.markers[176]=="连续" and stage.markers[353]=="追击","thief fighter follow-up")
	for speed in [1,2,3]:
		stage.battle_speed = speed
		stage.cursor = 495
		stage.playing = true
		stage._process(57.25/(Motion.RATE*speed))
		check(floori(stage.cursor)==552,"HD scattering retains the last frame")
		stage._process(1.0/(Motion.RATE*speed))
		check(floori(stage.cursor)==0,"no idle wait after scattering")
	stage.battle_speed = 1
	stage._command(KEY_V)
	stage.cursor = 495
	stage.playing = true
	stage._process(116.25/Motion.RATE)
	check(floori(stage.cursor)==611,"the raw recording keeps its full palette sequence")
	stage._command(KEY_V)
	stage.seek(0)
	stage._command(KEY_L)
	stage._command(KEY_RIGHT)
	stage._command(KEY_RIGHT)
	stage._command(KEY_ENTER)
	check(stage.cinematic and stage.duel.infantry and stage.clips[0].models[1].key=="person_3e_job_32",
		"open dancer from the replay list")
	stage._command(KEY_H)
	check(stage.cinematic and stage.duel.distance==4 and stage.markers.get(131)=="切景"
		and stage.duel.ground=="森林 · 平原","siege camera shortcut")
	stage._command(KEY_DOWN)
	check(stage.duel.distance==2 and stage.clips[0].sides[0].terrain==15
		and stage.clips[1].active==0,"bridge counterattack")
	stage._command(KEY_DOWN)
	check(stage.duel.distance==2 and stage.clips[0].sides[1].terrain==18
		and stage.total==637 and stage.clips[3].complete and stage.clips[3].contact==57
		and stage.markers[410]=="突击","village pursuit")
	stage._command(KEY_L)
	stage._command(KEY_J)
	for sword in range(15,20):
		var cast: Dictionary = stage.clips[0]
		check(stage.cinematic and stage.duel.distance==2 and cast.models[cast.active].item==sword
			and stage.markers[cast.release]=="施法","equipped magic sword "+str(sword))
		if sword==16:
			check(stage.life(cast,cast.contact)==Vector2i(35,14) and
				stage.life(cast,cast.contact+3)==Vector2i(32,15) and
				stage.life(cast,cast.ticks-1)==Vector2i(22,26),"Earth Sword drain")
		stage._command(KEY_DOWN)
	check(stage.clips[0].models[1].item==31 and stage.markers[76]=="离手","javelin follow-up")
	stage._command(KEY_DOWN)
	check(stage.clips[0].models[1].item==62 and stage.markers[17]=="施法","Fire tome")
	stage._command(KEY_DOWN)
	check(stage.clips[0].models[1].item==17 and stage.markers[156]=="闪避","Thunder Sword evasion")
	stage._command(KEY_DOWN)
	check(stage.clips[0].models[1].item==49 and stage.markers[50]=="闪避"
		and stage.markers[200]=="命中","bow evasion followed by a hit")
	stage._command(KEY_DOWN)
	check(stage.total==785 and stage.clips.size()==6 and stage.clips[5].complete
		and stage.markers[265]=="追击" and stage.markers[410]=="突击"
		and stage.markers[460]=="闪避" and stage.markers[675]=="追击"
		and stage.markers[725]=="闪避","two rounds keep their timing through three retreats")
	stage._command(KEY_DOWN)
	stage._command(KEY_V)
	check(stage.duel.index==0 and not stage.cinematic,"return from terrain encounters")
	stage._command(KEY_L)
	stage._command(KEY_T)
	check(stage.cinematic and stage.duel.mounted and stage.total==1130,"open TS30 from the replay list")
	stage._command(KEY_L)
	for group: int in [0,44,83]:
		stage._command(KEY_TAB)
		check(stage.focus_index==group,"cycle between original actions, TS30 and input recordings")
	stage._command(KEY_ENTER)
	check(stage.cinematic and stage.duel.index==0,"return to first encounter")
	stage._command(KEY_V)


func _gallery(stage) -> void:
	var album = stage.gallery
	check(album.units.size()==363 and album.groups.size()==6,"all six figure archives")
	stage._command(KEY_B)
	stage._command(KEY_END)
	check(album.frame==20,"TS30 body strip")
	stage._command(KEY_ESCAPE)
	stage._command(KEY_P)
	stage._command(KEY_G)
	stage._command(KEY_PAGEDOWN)
	stage._command(KEY_ENTER)
	check(stage.figure==83 and album.index<0,"select from second promotion page")
	stage._command(KEY_P)
	check(stage.figure<0 and stage.page==44,"return to TS30")
	var modes := 0
	var attacks := 0
	var frames := 0
	for i in album.units.size():
		var unit: Dictionary = album.units[i]
		stage.mirror = bool(i%2)
		for j in unit.modes.size():
			var mode: Array = unit.modes[j]
			var expected: Array = Figures._book.actors[mode[0]][str(mode[1])]
			var support: bool = mode[1] in [8,10]
			modes += 1
			for action in (1 if support else 4):
				var label := "%s group %d action %d" % [mode[0],mode[1],action]
				if not check(stage.select_figure(i,j,action),"gallery "+label):
					continue
				var clip: Dictionary = stage.clips[0]
				var model: Dictionary = clip.models[clip.first]
				check(model.key==mode[0] and model.pack==expected[0] and model.sheet==expected[2] and
					model.palette==expected[3] and model.item==mode[5],"original appearance "+label)
				check(clip.support==support and (clip.dodge>=0)==(action==1) and
					clip.has("collapse")==(action==3) and stage.total>clip.contact,"action "+label)
				if not support:
					check(clip.has("single_clock") and clip.closed,"measured gallery ending "+label)
				if action==0:
					stage.seek(clip.contact)
					stage._command(KEY_B)
					stage._command(KEY_END)
					frames += album.frame+1
					check(stage._entry()==mode and album.frame+1==album.layouts[mode[2]].size(),"frames "+label)
					stage._command(KEY_B)
					check(album.frame==-1 and stage.cursor==clip.contact,"restore animation "+label)
				attacks += 1
	check(modes==861 and frames==22255 and attacks==3105,"all gallery actions and layouts")


func _character_pixels(clip: Dictionary, tick: int, mirrored := false) -> PackedByteArray:
	# Composite the four in-game sprites on the original pixel grid. The
	# reference reads the displayed OBJ list and VRAM, not our frame sets.
	var canvas := Image.create_empty(256,128,false,Image.FORMAT_RGBA8)
	for slot: int in Actors.ORDER[clip.active]:
		var pose := Motion.pose(clip,slot,tick,true)
		if pose.x<0:
			continue
		var tone := Motion.display_tone(clip,tick,clip.damage) if slot==1-clip.active else 0
		var image := Figures.compose(clip.models[slot%2],pose.x,false,tone)
		if pose.w:
			image.flip_x()
		var at := Vector2i(pose.y,pose.z)-Vector2i(Figures.PIVOT)
		canvas.blend_rect(image,Rect2i(Vector2i.ZERO,Figures.SIZE),at)
	if mirrored:
		canvas.flip_x()
	return canvas.get_data()


func _hardware_colors(index: int, tone: int, page := 0) -> PackedByteArray:
	# Recover the 15 BGR555 words from the expanded palette. Ink zero
	# is transparent on each of the two original pages.
	var palette := Figures._palette(index,tone)
	var words := PackedByteArray()
	words.resize(30)
	for i in 15:
		var rgb := 0
		for ch in 3:
			rgb |= roundi(((palette[16*page+i+1]>>(8*ch))&255)*31.0/255.0)<<(5*ch)
		words.encode_u16(i*2,rgb)
	return words


func _team_colors() -> void:
	var file := FileAccess.get_file_as_string("res://validation/battle/colors.json")
	var reference: Dictionary = Numbers.normalize_ints(JSON.parse_string(file))
	var digest := HashingContext.new()
	digest.start(HashingContext.HASH_SHA256)
	for row: Array in reference.actors:
		var who := _actor(row[0],row[1],row[3],"F" if row[2] else "M")
		for team in 2:
			who.team = team
			var model := Figures.select(who,1-team,row[4],row[3])
			var mirrored := Figures.select(who,team,row[4],row[3])
			if not check(not model.is_empty() and model==mirrored,"allegiance independent of side "+who.key):
				continue
			for page in row[5]:
				digest.update(_hardware_colors(model.palette,0,page))
	check(reference.actors.size()==198 and digest.finish().hex_encode()==reference.sha256,
		"396 original palettes for named appearances on both sides")
	digest.start(HashingContext.HASH_SHA256)
	for actor: int in reference.sages:
		var who := _actor(actor,58,77,"F")
		for team in 2:
			who.team = team
			var model := Figures.select(who,1-team,2,77)
			if check(not model.is_empty(),"Sage palette "+who.key):
				digest.update(_hardware_colors(model.palette,0))
	check(reference.sages.size()==71 and digest.finish().hex_encode()==reference.sage_sha256,
		"142 personal and class palettes across the first enemy ID")
	_unarmed(reference)


func _unarmed(reference: Dictionary) -> void:
	# With no item the ROM searches its job table in the original order.
	# This also covers civilians, a staff-first class, and unarmed flyers.
	var digest := HashingContext.new()
	digest.start(HashingContext.HASH_SHA256)
	var enemy := _actor(49,39,40)
	for row: Array in reference.unarmed:
		var who := _actor(row[0],row[1],-1,"F" if row[2] else "M")
		for team in 2:
			who.team = team
			var sides := [enemy,who] if team==0 else [who,enemy]
			var clip := Motion.plan(sides,team,1,"A",true)
			var label := "unarmed "+str([row,team])
			if not check(not clip.is_empty(),label):
				continue
			var target := 1-team
			var model: Dictionary = clip.models[target]
			var raw := Motion.pose(clip,target,0)
			if not check(model.pack==row[3] and model.idle==row[4] and model.gear==-1 and
					raw==Vector4i(row[4],192-128*team,100,team),label+" dispatch"):
				continue
			var pose := Motion.pose(clip,target,0,true)
			var image := Figures.compose(model,pose.x)
			if not check(image!=null,label+" layout"):
				continue
			if pose.w:
				image.flip_x()
			# Each defender occupies one half of the 256x128 stage.
			var canvas := Image.create_empty(128,128,false,Image.FORMAT_RGBA8)
			var at := Vector2i(pose.y%128,pose.z)-Vector2i(Figures.PIVOT)
			canvas.blend_rect(image,Rect2i(Vector2i.ZERO,Figures.SIZE),at)
			digest.update(canvas.get_data())
	check(reference.unarmed.size()==371 and reference.unarmed_carry==20 and
			digest.finish().hex_encode()==reference.unarmed_sha256,
		"742 unarmed openings, both factions, including shields and partial uploads")


func _prologue(stage) -> void:
	var poses := HashingContext.new()
	var health := HashingContext.new()
	var colors := HashingContext.new()
	var sprites := HashingContext.new()
	for digest in [poses,health,colors,sprites]:
		digest.start(HashingContext.HASH_SHA256)
	var record: Dictionary = stage.duel
	check(record.entry==Motion.ENTRY_TICKS and record.fall==219,"real idle and defeat timing")
	var front := 1
	for clip: Dictionary in stage.clips:
		poses.update(_pose_bytes(clip,clip.ticks))
		for tick in clip.ticks:
			sprites.update(_character_pixels(clip,tick))
			var hp: Vector2i = stage.life(clip,tick)
			health.update(PackedByteArray([hp.y,hp.x]))
			# The two OBJ palette banks follow the attacker. On a handover
			# their uploads take effect one tick after dispatch.
			for side in [front,1-front]:
				var tone := 0 if side==clip.active else Motion.tone(clip,tick,clip.damage)
				colors.update(_hardware_colors(clip.models[side].palette,tone))
			front = clip.active
	check(poses.finish().hex_encode()==record.poses,"all four original object slots for 336 ticks")
	check(health.finish().hex_encode()==record.hp,"both original HP counters for 336 ticks")
	check(colors.finish().hex_encode()==record.palettes,"both original body palettes for 336 ticks")
	check(sprites.finish().hex_encode()==record.sprites,"336 displayed character frames including weapons, mounts and shields")
	stage.seek(139)
	stage._command(KEY_V)
	check(stage.cinematic and not stage.playing and stage.cursor==139 and stage.presentation.portraits.size()==2,
		"open HD preview at the same counter frame")
	stage._command(KEY_M)
	var reverse: Dictionary = stage.presentation.snapshot(stage.clips[1],1)
	check(stage.cinematic and reverse.source==1 and reverse.sides[1].actor==69 and reverse.hp==[35,17],
		"counter keeps its portrait and HP when mirrored")
	stage._command(KEY_ESCAPE)
	check(not stage.cinematic and stage.recorded and stage.cursor==139,
		"close HD preview without leaving the input replay")
	check(stage.recorded and stage.cursor==139 and stage.life(stage.clips[1],38)==Vector2i(34,17),
		"mirror the actual counterattack without rewinding")
	sprites.start(HashingContext.HASH_SHA256)
	for clip: Dictionary in stage.clips:
		for tick in clip.ticks:
			sprites.update(_character_pixels(clip,tick,true))
	check(sprites.finish().hex_encode()==record.sprites,"mirrored character pixels for 336 ticks")
	stage._command(KEY_TAB)
	check(stage.cursor==164,"seek to the original pursuit")
	stage._command(KEY_M)


static func route_samples() -> Array:
	return Prologue.inputs()


static func route_clips(row: Dictionary) -> Array:
	return Prologue.sequence(row)


func _routes() -> void:
	var count := 0
	var frames := 0
	for record: Dictionary in route_samples():
		count += 1
		var label := "controller route #%d " % count
		var clips := route_clips(record)
		if not clips.is_empty():
			check(clips[0].record==count-1 and Prologue.snapshot(clips[0],0).has("left")==(count==1),
				label+"provide weapon uses only with a matching campaign inventory")
		if not check(clips.size()==record.attacks.size(),label+"attack count"):
			continue
		var poses := HashingContext.new()
		var health := HashingContext.new()
		var colors := HashingContext.new()
		var sprites := HashingContext.new()
		for digest in [poses,health,colors,sprites]:
			digest.start(HashingContext.HASH_SHA256)
		var front := 1
		var end := 0
		var fall := -1
		for i in clips.size():
			var clip: Dictionary = clips[i]
			var strike: Array = record.attacks[i]
			check(clip.active==1-(strike[1]&1) and clip.begin==strike[0],label+"dispatcher")
			var release: int = -1 if clip.release<0 else clip.begin+clip.release
			var moment: int = clip.dodge if clip.dodge>=0 else clip.contact
			check(release==strike[2] and clip.begin+moment==strike[3],label+"release, evade or contact")
			if clip.has("collapse"):
				fall = clip.begin+clip.collapse
			poses.update(_pose_bytes(clip,clip.ticks))
			for t in clip.ticks:
				sprites.update(_character_pixels(clip,t))
				var hp := preload("res://tools/battle/viewer.gd").life(clip,t)
				health.update(PackedByteArray([hp.y,hp.x]))
				for side in [front,1-front]:
					var tone := 0 if side==clip.active else Motion.tone(clip,t,clip.damage)
					colors.update(_hardware_colors(clip.models[side].palette,tone))
				front = clip.active
			end += int(clip.ticks)
		check(end==record.ticks and fall==record.fall,label+"end of exchange")
		check(poses.finish().hex_encode()==record.poses,label+"object positions")
		check(health.finish().hex_encode()==record.hp,label+"HP transitions")
		check(colors.finish().hex_encode()==record.palettes,label+"color uploads")
		check(sprites.finish().hex_encode()==record.sprites,label+"visible character pixels")
		frames += end
	check(count==10 and frames==3388,"both controller routes including two different dialogue lengths")


func _retained_layouts() -> void:
	var soldier := _actor(69,38,40)
	var pegasus := _actor(20,16,1,"F")
	var flight := Motion.plan([soldier,pegasus],1,1,"A")
	var native := Motion.pose(flight,1,118)
	var sampled := Motion.pose(flight,1,118,true)
	var model: Dictionary = flight.models[1]
	var tile := int(Figures.retained(model,9)["7"])
	check(native.x==9 and sampled.x==tile,"Pegasus keeps the two slots copied by F07")
	check(Figures.compose(model,native.x).get_data()!=Figures.compose(model,tile).get_data(),
		"retained slots affect the wing")
	var follow := Motion.plan([soldier,pegasus],1,1,"AaA")
	check(Motion.pose(follow,1,0,true).x==tile,"follow-up can seek directly to the retained wing")
	var spear := Motion.plan([soldier,_actor(44,19,28)],1,1,"AaA")
	var base := Motion.pose(spear,1,4)
	var target := int(Figures.retained(spear.models[1],8)["5"])
	check(base.x==8 and Motion.pose(spear,1,4,true).x==target,"wyvern slot 35 from F05")
	var idle := Motion.plan([soldier,_actor(20,16,31,"F")],1,2,"A")
	var entered := Motion.pose(idle,1,0,true)
	var original := Motion.pose(idle,1,0)
	var entry := Figures.retained(idle.models[1],original.x)
	check(entered.x==int(entry["-1"]) and entered.x!=original.x,"no field tiles on entry")
	check(entered.y==original.y and entered.z==original.z and entered.w==original.w,"entry keeps its position")


func _exchanges(examples: Dictionary, first: int) -> void:
	var db := Motion._direction(first==0)
	var catalog := {}
	var closures := 0
	for name: String in ["standard","extended","v13","mounted","ranged","camera_paths","v16","camera_turns"]:
		var text := FileAccess.get_file_as_string("res://validation/battle/"+name+".json")
		for key: String in JSON.parse_string(text):
			catalog[key] = true
	check(catalog.size()==db.exchanges.size(),"complete campaign exchange inventory")
	for key: String in catalog:
		var parts := key.split("_")
		var pair := parts[0]
		var path := parts[3]
		var sides := []
		for i: int in [first,1-first]:
			var style := pair.substr(2*i,2).hex_to_int()
			var actor: Dictionary = examples[style].duplicate()
			if int(parts[1+i]):
				actor.item = int(parts[1+i])
			elif style==0x3c:
				# The catalog uses item zero for a passive, unarmed mage.
				actor = _actor(10,52,-1)
			sides.append(actor)
		var expected: Array = db.exchanges.get(key,[])
		if not check(expected.size()==path.length(),"complete script "+key):
			continue
		for i in path.length():
			var tag := path.left(i+1)
			var clip := Motion.plan(sides,first,int(pair.right(1)),tag,path==path.to_upper(),false,path)
			if not check(not clip.is_empty() and clip.complete and clip.left_opening==(first==0)
					and clip.offset==expected[i],"native sequence "+key+" "+tag):
				continue
			check(clip.contact<clip.ticks and clip.stop>=clip.contact and clip.release<=clip.contact,
				"complete markers "+key+" "+tag)
			check((clip.dodge>=0)==(path[i].to_upper()=="M"),"complete evade "+key+" "+tag)
			for side in 2:
				var state := Motion.pose(clip,side,clip.contact,true)
				if clip.distance==3 and side==clip.active:
					check(state==Motion.HIDDEN,"far screen "+key+" "+tag)
				else:
					check(state.x>=0 and Figures.has_frame(clip.models[side],state.x),"visible body "+key+" "+tag)
			if tag!=path:
				check(not clip.has("endings"),"premature end "+key+" "+tag)
				_counter(clip,key,false)
				continue
			var mark := path.right(1).to_upper()
			for killed: bool in [false,true]:
				if killed and mark not in ["A","D"]:
					continue
				var end := clip.duplicate()
				Motion.finish(end,killed)
				check(end.get("closed",false) and end.final and end.ticks==end.stop+1,"terminal clock "+key)
				if first==0 and key=="2a0e2_65_0_M":
					# This cast advances one tick earlier before a subsequent
					# dispatch. A real ending starts its dodge one tick later.
					check(clip.release==69 and end.release==69 and clip.dodge==410 and end.dodge==411
							and clip.ticks==607 and end.ticks==615,"left spell phase on final miss")
				else:
					check(end.dodge==clip.dodge and end.release==clip.release and end.contact==clip.contact,
						"same attack before recovery "+key)
				check(end.has("collapse")==killed,"only a true defeat plays the full exit "+key)
				if killed:
					check(end.collapse+117==end.ticks and end.collapse>end.contact,"defeat duration "+key)
				_counter(end,key,killed)
				if killed or mark!="D":
					closures += 1
	check(closures==7458,"terminal observations")


func _counter(clip: Dictionary, key: String, fallen: bool) -> void:
	if clip.dodge>=0:
		return
	var heavy := clip.duplicate()
	Motion.react(heavy,99,false)
	var variation := 1 if clip.has("full_endings") else 0
	# Measured nonterminal spell exceptions. Keep the sign of the
	# VBlank shift as well as the three independent time markers.
	var shift := 0
	if clip.path=="A":
		if key=="2a211_75_0_Aa" and not clip.left_opening:
			shift = -1
			check(heavy.release==69 and heavy.contact==322 and heavy.ticks==430,"full spell before a counter")
		if key=="b9362_16_0_AA" and clip.left_opening:
			shift = 1
			check(heavy.release==15 and heavy.contact==410 and heavy.ticks==659,"sword before a second hit")
		if key=="ba372_16_0_Aa" and clip.left_opening:
			shift = -1
			check(heavy.release==15 and heavy.contact==410 and heavy.ticks==699,"sword before a reply")
	check(heavy.measured and absi(heavy.contact-clip.contact-shift)<=variation and heavy.ticks>=heavy.contact+99,
		"HP countdown after a full hit "+key)
	if fallen:
		check(heavy.collapse+117==heavy.ticks and heavy.collapse>heavy.contact+99,"HP before defeat "+key)
	if heavy.has("wait_at"):
		for side in 4:
			var last: int = heavy.wait_at-1
			check(Motion.pose(heavy,side,last+heavy.extra)==Motion.pose(clip,side,last),
				"stationary before the next pan "+key)
			check(Motion.pose(heavy,side,heavy.ticks-1)==Motion.pose(clip,side,clip.ticks-1),
				"same recovery after the HP delay "+key)
	if fallen or clip.path.right(1).to_upper()=="D":
		return
	for blocked: bool in [true,false]:
		var light := clip.duplicate()
		Motion.react(light,0,blocked)
		shift = 0
		if blocked and clip.left_opening and clip.path=="A":
			if key=="3c001_65_0_Aa":
				shift = -1
				check(light.release==17 and light.contact==434 and light.ticks==586,"Pavise spell before a counter")
			if key=="3c372_70_0_Aa":
				shift = 1
				check(light.release==17 and light.contact==212 and light.ticks==399,"Pavise delays a spell")
			if key=="ba372_16_0_Aa":
				shift = -1
				check(light.release==15 and light.contact==410 and light.ticks==699,"Pavise advances a sword")
		check(light.measured and absi(light.contact-clip.contact-shift)<=variation and light.ticks>light.contact,
			"zero damage or Pavise "+key)
		check(Motion.tone(light,light.contact+1,0)==0,"no false flash "+key)


func _single_attacks(examples: Dictionary, first: int) -> void:
	var left := first==0
	# Force the general lookup, without borrowing even one whole exchange
	# from the three campaigns. Exercise both measured directions.
	var count := 0
	var moves := 0
	var outcomes := 0
	for key: String in Motion._direction(left).singles:
		var pair := key.left(5)
		var p := pair.left(2).hex_to_int()
		var q := pair.substr(2,2).hex_to_int()
		var n := int(pair.right(1))
		var actor: Dictionary = examples[p]
		if "." in key:
			actor = actor.merged({"item":int(key.get_slice(".",1))},true)
		var sides := [examples[q],actor] if first else [actor,examples[q]]
		var miss_exit := n!=3 or p not in [0x04,0x28,0x34,0x38]
		for word: String in ["A","M","B","D"]:
			var label := key+" "+word
			var clip := Motion.plan(sides,first,n,word,true)
			if not check(not clip.is_empty() and clip.pair==pair,"single strike selection "+label):
				continue
			if word=="M" and not miss_exit:
				Motion.finish(clip,false)
				check(clip.dodge>=0 and clip.ticks>clip.dodge and not clip.has("single_clock"),
					"bow dodge without a terminal command "+label)
				continue
			moves += 1
			for lethal: bool in [false,true]:
				if lethal and word not in ["A","D"]:
					continue
				var end := clip.duplicate()
				Motion.finish(end,lethal)
				if not check(end.has("single_clock") and end.closed and end.ticks==end.stop+1,
						"measured terminal command "+label):
					continue
				check(end.has("collapse")==lethal and end.ticks>end.contact and end.release<=end.contact,
					"end markers "+label)
				check((end.dodge>=0)==(word=="M"),"terminal dodge "+label)
				var at := Motion.pose(end,1-first,end.contact)
				check(at.x>=0 and Figures.has_frame(end.models[1-first],at.x),"target on screen "+label)
				if word=="D" and not lethal:
					continue  # A nonlethal arena duel stops before the fall.
				outcomes += 1
				if word!="M":
					_counter(end,label,lethal)
				if lethal:
					check(end.collapse+117==end.ticks and end.collapse>end.contact,"complete defeat "+label)
		count += 1
	check(count==10732 and moves==42768 and outcomes==53500,"all independent single-attack endings")


func _single_variations(examples: Dictionary) -> void:
	# The same spell changes phase at maximum HP even in a known
	# exchange. Read the single-attack trial only for that exact ending.
	var flame: Dictionary = examples[0x2a].merged({"item":65},true)
	for sequence: String in ["A",""]:
		for amount: int in [3,99]:
			var cast := Motion.plan([flame,examples[0x0e]],0,2,"A",true,false,sequence)
			Motion.finish(cast,true)
			Motion.react(cast,amount,false)
			check(cast.complete==(not sequence.is_empty()) and cast.measured and cast.contact==455-int(amount==99)
				and cast.ticks==732-int(amount==99) and cast.collapse==cast.ticks-117,
				"left spell phase before defeat "+sequence+str(amount))
	# The target can change the length of an otherwise identical zero
	# damage attack by one tick, even for the same rider and weapon.
	for target: int in [0x00,0x36]:
		var steel := Motion.plan([examples[target],examples[0x0e]],1,1,"A",true)
		Motion.finish(steel,false)
		Motion.react(steel,0,false)
		check(steel.contact==76 and steel.ticks==(89 if not target else 90),"target-dependent recovery")
	# With a flying target, the original spell can cross a frame boundary
	# before damage is applied. Check both the impact and the final tick.
	var caster: Dictionary = examples[0x13].merged({"item":82},true)
	for row: Array in [["A",false,3,558,712],["A",true,3,559,830],["A",true,99,558,829],
			["A",false,99,559,713],["B",false,3,559,713],["B",false,0,558,712]]:
		var spell := Motion.plan([examples[0x19],caster],1,3,row[0],true)
		Motion.finish(spell,row[1])
		Motion.react(spell,row[2],row[2]==0)
		check(spell.contact==row[3] and spell.ticks==row[4],"Fenrir over a flyer "+str(row))


func _defeat(examples: Dictionary) -> void:
	var sides := [examples[0x36],examples[0x0e]]
	var alive := Motion.plan(sides,1,1,"A",true,false,"A")
	var dead := alive.duplicate()
	Motion.finish(alive,false)
	Motion.finish(dead,true)
	check(alive.contact==76 and alive.ticks==108,"normal resolution")
	check(dead.contact==76 and dead.collapse==108 and dead.ticks==225,"final blow and palette recovery")
	for sample: Array in [[0,false,90],[0,true,109],[1,false,108],[25,false,108],[26,false,109],[99,false,182]]:
		var hit := alive.duplicate()
		Motion.react(hit,sample[0],sample[1])
		check(hit.ticks==sample[2] and hit.contact==76,"counter length "+str(sample))
	for i in range(-1,101):
		check(roundi(99*Motion.damage_progress(99,i))==clampi(i+1,0,99),"one point per frame")
	# Sol subtracts one point per tick and heals on every fourth tick.
	# When only five HP are missing the larger damage counter wins.
	for sample: Array in [[16,16,128],[30,30,184],[30,5,94]]:
		var sol := Motion.plan([examples[0x36],examples[0x20]],1,1,"A",true,false,"A")
		Motion.finish(sol,false)
		Motion.react(sol,sample[0],false,sample[1])
		check(sol.contact==57 and sol.ticks==sample[2],"two simultaneous counters "+str(sample))
	var retreat := Motion.plan(sides,1,1,"D",true,false,"D")
	Motion.finish(retreat,false)
	check(retreat.contact==114 and retreat.ticks==146 and not retreat.has("collapse"),"nonlethal duel")
	var thrown := Motion.plan([examples[0x36],examples[3]],1,2,"A",true,false,"A")
	Motion.finish(thrown,true)
	check(thrown.contact==72 and thrown.collapse==211 and thrown.ticks==328,"recenter after catching an axe")
	check(Motion.pose(thrown,0,165).y<0 and Motion.pose(thrown,0,211).y>0,"return to the defeated target")
	var longer := thrown.duplicate()
	Motion.react(longer,99,false)
	check(longer.contact==72 and longer.collapse==220 and longer.ticks==337,"wait after catching a weapon")
	for i: int in thrown.ticks:
		var cursor := i+9 if i>165 else i
		for slot in 4:
			check(Motion.pose(longer,slot,cursor)==Motion.pose(thrown,slot,i),"same axe catch and return pan")
	for t in dead.ticks:
		check(Motion.tone(dead,t,0)==0,"no palette change without damage")
	var shades := [0,1,24,0,0,25,0,25,26,40,40]
	var ticks := [76,77,100,101,116,117,118,166,167,223,224]
	for i in ticks.size():
		check(Motion.tone(dead,ticks[i],3)==shades[i],"measured palette at "+str(ticks[i]))
	var model: Dictionary = dead.models[0]
	var frame: int = model.idle
	var base := Figures.compose(model,frame)
	var first := Figures.compose(model,frame,false,Motion.tone(dead,77,3))
	var last := Figures.compose(model,frame,false,Motion.tone(dead,223,3))
	for image: Image in [first,last]:
		check(image.get_used_rect()==base.get_used_rect(),"equipment and body keep their outlines")
		var color := Color.WHITE if image==first else Color.BLACK
		var same := true
		for y in Figures.SIZE.y:
			for x in Figures.SIZE.x:
				var pixel := image.get_pixel(x,y)
				if pixel!=(color if base.get_pixel(x,y).a else Color(0,0,0,0)):
					same = false
					break
		check(same,"flash and last silhouette include every visible pixel")
	check(Figures.compose(model,frame).get_data()==base.get_data(),"palette restored after seeking")


func _last_spell() -> void:
	var caster := _actor(25,6,77)
	var foe := _actor(69,38,40)
	var first := Motion.plan([foe,caster],1,2,"A",true)
	var last := Motion.plan([foe,caster],1,2,"AA",true)
	var miss := Motion.plan([foe,caster],1,2,"AM",true)
	check(miss.dodge>=0 and miss.response>0 and miss.release==50 and miss.contact==415,
		"a missed follow-up still uses the second M13 request")
	check(first.release==71 and first.contact==436 and last.release==50 and last.contact==415,
		"light magic uses different first and follow-up requests")
	check(Motion.pose(first,1,first.ticks-1).y==192,"return to the next spell")
	last.final = true
	check(Motion.pose(last,1,last.ticks-1).y==320 and Motion.pose(last,0,last.ticks-1).y==69,
		"no preparation pan after the last flash")


func _spell_landing() -> void:
	var mage := _actor(10,52,76)
	var lord := _actor(1,6,18)
	for first in 2:
		var sides := [lord,mage] if first else [mage,lord]
		for word: String in ["M","MM"]:
			var strike := Motion.plan(sides,first,5,word,true,false,"MM")
			var point := 127 if word=="M" else 108
			var resting := 19 if word=="M" else 16
			check(strike.complete and strike.dodge==299 and strike.contact==317,"snowstorm timing "+word)
			check(Motion.aim_offset(strike,strike.dodge-1)==Vector2.ZERO,"hold until dodge "+word)
			var body := Motion.pose(strike,1-first,strike.contact)
			var offset := Motion.aim_offset(strike,strike.contact)
			check(offset==Vector2(19 if first else -19,0),"horse clears spell "+word)
			var after := Motion.aim_offset(strike,strike.contact+1)
			check(after==Vector2(resting if first else -resting,0),"horse settles "+word)
			# The first siege screen is centered at X=127 on the
			# right attack and X=128 on the left, before the dodge.
			check(body.y+offset.x==(point if first else 255-point),"fixed snowstorm landing "+word)
		# While the mounted caster stays in place the camera moves 120
		# pixels. The miss must account for scroll in both orientations.
		var rider := _actor(25,6,74)
		var sword := _actor(1,6,17)
		var cast := Motion.plan([sword,rider] if first else [rider,sword],first,2,"M",false,false,"Mb")
		check(cast.complete and cast.dodge==162,"spell with a moving camera")
		for sample: Array in [[161,-42],[171,-2],[181,38],[191,78],[201,86]]:
			var pose := Motion.pose(cast,1-first,sample[0])
			var aim := pose.y+Motion.aim_offset(cast,sample[0]).x
			check(aim==(sample[1] if first else 256-sample[1]),"world target through pan "+str(sample))


static func staff_samples() -> Array:
	var path := "res://validation/battle/staves.json"
	return Numbers.normalize_ints(JSON.parse_string(FileAccess.get_file_as_string(path)))


static func staff_clip(row: Dictionary) -> Dictionary:
	var sides := []
	for role: Array in [row.target,row.caster]:
		sides.append({"actor":role[0],"job":"job_%02x" % role[1],"sex":"F" if role[2] else "M",
			"item":role[3],"team":1-sides.size()})
	var clip := Motion.plan(sides,1,1,"S",true)
	if not clip.is_empty():
		clip.begin = 0
		clip.damage = 0 if row.heal==null else (-1 if row.caster[3]==98 else -3)
		clip.final = true
	return clip


func _staff_patients() -> void:
	var entries := 0
	for key: String in Motion._directory.cases:
		if Motion._get_clip(key,"S"):
			entries += 1
	check(entries==2326,"five staff motions, 31 recipient motions, 15 rods and a solo dance")
	var samples := staff_samples()
	var frames := 0
	for row: Dictionary in samples:
		var clip := staff_clip(row)
		var label := "%02X/%d/%d" % [row.pack,row.caster[3],row.target[3]]
		if not check(not clip.is_empty(),"staff recipient "+label):
			continue
		check(clip.ticks==row.ticks and clip.models[1].pack==row.pack,"cast and return "+label)
		check(row.heal==null or clip.contact==row.heal,"recover HP "+label)
		var colors := HashingContext.new()
		colors.start(HashingContext.HASH_SHA256)
		for tick in clip.ticks:
			var tone := Motion.tone(clip,tick,clip.damage)
			colors.update(_hardware_colors(clip.models[0].palette,tone))
			frames += 1
		check(colors.finish().hex_encode()==row.colors,"staff target colors "+label)
		if row.caster[3]==98:
			check(Motion.pose(clip,0,clip.contact-398)==Motion.HIDDEN and
				Motion.pose(clip,0,clip.contact-397).x==clip.models[0].idle,"resurrection entry "+label)
			check(Motion.tone(clip,clip.contact-397,0)==40 and Motion.tone(clip,clip.contact-104,0)==0,
				"resurrection silhouette and restored palette "+label)
	check(samples.size()==79 and frames==29781,"staff palette frames")


func _staff_clock() -> void:
	for row: Array in [[43,60,88,266,384],[43,60,89,275,393],[43,60,90,233,348],
			[43,60,91,260,378],[17,5,88,320,474],[17,10,88,320,471],[20,17,88,261,373]]:
		var caster := _actor(row[0],row[1],row[2],"F")
		var cut := {"sides":[_actor(1,6,1),caster],"opening":1,"path":"S","distance":1,
			"single":false,"damage":-10,"solo":true,"final":true}
		var clip := BattleScene.track(cut)
		check(clip.contact==row[3] and clip.ticks==row[4],"healing marker and effect end "+str(row))
		cut.erase("clip")
		cut.damage = -60
		clip = BattleScene.track(cut)
		check(clip.ticks==clip.contact+247,"hold pose for a long heal")
		check(Motion.pose(clip,1,clip.ticks-1).x==clip.models[1].idle,"staff returns to idle")
	for row: Array in [[-1,0],[2,0],[3,1],[6,1],[7,2],[38,9],[39,10],[50,10]]:
		check(is_equal_approx(Motion.healing_progress(10,row[0]),float(row[1])/10),"heal by unit "+str(row))
	var dancer := Motion.plan([_actor(1,6,1),_actor(22,50,13,"F")],1,1,"S",true,true)
	check(dancer.ticks==205 and Motion.pose(dancer,0,90)==Motion.HIDDEN,"full dancer solo")


func _additional_attacks() -> void:
	# Exercise paths outside the campaign registry, including a miss after
	# a critical, an evaded counter, and chains longer than the sampled ones.
	for entry: Array in [[77,40,2],[77,45,2],[77,40,1],[77,62,1],[77,62,2],[15,45,2],
			[18,45,2],[66,40,5],[75,40,1],[75,45,2],[1,40,1],[58,40,5],[61,40,5],[67,75,2]]:
		var who := _actor(25,67 if entry[0] in [58,61] else 6,entry[0])
		var foe := _actor(10,52,entry[1]) if entry[1]>=62 else _actor(69,38,entry[1])
		var paths := ["A","M","AM","AAAM","MM","AMM","MAM","AAMAAM","ABM","D","B"]
		var reply: bool = entry[2]<3 and (entry[1]!=40 or entry[2]==1)
		if reply:
			paths.append_array(["AaM","AmM","MmM","MaM","Aam","Amm","Aamam","AaAaM","AmmM","AAaM","AaAmM"])
		for word: String in paths:
			var clip := Motion.plan([foe,who],1,entry[2],word,not reply)
			var label := str(entry)+" "+word
			if not check(not clip.is_empty(),"extra dispatch "+label):
				continue
			var miss := word.right(1).to_upper()=="M"
			check((clip.dodge>=0)==miss and (not miss or clip.response>0),"extra dodge "+label)
			check(clip.release<=clip.contact and clip.contact<clip.ticks,"extra timing "+label)
			check(Motion.pose(clip,1-clip.active,clip.contact).x>=0,"extra target "+label)
			if miss:
				check(Motion.pose(clip,1-clip.active,clip.dodge).x>=0,"extra evade "+label)


func _returning_weapon() -> void:
	var thrower := _actor(69,38,45)
	var lord := _actor(1,6,31)
	for word: String in ["Aa","Am"]:
		var clip := Motion.plan([thrower,lord],1,2,word)
		clip.final = true
		var travel := Motion.pose(clip,2,85)
		var end := Motion.pose(clip,0,clip.ticks-1)
		check(clip.pair=="10372" and clip.stop==118 and travel.x>=0,"preserve axe return "+word)
		check(end.x==1 and Motion.pose(clip,2,clip.ticks-1)==Motion.HIDDEN,"catch and recover "+word)
		check(Motion.pose(clip,0,84).y!=end.y,"camera follows axe "+word)


func _title() -> void:
	var swords := Duels.film("swords")
	var magic := Duels.film("magic")
	if not check(not swords.is_empty() and not magic.is_empty(),"title duels"):
		return
	check(swords.ticks==672 and magic.ticks==910,"title cut lengths")
	check(swords.models[0].pack==0x25 and swords.models[1].pack==0x21,"spear and sword master")
	check(magic.models[0].pack==0x3c and magic.models[1].pack==0x1c,"mage and flying rider")
	for entry: Array in [[323,30],[324,18],[417,12],[463,0]]:
		check(Duels.sample(swords,entry[0]).hp==Vector2i(entry[1],35),"three recorded contacts")
	check(Duels.sample(magic,848).hp==Vector2i(32,48) and Duels.sample(magic,849).hp==Vector2i(16,48),
		"two evaded casts before the dive")
	for clip: Dictionary in [swords,magic]:
		for i in 2:
			for tick in clip.ticks:
				check(Motion.pose(clip,i,tick).x>=0,"title pose "+str(tick))


func _bank_checks() -> void:
	for bank: Array in [[Figures.INDEX,Figures.TILES],[Motion.INDEX,Motion.DATA]]:
		var meta: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(bank[0]))
		check(FileAccess.get_sha256(bank[1])==meta.sha256,"packaged bank checksum")
	var examples := _actors()
	for first in 2:
		_pairs(examples,first)
		_camera(examples,first)
		_siege(examples,first)
		_spell_tracks(examples,first)
		_triples(first)
		_exchanges(examples,first)
		_single_attacks(examples,first)
	_single_variations(examples)
	_joins(examples)
	_routes()
	_defeat(examples)
	_retained_layouts()
	_last_spell()
	_spell_landing()
	_staff_clock()
	_staff_patients()
	_additional_attacks()
	_returning_weapon()
	_title()


func _initialize() -> void:
	var data: Dictionary = Numbers.normalize_ints(JSON.parse_string(FileAccess.get_file_as_string(FIXTURE)))
	if check(Figures.load_bank() and Motion.load_bank(),"load independent battle data"):
		_loadouts(data.loadouts)
		check(data.scenarios.size()==44,"all reference scenes")
		var stream := HashingContext.new()
		stream.start(HashingContext.HASH_SHA256)
		var poses: Array = JSON.parse_string(FileAccess.get_file_as_string("res://validation/battle/poses.json"))
		check(poses.size()==data.scenarios.size(),"independent pose samples")
		for row: Dictionary in data.scenarios:
			_case(row,data.pieces.rows,stream,poses[row.case-1])
		check(data.pieces.rows.size()==305 and stream.finish().hex_encode()==data.pieces.sha256,
			"weapon drawing order, positions, flips and tiles in the observed object slots")
		_equipment()
		_extensions(data.mounted)
		_pixels(data.pixels)
		_team_colors()
		_viewer(data,poses)
		_bank_checks()
	print("ROM_BATTLE checks=",checks," failures=",failures)
	quit(int(failures>0))
