extends SceneTree
## Cross-class tome use is a presentation rule. A sword supplies the body
## sequence but must never replace the real item on either combatant.

const Motion = preload("res://src/campaign/battle_motion.gd")
const Figures = Motion.Figures
const Viewer = preload("res://tools/battle/viewer.tscn")
const FOE := {"actor":69,"job":"job_26","item":45,"team":1}
const SPELLS := {62:15,67:17,72:18,77:19,78:16}
const THIEVES := [0x0f,0x28,0x39]
var checks := 0
var failures := 0


func check(ok: bool, label: String) -> bool:
	checks += 1
	if not ok:
		failures += 1
		if failures<=12:
			push_error(label)
	return ok


func _actor(id: int, job: int, item: int) -> Dictionary:
	return {"actor":id,"job":"job_%02x" % job,"item":item,"team":0}


func _strike(caster: Dictionary, first: int, distance: int, mark: String) -> Dictionary:
	var sides := [FOE,caster] if first else [caster,FOE]
	var clip := Motion.plan(sides,first,distance,mark,true)
	if not clip.is_empty():
		Motion.finish(clip,mark=="D")
		Motion.react(clip,3 if mark!="M" else 0,false)
	return clip


func _native_swords() -> void:
	# Compare the full two-space motion, not just the initial pose or
	# the timing markers. All five swords must still swing at melee range.
	for unit: Array in [[0x32,0x16],[0x3a,0x17],[0x32,0x19],[0x19,0x2c],[0x3e,0x32],
			[0x0f,0x3f],[0x0f,0x40],[0x28,0x3f],[0x28,0x40],[0x39,0x3f],[0x39,0x40]]:
		for spell: int in SPELLS:
			var owner := _actor(unit[0],unit[1],spell)
			var blade := _actor(unit[0],unit[1],SPELLS[spell])
			var label := "sword motion "+str([unit,spell])
			var melee := Figures.select(blade,1,1,blade.item)
			check(melee.style==melee.pack and melee.group==0 and melee.blade<0,"real sword close "+label)
			for first in 2:
				for mark: String in ["A","M","B","D"]:
					var actual := _strike(owner,first,2,mark)
					var expected := _strike(blade,first,2,mark)
					if not check(not actual.is_empty() and not expected.is_empty(),label):
						continue
					var model: Dictionary = actual.models[first]
					var sword: Dictionary = expected.models[first]
					check(model.item==spell and model.group==7 and model.motion_item==blade.item
						and sword.item==blade.item and sword.group==0 and model.origin=="sword_cast",label)
					for key in ["key","pack","style","motion","sheet","palette","shield","gear"]:
						check(model[key]==sword[key],label+" "+key)
					check(actual.offset==expected.offset and actual.ticks==expected.ticks
						and actual.release==expected.release and actual.contact==expected.contact,label)
					for tick in expected.ticks:
						if not check(Motion.pose(actual,first,tick)==Motion.pose(expected,first,tick),label):
							break


func _tome_clock() -> void:
	# The thief's M59 holds F19, swings to F1A, then returns to idle.
	# A critical has a second F06 before release. It must not lower the
	# blade there. Siege attacks hide the caster after the initial shot.
	for first in 2:
		for row: Array in [[72,1],[73,2],[75,1],[75,2],[76,4],[78,1],[81,2]]:
			var caster := _actor(57,0x3f,row[0])
			for mark: String in ["A","M","B","D"]:
				var label := "tome clock "+str([row,first,mark])
				var actual := _strike(caster,first,row[1],mark)
				var reference := _strike(_actor(56,0x34,row[0]),first,row[1],mark)
				if not check(not actual.is_empty() and not reference.is_empty(),label):
					continue
				check(actual.offset==reference.offset and actual.ticks==reference.ticks
					and actual.release==reference.release and actual.contact==reference.contact
					and actual.dodge==reference.dodge,label)
				check(actual.request==0x1b and actual.secondary==0x21 and actual.swing_at>actual.release
					and actual.models[first].pack==0x59 and actual.models[first].item==row[0],label)
				var layouts := []
				for t in actual.ticks:
					var frame := Motion.pose(actual,first,t)
					if layouts.is_empty() or layouts.back()!=frame.x:
						layouts.append(frame.x)
					if not check(Motion.pose(actual,1-first,t)==Motion.pose(reference,1-first,t),label+" target"):
						break
				check(layouts==[1,24,25,26,-1 if row[1]>2 else 1],label+" "+str(layouts))


func _exchange() -> void:
	for first in 2:
		for distance in [1,2]:
			var caster := _actor(57,0x40,75)
			var sides := [FOE,caster] if first else [caster,FOE]
			for path: String in ["AmA","AaA","AmB","AmD"]:
				var dodge := Motion.plan(sides,first,distance,path.left(2),false,false,path)
				var reply := Motion.plan(sides,first,distance,path,false,false,path)
				if not check(not dodge.is_empty() and not reply.is_empty(),"exchange "+path):
					continue
				var missed := path[1]=="m"
				var end := Motion.pose(dodge,first,dodge.ticks-1)
				var start := Motion.pose(reply,first,0)
				check(reply.request==(0x1c if missed else 0x1d) and end.x==start.x
					and start.x==(27 if missed else 1),"thief follows hit or evade "+path)
				check(Motion.pose(reply,first,reply.release).x==25,"raised sword on follow-up "+path)
			var counter := Motion.plan(sides,1-first,distance,"Aa",false,false,"Aa")
			check(not counter.is_empty() and counter.active==first and counter.models[first].item==75
				and Motion.pose(counter,first,counter.release).x==25,"thief counter")
	var patient := _actor(57,0x3f,72)
	var staff := Motion.plan([patient,_actor(59,0x33,88)],1,1,"S")
	check(not staff.is_empty() and staff.support and Motion.pose(staff,0,0).x==staff.models[0].idle,
		"healed infantry keeps its idle body")
	for unit: Array in [[25,6],[56,0x34],[60,0x10],[59,0x38],[69,0x1b],[69,0x47]]:
		var model := Figures.select(_actor(unit[0],unit[1],72),1,2,72)
		check(model.blade<0,"unchanged native, mounted or flying cast "+str(unit))


func _gallery() -> void:
	var stage := Viewer.instantiate()
	root.add_child(stage)
	stage.set_process(false)
	var totals := {"sword_cast":0,"sword_shared":0}
	var thieves := {}
	var plays := 0
	for index in stage.gallery.units.size():
		var unit: Dictionary = stage.gallery.units[index]
		var n: int = unit.modes.size()
		if not check(stage.select_figure(index,n-1),"native preview "+str(index)) or stage.choices==n:
			continue
		stage._command(KEY_W)
		var base: Dictionary = stage.clips[0]
		var model: Dictionary = base.models[base.first]
		if not check(totals.has(model.origin) and stage.weapon==n and model.item==72,"gallery wind "+str(index)):
			continue
		totals[model.origin] += 1
		if unit.job in ["盗贼","盗贼战士"]:
			check(model.pack==0x59 and model.key==unit.modes[0][0],"native thief "+model.key)
			thieves[model.key] = true
		for left in [false,true]:
			stage.left_opening = left
			for gear in range(n,n+3):
				for outcome in 4:
					var label := "cast "+str([index,gear,outcome,left])
					if not check(stage.select_figure(index,gear,outcome),label):
						continue
					var clip: Dictionary = stage.clips[0]
					var caster: Dictionary = clip.models[clip.first]
					check(caster.item==(76 if gear==n+2 else 72) and caster.blade==18 and caster.group==7
						and clip.request==0x1b and not clip.support and clip.closed and clip.left_opening==left
						and (clip.dodge>=0)==(outcome==1) and clip.has("collapse")==(outcome==3),label)
					var raised := Motion.pose(clip,clip.first,clip.release)
					check(raised.x>0 and raised.x!=caster.idle and Figures.has_frame(caster,raised.x),label+" release")
					plays += 1
		stage._command(KEY_W)
		check(stage.weapon==0 and not stage._entry().is_empty(),"restore original gear")
	for actor in THIEVES:
		for job in [0x3f,0x40]:
			check(thieves.has("person_%02x_job_%02x" % [actor,job]),"both thief classes "+str(actor))
	check(totals=={"sword_cast":72,"sword_shared":46} and plays==2832,"foot gallery coverage "+str(totals))
	stage.free()


func _initialize() -> void:
	_run.call_deferred()


func _run() -> void:
	if check(Figures.load_bank() and Motion.load_bank(),"battle data"):
		_native_swords()
		_tome_clock()
		_exchange()
		_gallery()
	print("INFANTRY_MAGIC checks=",checks," failures=",failures)
	quit(int(failures>0))
