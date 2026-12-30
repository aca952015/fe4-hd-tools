extends SceneTree
## Validate the actor and effect clocks without an emulator or a cartridge.

const Sounds = preload("res://src/campaign/battle_sounds.gd")
const ActionAudio = preload("res://src/campaign/action_audio.gd")
const Armory = preload("res://tools/battle/armory.gd")
const Prologue = preload("res://tools/battle/prologue.gd")
const Scene = preload("res://src/campaign/battle_scene.gd")
const Windup = Scene.Windup
const Actors = Scene.Actors
const Figures = Actors.Figures
const Motion = Actors.Motion
const Signals = Actors.Signals
const Magic = Actors.Magic
const Weapons = Figures.Weapons
const Numbers = preload("res://src/core/json_util.gd")
class PreviewChannel extends "res://tools/battle/preview_sound.gd":
	var commands := []
	func effect(id: int, _volume: float) -> void:
		commands.append(id)
	func audition(id: int) -> void:
		super.effect(id,0.6)


class Channel:
	var commands := []
	func effect(id: int, _volume := 0.65) -> void:
		commands.append(id)
	func clip(_id: String, _volume := 0.87) -> void:
		pass


var checks := 0
var failures := 0


func check(ok: bool, message: String) -> bool:
	checks += 1
	if not ok:
		failures += 1
		if failures<=10:
			push_error(message)
	return ok


static func read(path: String) -> Dictionary:
	return Numbers.normalize_ints(JSON.parse_string(FileAccess.get_file_as_string(path)))


static func digest(bytes: PackedByteArray) -> String:
	var stream := HashingContext.new()
	stream.start(HashingContext.HASH_SHA256)
	stream.update(bytes)
	return stream.finish().hex_encode()


func _equipment() -> void:
	var inventory: Dictionary = read("res://content/fe4.prologue.json").items
	var shapes := {}
	for key: String in inventory:
		var item: Dictionary = inventory[key]
		var design := Weapons.pattern(int(key))
		if item.get("weapon_type")==null:
			check(design.is_empty(),"excluded non-weapon "+key)
			continue
		if not check(not design.is_empty(),"missing design "+key):
			continue
		check(design.family==item.weapon_type and design.name==item.name,"identity "+key)
		check(design.palette.size()==16 and design.ink.size()==design.width*design.height,"pixels "+key)
		var shape: PackedByteArray = design.ink.duplicate()
		for i in shape.size():
			shape[i] = int(shape[i]!=0)
		var outline := str(design.width)+"/"+digest(shape)
		check(not shapes.has(outline),"same silhouette at "+key)
		shapes[outline] = true
	check(shapes.size()==121,"entire arsenal")
	var viewer := Armory.new()
	var seen := {}
	for mirror in [false,true]:
		viewer.mirrored = mirror
		if not check(viewer.select(21) and viewer.order.size()==121,"armory selection"):
			return
		for id: int in viewer.order:
			if not check(viewer.select(id),"missing preview %d" % id):
				continue
			var c := viewer.clip
			var m: Dictionary = c.models[c.active]
			var layouts := {}
			var stream := HashingContext.new()
			stream.start(HashingContext.HASH_SHA256)
			var armed := false
			var lights := 0
			for tick in viewer.length:
				if viewer.can_block:
					lights += int(Signals.guard(c,tick).has("pixel"))
				for slot: int in [c.active,c.active+2]:
					var pose := Motion.pose(c,slot,tick,true)
					if pose.x<0 or layouts.has(pose.x):
						continue
					layouts[pose.x] = true
					var raw := Figures.compose(m,pose.x).get_data()
					var changed := Figures.compose(m,pose.x,false,0,true)
					if raw!=changed.get_data():
						armed = true
						stream.update(changed.get_data())
					elif slot>=2:
						check(false,"missing projectile %s %s" % [id,pose.x])
					check(Figures.compose(m,pose.x).get_data()==raw,"untouched reference pose")
			var sig := stream.finish().hex_encode()
			check(armed,"no visible design %d" % id)
			if not mirror:
				check(not seen.has(sig),"duplicate in-hand pixels %d" % id)
				seen[sig] = id
			else:
				check(seen.get(sig,-1)==id,"mirror changed the weapon %d" % id)
			check(lights==(25 if viewer.can_block else 0),"Pavise timing %d" % id)
	# The original support request suppresses its weapon slot on these
	# bodies. HD uses the sword grip positions, reference mode stays bare.
	for sample in [[17,5,19],[17,10,18],[20,17,24],[0xdb,28,16],[12,56,5]]:
		var unit := {"actor":sample[0],"job":"job_%02x" % sample[1],"sex":"F","team":0}
		var rod := Figures.select(unit,1,1,98)
		var frame: int = sample[2]
		check(Figures.compose(rod,frame).get_data()!=Figures.compose(rod,frame,false,0,true).get_data(),
			"staff grip "+rod.key)
	check(Weapons._sheets.size()<=101,"one sheet per equipped weapon and grip family")


func _signals() -> void:
	var ref := read("res://validation/battle/signals.json")
	var bank := Signals._profiles
	check(digest(bank.white)==ref.whiteout,"white pulse, all 41 vertical profiles")
	check(ref.introductions.size()==47,"paired sacred, ordinary, and broken controls")
	for row: Array in ref.introductions:
		var item: int = row[0]
		var sacred := Windup.RELICS.has(item) or item==98
		check(row[3].size()==int(sacred),"intro eligibility %d" % item)
		if sacred:
			check(row[3][0]+Signals.INTRO==row[2][0],"first strike only %d" % item)
	var combined: Dictionary = ref.combined
	var start: int = combined.dispatch[0]
	var cue := {"item":21,"weapon":"提尔锋","reaction":"pavise","art":"astra"}
	var beats := Windup.battle_stages(cue,true)
	check(start-combined.skills[0][0]==roundi(Windup.duration(beats)*Motion.RATE),"joint prelude")
	check(start-combined.skills[1][0]==46 and start-combined.seals[0]==41,"guard before light")
	check(combined.dispatch[1]-combined.seals[1]==41 and combined.seals.size()==2,"counter debut")
	cue.erase("art")
	check(roundi(Windup.duration(Windup.battle_stages(cue,false))*Motion.RATE)==5,"no second intro")
	var staff := {"actor":17,"job":"job_05","sex":"F","item":98,"team":0}
	var cut := {"sides":[Armory.INFANTRY,staff],"first":true,"final":true,"solo":true,
		"opening":1,"distance":1,"path":"S","single":false,"damage":-1}
	var clock := Scene.timing({"performance":cut})
	check(cut.has("seal_start") and roundi((cut.lead-cut.seal_start)*clock.x*Motion.RATE)==41,
		"resurrection has its own seal")
	check(roundi(clock.x*clock.y*Motion.RATE)==Motion.ENTRY_TICKS+41+cut.clip.contact,"staff contact")
	check(ref.guards.size()==352 and ref.near.size()==152,"all attacker profiles")
	check(Numbers.normalize_ints(bank.anchors)==ref.anchors and ref.anchorChecks==164,"paired defender anchors")
	for close in [false,true]:
		var data: Dictionary = ref.near if close else ref.guards
		for key: String in data:
			var row: Array = data[key]
			var split := key.split(".")
			var style := split[0].hex_to_int()
			var item := int(split[1])
			var model := {"style":style,"group":7 if item>=62 else 0,"motion_item":item}
			var c := {"active":1,"first":1,"models":[{"pack":54},model],"left_opening":split[2]=="1",
				"distance":1 if close else mini(3,row[1]),"contact":row[0] if close else row[2]}
			var off = row[1] if close else row[3]
			if off==null:
				check(item in [58,59,60,61] and Signals._track(c).is_empty(),"hidden siege panel "+key)
				continue
			var age: int = c.contact+off
			check(Signals.guard(c,age-1).is_empty() and Signals.guard(c,age+40).is_empty(),"shield span "+key)
			var points: Array = bank.panels[row[2] if close else row[4]]
			var index := 0
			for t in 40:
				var status := Windup.battle_reaction(cue,c,age+t)
				if not status.has("pixel"):
					continue
				if not check(index<points.size(),"unexpected extra shield segment"):
					break
				check(points[index][0]==t and points[index][2]==status.pixel.y,"shield phase "+key)
				index += 1
			check(index==25,"shield flashes "+key)
	for pack: String in bank.anchors:
		var c := {"active":1,"first":1,"models":[{"pack":int(pack)},{"style":4,"group":3}],
			"fixed_camera":true,"left_opening":false,"distance":2,"contact":55}
		var shift: Array = bank.anchors[pack]
		check(Signals.guard(c,52).pixel==Vector2(-6+shift[0],-80+shift[1]),"shield anchor "+pack)
		check(Signals.guard(c,64).pixel==Vector2(9+shift[0],-47+shift[1]),"second rising edge "+pack)
		check(Signals.guard(c,91).pixel==Vector2(10+shift[0],-48+shift[1]),"end of shield "+pack)


func _magic() -> void:
	var index := read(Magic.INDEX)
	var ref := read("res://validation/battle/magic.json")
	check(index.source==ref.source and FileAccess.get_sha256(Magic.DATA)==index.sha256,"packed spell bank")
	check(ref.trials.size()==2038 and Magic._tracks.size()==28,"23 tomes and 5 ranged swords")
	var seen := {}
	var frames := {}
	for key: String in Magic._tracks:
		var item := int(key)
		for entry: Dictionary in Magic._tracks[key]:
			var proof: Dictionary = ref.trials[entry.key]
			var missed := bool(entry.miss)
			var actor := {"motion_item":item,"style":entry.pack}
			var c := {"models":[{"pack":entry.target_pack},actor],"first":1,"active":1,"support":false,
				"single_plane":entry.get("single_plane",false),
				"solo":not entry.get("counter",0),"left_opening":bool(entry.left),"path":"AA" if entry.follow else "A","distance":entry.reach,
				"release":proof.release,"ticks":proof.ticks,"contact":proof.marker,
				"dodge":proof.marker if missed else -1}
			var plane := Magic.select(c)
			if not check(not plane.is_empty() and plane.track.key==entry.key,"select "+entry.key):
				continue
			var first := -1
			var last := -1
			var count := 0
			for t in range(c.release,c.ticks):
				var picture := Magic.sample(c,t)
				if picture.x<0:
					continue
				if first<0:
					first = t
				last = t
				count += 1
				frames[Vector2i(picture.x,picture.y)] = true
			check([first,last,count]==proof.visible,"visible frame window "+entry.key)
			check(first>c.release and Magic.sample(c,c.release).x<0,"no premature flash "+entry.key)
			if item in Magic.PROJECTILES and c.distance==2:
				check(is_equal_approx(Magic.offset(plane,plane.first,1440,480,7)+7*entry.source,1440.0),
					"anchored at release "+entry.key)
				check(is_equal_approx(Magic.offset(plane,plane.impact,1440,480,7)+7*entry.target,480.0),
					"anchor at impact "+entry.key)
			if item in [16,78] and c.distance==2:
				var field := Rect2(0,0,1920,914)
				var target := Magic.drain_box(plane,first,Vector2(480,1440),field)
				var source := Magic.drain_box(plane,last,Vector2(480,1440),field)
				check(is_equal_approx(target.position.x+target.size.x*entry.target/256,480.0)
					and is_equal_approx(source.position.x+source.size.x*entry.source/256,1440.0),
					"life drain follows the cast "+entry.key)
			seen[entry.key] = true
	check(seen.size()==ref.trials.size(),"all spell trials selected")
	# Walk each page once. All referenced offsets must be starts of
	# complete images, including held frames shared by unrelated casts.
	for page in index.pages.size():
		var data := Magic._page(page)
		var cursor := 0
		while cursor+1<data.size():
			check(frames.erase(Vector2i(page,cursor)),"indexed spell picture")
			var size := data.decode_u16(cursor)
			if not check(size>=1 and size<=256,"indexed colors"):
				return
			cursor += 2+4*size+Magic.FIELD.x*Magic.FIELD.y
		check(cursor==index.pages[page][2],"whole spell page")
		check(Magic._picture(page,0)!=null,"decode spell texture")
	check(frames.is_empty() and Magic._bytes<=Magic.MAX_BYTES and Magic._textures.size()<=Magic.MAX_TEXTURES,"bounded caches")
	var records := Prologue.new()
	for row in [[12,70,117,48],[14,65,112,48],[16,204,378,175],[19,101,157,57],[20,213,601,389],
			[21,171,232,59],[23,179,410,232],[25,73,121,49],[26,175,236,59]]:
		var c: Dictionary = Prologue.sequence(records.select(row[0]-1))[0]
		var visible := []
		for tick in c.ticks:
			if Magic.sample(c,tick).x>=0:
				visible.append(tick)
		check(not visible.is_empty() and [visible[0],visible[-1],visible.size()]==row.slice(1),
			"campaign spell "+str(row[0]))


static func _role(role: Array, team: int) -> Dictionary:
	return {"actor":role[0],"job":"job_%02x" % role[1],"sex":"F" if role[2] else "M","item":role[3],"team":team}


func _spell_fields() -> void:
	# Isolated foreground on the actual two terrains. Include the tick
	# number in each hash to catch early frames, skips and stalled holds.
	var rows = Numbers.normalize_ints(JSON.parse_string(FileAccess.get_file_as_string(
		"res://validation/battle/spell_fields.json")))
	check(rows.size()==184,"field spell inventory")
	for row: Array in rows:
		var sides := [_role(row[0][0],0),_role(row[0][1],1)]
		sides[0].merge({"terrain":row[2],"uid":"caster"})
		sides[1].merge({"terrain":row[3],"uid":"recipient"})
		if not row[1]:
			sides.reverse()
		var clip := Scene.track({"sides":sides,"distance":row[9],"opening":1-row[1],"path":row[4],
			"sequence":row[4],"solo":true,"final":true,"initiator":"caster","damage":3 if row[4]=="A" else 0})
		var label := str([row[0][0],row[1],row[4]])
		if not check(not clip.is_empty(),"field spell "+label):
			continue
		check((clip.contact if row[4]=="A" else clip.dodge)==row[5],"field marker "+label)
		var stream := HashingContext.new()
		stream.start(HashingContext.HASH_SHA256)
		var visible := []
		for tick in clip.ticks:
			var frame := Magic.sample(clip,tick)
			if not row[8].is_empty() and tick>=row[8][0] and tick<=row[8][1]:
				check(frame.z==-255,"terrain concealed "+label+" "+str(tick))
			if frame.x<0:
				continue
			visible.append(tick)
			var page := Magic._page(frame.x)
			var end := frame.y+2+4*page.decode_u16(frame.y)+Magic.FIELD.x*Magic.FIELD.y
			stream.update(PackedInt32Array([tick]).to_byte_array())
			stream.update(page.slice(frame.y,end))
		var span := [visible.front(),visible.back(),visible.size()] if not visible.is_empty() else []
		check(span==row[6],"field spell duration "+str([label,row[6],span]))
		check(stream.finish().hex_encode()==row[7],"field spell frames "+label)


static func _objects(clip: Dictionary, until: int) -> String:
	# Compare the pose, position and facing of both actors and both
	# projectiles, normalized to dispatch order just like LeftOpening.
	var bytes := PackedByteArray()
	bytes.resize(until*32)
	var pos := 0
	for tick in until:
		for slot in 4:
			var pose := Motion.pose(clip,slot if clip.first==0 else slot^1,tick)
			if clip.first==0 and pose.x>=0:
				pose.y = 256-pose.y
				pose.w ^= 1
			for i in 4:
				bytes.encode_s16(pos,pose[i])
				pos += 2
	return digest(bytes)


func _contacts() -> void:
	var ref := read("res://validation/battle/hits.json")
	var total := 0
	check(ref.flashes.size()==25,"sacred weapons from both sides plus the resurrection")
	for event: Array in ref.flashes:
		check(event[2]==event[3] and event[4]-event[2]==41,"flash and sound "+str(event))
	for trial: Array in ref.trials:
		var first: int = 1-trial[2]
		var actor := _role(trial[3],0)
		var target := _role(ref.target,1)
		var sides := [target,actor] if first else [actor,target]
		for i in ref.modes.length():
			var mode: String = ref.modes[i]
			var damage := 0 if mode=="Z" else 3
			var hit := {"hit":true,"critical":mode in ["B","D"],"damage":damage}
			var mark := Motion.mark(hit,false,mode=="D")
			var c := Motion.plan(sides,first,trial[1],mark,true,false,mark)
			var name := "%02x/%d/%d/%d/%s" % [trial[0],actor.item,trial[1],first,mode]
			if not check(not c.is_empty() and c.models[first].style==trial[0],"attacker "+name):
				continue
			Motion.finish(c,mode=="D")
			Motion.react(c,damage,false)
			var row: Array = trial[4][i]
			var end: int = c.get("collapse",c.ticks)
			var clock := [c.request,c.release,c.contact,end]
			check(clock==[row[0],row[1],row[2],row[4]],"command "+name+" "+str(clock)+" "+str(row.slice(0,5)))
			var blink := 0
			for age in 25:
				blink += int(Motion.display_tone(c,c.contact+age,damage)!=0)
			check(blink==row[3],"target palette "+name)
			check(_objects(c,end)==row[5],"layout, stance, flight or recovery "+name)
			check(Sounds.critical(hit)==row[6].has(0x50),"special sound "+name)
			if Sounds.critical(hit):
				check(Sounds.critical_tick(c)==c.contact+row[6].find(0x50),"sound offset "+name)
			check(Scene.Impact.no_damage(hit)==row[6].has(0x95),"deflected "+name)
			total += end
	check(total==73072 and ref.trials.size()==106,"paired contact observations")


func _audio() -> void:
	var actions := ActionAudio.new()
	var sink := Channel.new()
	var view := Armory.new()
	check(view.select(21),"intro setup")
	view.command(KEY_K)
	for speed in [1,2,3]:
		for mode in [1,2]:
			view.critical = mode
			check(view.select(21),"critical preview")
			var clip := view.clip
			check(clip.path==("B" if mode==1 else "D") and clip.contact==114,"native critical action")
			var cue := view.cue.duplicate()
			cue.family = 0
			cue.battle = {"native_clock":true,"clip":clip,"lead":0.0,"play_ticks":view.length}
			sink.commands.clear()
			actions.reset()
			var point: float = float(clip.contact)/view.length
			for i in range(-41,view.length,speed):
				var wind := {"key":"relic"} if i<0 else {}
				for repeat in 2:
					actions.strike(sink,cue,maxf(i,0)/view.length,point,wind)
				check(sink.commands.count(Sounds.SEAL)==1,"one opening")
				check(sink.commands.count(Sounds.CRITICAL)==int(i>=117),"one delayed burst")
			check(sink.commands==[0x3e90,0x3e28,0x3e50],"distinct opening, impact and burst")
	view.command(KEY_N)
	check(view.clip.path=="A" and view.cue.damage==0 and not view.block and Scene.Impact.no_damage(view.cue),
		"zero preview suppresses the damage label")
	check(view.length>=view.clip.contact+Scene.Impact.NOTICE and view.clip.contact==76,"readable zero")
	view.command(KEY_D)
	check(view.block and not view.zero and not Scene.Impact.no_damage(view.cue),"shield has its own feedback")
	check(not Scene.Impact.no_damage({"hit":false,"damage":0}),"a miss is not a zero")
	check(not Scene.Impact.no_damage({"hit":true,"damage":-10}),"healing")
	# A short counter must inherit the unfinished label without delaying
	# the next command or letting the label follow the wrong actor.
	for side in 2:
		var carry := {}
		var strike := {"support":false,"dodge":-1,"contact":76,"ticks":83,"active":side,"final":false}
		Scene.Impact.reserve(strike,0,false,{},carry)
		check(strike.ticks==83 and carry=={"slot":1-side,"age":7},"preserve seven-tick counter")
		var reply := {"support":false,"dodge":-1,"contact":42,"ticks":63,"active":1-side,"final":true}
		Scene.Impact.reserve(reply,3,false,carry,{})
		check(reply.ticks==63 and reply.get("previous_notice",{})==carry,"notice follows the countering unit")
		var blocked_notice := {}
		Scene.Impact.reserve(strike,0,true,{},blocked_notice)
		check(blocked_notice.is_empty(),"Pavise never carries a zero notice")
	actions.reset()
	sink.commands.clear()
	var staff := {"seal_start":0.1,"lead":0.3,"native_clock":true,"clip":{"release":21,"ticks":110}}
	var panel := {"impact":{},"scene_fx":{"effect":"staff","item":98,"performance":staff}}
	actions.motion(sink,panel,0.09)
	check(sink.commands.is_empty(),"no flash on arrival")
	for i in range(10,100):
		actions.motion(sink,panel,float(i)/100)
	check(sink.commands==[Sounds.SEAL],"staff plays its seal once")


func _preview_audio() -> void:
	var sound := PreviewChannel.new()
	var panel := Control.new()
	sound.setup(panel)
	root.add_child(panel)
	sound.prepare()
	check(sound._streams.size()==5 and sound._voices.size()==6,"preview samples and polyphony")
	var mixer := sound._mixer
	if check(mixer!=null and sound._player.playing,"mixer ready before first attack"):
		for id: int in sound.CUES:
			sound.audition(id)
			var channel: int = sound._voices[sound._next-1]
			check(channel>=0 and mixer.is_stream_playing(channel),"playing sample "+str(id))
		sound.toggle()
		sound.audition(Sounds.HIT)
		check(sound.muted and sound._voices.count(-1)==6,"mute clears pending samples")
		sound.toggle()
		check(sound._player.get_stream_playback()==mixer,"seeking and muting keep one audio clock")
	var view := Armory.new()
	for rate in [1,2,3]:
		for key in [KEY_D,KEY_K,KEY_N]:
			view.zero = false
			view.critical = 0
			view.block = false
			check(view.select(21),"preview weapon")
			view.command(key)
			var events := [Sounds.SEAL, Sounds.BLOCK]
			if key==KEY_K:
				events = [Sounds.SEAL,Sounds.HEAVY,Sounds.CRITICAL]
			for muted in [false,true]:
				sound.muted = muted
				sound.commands.clear()
				view.cursor = 0.0
				for i in range(0,view.total,rate):
					var at := view.cursor
					view.advance(float(rate)/Motion.RATE,1)
					sound.equipment(view,at)
				check(sound.commands==([] if muted else events),"preview commands "+str([rate,key,muted]))
	sound.toggle()
	var clips := Prologue.sequence(Prologue.new().select(27))
	sound.commands.clear()
	for tick in range(0,785,3):
		sound.battle(clips,tick,tick+3)
	check(sound.commands==[Sounds.HIT,Sounds.HIT],"two hits and four silent evasions at 3x")
	mixer = null
	await sound.shutdown()
	check(not sound._player.playing and sound._mixer==null,"released preview output")
	panel.free()


func _initialize() -> void:
	_run.call_deferred()


func _run() -> void:
	if check(Motion.load_bank() and Weapons.load_bank() and Signals.load_bank() and Magic.load_bank(),"battle data"):
		_equipment()
		_signals()
		_magic()
		_spell_fields()
		_contacts()
		_audio()
		await _preview_audio()
	print("BATTLE_EFFECTS checks=",checks," failures=",failures)
	quit(int(failures>0))
