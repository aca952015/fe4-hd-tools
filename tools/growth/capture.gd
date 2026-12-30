extends SceneTree
## Observe the game directly, including the chapter handoff and the inspector preview.

const Game = preload("res://src/campaign/campaign.gd")
const Rules = Game.Progression
const FATHERS := [2,3,4,5,7,8,9,10,11,12,13,14,15]

var parents := Game.new()
var heirs := Game.new()
var failures := 0
var checks := 0
var rolls := {}
var observed := {}
var audit := {}


func check(ok: bool,label: String) -> void:
	checks += 1
	if not ok:
		failures += 1
		if failures<=12:
			push_error(label)


func numbers(v: Dictionary) -> Array:
	var out := []
	for k: String in Rules.STATS:
		out.append(int(v[k]))
	return out


func lineage(links: Array) -> int:
	var value := 0
	for x: Dictionary in links:
		value |= int(x.grade) << (2*x.blood.trim_prefix("blood_").hex_to_int())
	return value


func record(mode: String,key: String,u: Dictionary,sub := false) -> void:
	var x: Dictionary = u.profile
	var kind: String = parents.progression.characters[key].kind
	var row := {"profile":x.id,"name":x.name,"source":key,"kind":"substitute" if sub else kind,
		"actor":x.id.trim_prefix("person_").hex_to_int(),"mother":x.mother.trim_prefix("person_").hex_to_int(),
		"father":x.father.trim_prefix("person_").hex_to_int(),"personal":numbers(x.growth.personal),
		"bonus":numbers(x.growth.bonus),"total":numbers(x.growth.total),"blood":lineage(x.lineage)}
	if x.preGrowth!=null:
		row.combined = lineage(x.combinedGrades)
		row.preTotal = numbers(x.preGrowth.total)
		row.preBlood = lineage(x.inheritedBlood)
	var id := "%s/%d"%[key,row.father]
	check(not audit[mode].has(id),"duplicate "+id)
	audit[mode][id] = row
	# Keep the original rates but isolate this check from level and stat caps.
	var test_case := x.duplicate(true)
	test_case.level = 1
	for stat: String in Rules.STATS:
		test_case.base[stat] = 1
	for roll in 100:
		var result := Rules.level_up(parents.progression,test_case,[roll,roll,roll,roll,roll,roll,roll,roll])
		if not result.ok:
			check(false,result.error)
			return
		for stat: String in Rules.STATS:
			var rate: String = str(x.growth.total[stat])
			var gain: int = result.value.base[stat]-test_case.base[stat]
			var list: Array = observed.get_or_add(rate,[])
			if roll==list.size():
				list.append(gain)
			check(list[roll]==gain and rolls[rate][roll]==gain,"Level %s %s %s %d"%[mode,id,stat,roll])


func setup(mode: String,offset: int) -> Dictionary:
	parents.reset_state({},mode)
	parents.s.merge({"pairs":{},"bonds":{},"away":{},"ending":{"villages":0}},true)
	for actor in range(1,25):
		var unit := parents._make_unit("D%03d"%actor,actor,0,0,false)
		unit.active = true
		parents.enter_home(unit)
	for m in Game.FORCED_COUPLES:
		parents._couple(m,Game.FORCED_COUPLES[m])
	if offset>=0:
		for mother in range(18,25):
			parents.deepen(mother,FATHERS[(offset+mother-18)%FATHERS.size()],500)
	return parents._transfer()


func _initialize():
	var args := OS.get_cmdline_user_args()
	rolls = Game.Numbers.normalize_ints(JSON.parse_string(FileAccess.get_file_as_string(args[0]))).rolls
	parents.record_cues = false
	heirs.record_cues = false
	check(parents.configure(parents.library.board(5)) and heirs.configure(heirs.library.board(6)),"load chapters")
	for mode: String in [Game.STANDARD,Game.EASY,Game.EXTENDED]:
		audit[mode] = {}
		for offset in range(-1,FATHERS.size()):
			check(heirs._open_chapter(setup(mode,offset)),"handoff "+mode)
			if offset==-1:
				for key: String in parents.progression.characters:
					var p: Dictionary = parents.progression.characters[key]
					if p.kind!="fixed":
						continue
					var actor := key.trim_prefix("person_").hex_to_int()
					var u := parents.find_actor(actor,true) if actor<=24 else heirs._make_unit("D%03d"%actor,actor,0,0,false)
					if not u.has("profile") or u.profile.is_empty():
						check(false,"absent "+key)
						continue
					record(mode,key,u)
			for key: String in heirs.successor_ids():
				var p: Dictionary = heirs.progression.characters[key]
				var repeatable: bool = p.kind=="child" and p.fathers.size()>1
				if offset!=-1 and not repeatable:
					continue
				var actor := key.trim_prefix("person_").hex_to_int()
				var sub := offset==-1 and repeatable
				var who: int = p.substitute.trim_prefix("person_").hex_to_int() if sub else actor
				var u: Dictionary = heirs.s.successors.get(key,heirs.find_actor(who,true))
				if u.is_empty() or u.profile.is_empty():
					check(false,"missing transfer "+key+" "+str(who))
					continue
				var prev := parents.preview_successor(key,u.profile.father)
				check(prev.ok and prev.value.unit.profile.growth==u.profile.growth and u.actor==who,"preview and arrival "+key)
				record(mode,key,u,sub)
		check(audit[mode].size()==298,"coverage "+mode+" = "+str(audit[mode].size()))
		print(mode," cases ",audit[mode].size()," checks ",checks," failures ",failures)
	var out := FileAccess.open(args[1],FileAccess.WRITE)
	out.store_string(JSON.stringify({"modes":audit,"observed":observed,"checks":checks,"failures":failures}))
	out.close()
	print("HD checks=",checks," failures=",failures)
	quit(int(failures!=0))
