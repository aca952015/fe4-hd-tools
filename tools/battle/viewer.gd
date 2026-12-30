extends "res://src/campaign/ink_ui.gd"
## Read-only figure viewer. No campaign instance, save, music
## or field renderer. Frame zero is the attack dispatch in the workbook.

const Hud = preload("res://src/campaign/battle_hud.gd")
const Actors = preload("res://src/campaign/battle_actors.gd")
const Motion = preload("res://src/campaign/battle_motion.gd")
const Figures = preload("res://src/campaign/battle_figures.gd")
const Numbers = preload("res://src/core/json_util.gd")
const FIXTURE := "res://validation/battle/rom.json"
const AXEMAN := {"actor":69,"job":"job_26","sex":"M","item":40,"team":1}
const LIGHT := {"actor":25,"job":"job_06","sex":"M","item":77,"team":0}
const ACCENT := Color("8be4df")
const ACTIONS := ["普通命中","闪避","必杀","必杀击败"]
const COLUMNS := 4
# These additional gallery choices exercise the same renderer as an
# inherited tome. They do not grant access to equipment in a campaign.
const FOOT_SPELLS := [[72,2,"风刃"],[72,1,"风刃"],[76,3,"暴风雪"]]
@export var start_in_battle := false
var scene := preload("res://src/campaign/battle_scene.gd").new()
const Prologue = preload("res://tools/battle/prologue.gd")
var presentation := Prologue.new()
var art := scene.terrain.art
const Stage = preload("res://src/campaign/field_stage.gd")
var _field_stage: Stage
var portraits := presentation
# Use the same contour cache as the campaign, without loading any map.
var library := preload("res://src/hd_maps/unit_library.gd").new()
var atlas := {"library":{"art":presentation.room},"formation":{"library":library}}
var cinematic := false
var gallery := preload("res://tools/battle/gallery.gd").new()
var figure := -1
var weapon := 0
var choices := 0
var outcome := 0
var last_figure := 0
var return_to := Vector3i(-1,0,0)
var original := []
var mounted := []
var clips := []
var markers := {}
var page := 0
var total := 0
var cursor := 0.0
var playing := true
var battle_speed := 1
var fixed_camera := false
var mirror := false
var left_opening := false
var dragging := false
var focus_index := -1
var caption := ""
var details := ""
var recorded := false
var duel := {}
var level_preview := false
var audio := preload("res://tools/battle/preview_sound.gd").new()
var _closing := false
var armory := preload("res://tools/battle/armory.gd").new()

# One representative map cell per distinct landscape. Overrides live only
# in this read-only viewer and never alter the recorded sides or statistics.
const LANDSCAPES := [3,4,1,25,7,6,5,15,18,9,8,14,23]
const LANDMARKS := ["山峰","密林","悬崖","平原","森林","海","河流","山地","沙漠","城堡","要塞","城镇","城门",
	"城墙","沙地","桥","沼泽","特殊地形","村庄","村庄废墟","仓库","废墟","教堂","神殿","布拉基塔","道路"]
const ORIGINAL := Vector2i(-1,-1)
var ground := ORIGINAL
var winter := false


func _ready() -> void:
	if get_tree().current_scene==self:
		get_tree().auto_accept_quit = false
	audio.setup(self)
	library.effects = presentation.effects
	setup_skin()
	_field_stage = Stage.new()
	add_child(_field_stage)
	var data: Dictionary = Numbers.normalize_ints(JSON.parse_string(FileAccess.get_file_as_string(FIXTURE)))
	original = data.scenarios
	mounted = data.pixels.archives.back().entries
	gallery.configure(data.pixels)
	var start := 0
	fixed_camera = "--fixed-camera" in OS.get_cmdline_user_args()
	var replay := start_in_battle
	cinematic = replay
	var record := 0
	var actor := -1
	var loadout := 0
	var action := 0
	var weapon_id := -1
	for arg: String in OS.get_cmdline_user_args():
		if arg.begins_with("--case="):
			replay = false
			start = int(arg.get_slice("=",1))-1
		elif arg=="--paused":
			playing = false
		elif arg=="--left":
			left_opening = true
		elif arg in ["--duel","--battle"]:
			replay = true
			cinematic = arg=="--battle"
		elif arg.begins_with("--duel=") or arg.begins_with("--battle=") or arg in ["--mounted","--infantry","--terrain","--swords"]:
			replay = true
			cinematic = not arg.begins_with("--duel=")
			match arg:
				"--mounted": record = Prologue.MOUNTED_INDEX
				"--infantry": record = Prologue.INFANTRY_INDEX
				"--terrain": record = Prologue.TERRAIN_INDEX
				"--swords": record = Prologue.SWORDS_INDEX
				_: record = int(arg.get_slice("=",1))-1
		elif arg.begins_with("--figure="):
			actor = int(arg.get_slice("=",1))-1
		elif arg.begins_with("--weapon="):
			weapon_id = int(arg.get_slice("=",1))
		elif arg.begins_with("--gear="):
			loadout = int(arg.get_slice("=",1))-1
		elif arg.begins_with("--action="):
			action = maxi(0,"AMBD".find(arg.get_slice("=",1).to_upper()))
	var loaded := Figures.load_bank() and Motion.load_bank()
	if loaded:
		loaded = select_figure(actor,loadout,action) if actor>=0 else select_page(start,replay,record)
	if loaded and weapon_id>=0:
		loaded = armory.select(weapon_id)
		armory.playing = playing
	if not loaded:
		push_error("无法载入独立战斗动作")
		get_tree().quit(1)
	elif "--frames" in OS.get_cmdline_user_args():
		_command(KEY_B)


func _reset() -> void:
	audio.stop()
	level_preview = false
	ground = ORIGINAL
	winter = false
	focus_index = -1
	gallery.index = -1
	gallery.frame = -1
	dragging = false
	clips.clear()
	markers.clear()
	cursor = 0.0
	total = 0


func select_figure(index: int, gear := 0, action := 0) -> bool:
	_reset()
	recorded = false
	cinematic = false
	figure = posmod(index,gallery.units.size())
	last_figure = figure
	var unit: Dictionary = gallery.units[figure]
	var modes: Array = unit.modes
	if not unit.has("blade"):
		var sample := Figures.select(gallery.identity(modes[0]),1,2,72)
		unit.blade = sample.get("blade",-1)>=0
	choices = modes.size()+(FOOT_SPELLS.size() if unit.blade else 0)
	weapon = posmod(gear,choices)
	var casting := weapon>=modes.size()
	var entry: Array = modes[0 if casting else weapon]
	var actor := gallery.identity(entry)
	var distance := gallery.distance(entry)
	var nameplate: String = entry[6]
	if casting:
		var spell: Array = FOOT_SPELLS[weapon-modes.size()]
		actor.item = spell[0]
		distance = spell[1]
		nameplate = spell[2]+" · 魔法剑动作"
	var support: bool = not casting and entry[1] in [8,10]
	var dance: bool = not casting and entry[1]==10
	outcome = 0 if support else posmod(action,ACTIONS.size())
	var mark := "S" if support else "AMBD"[outcome]
	var first := 0 if (left_opening and not support)!=mirror else 1
	var sides := [AXEMAN,actor] if first else [actor,AXEMAN]
	# The gallery shows the controlled single-blow tests, independently
	# of which outcomes happened to occur in the three campaigns.
	var clip := Motion.plan(sides,first,distance,mark,true,dance,"",mirror)
	if clip.is_empty():
		return false
	if casting:
		if clip.models[first].blade<0:
			return false
		if clip.models[first].origin=="sword_shared":
			nameplate += " · 共用造型"
	elif clip.models[first].key!=entry[0]:
		return false
	clip.begin = 0
	clip.final = true
	clip.damage = 0 if support or mark=="M" else 3
	if not support:
		Motion.finish(clip,mark=="D")
		Motion.react(clip,clip.damage,false)
	markers[0] = "起手"
	if clip.release>=0:
		markers[clip.release] = "施法" if casting or support or entry[1]==7 else "离手"
	if clip.dodge>=0:
		markers[clip.dodge] = "闪避"
	elif not dance:
		markers[clip.contact] = "回复" if support else "命中"
	if clip.has("collapse"):
		markers[clip.collapse] = "退场"
	clips.append(clip)
	total = clip.ticks
	caption = unit.name+" · "+unit.job
	details = "%s   %d/%d" % [nameplate,weapon+1,choices]
	if not dance:
		details += "      %s      %d 格" % ["回复" if support else ACTIONS[outcome],distance]
	queue_redraw()
	return true


func _entry() -> Array:
	if recorded:
		return []
	if figure>=0:
		var modes: Array = gallery.units[figure].modes
		return modes[weapon] if weapon<modes.size() else []
	return mounted[page-original.size()] if page>=original.size() else []


func select_page(index: int, replay := false, record := 0) -> bool:
	_reset()
	if not recorded:
		return_to = Vector3i(figure,weapon,outcome)
	figure = -1
	page = posmod(index,original.size()+mounted.size())
	recorded = replay
	if recorded:
		return _recording(record)
	cinematic = false
	var ts := page>=original.size()
	var actor := LIGHT
	var target := AXEMAN.duplicate()
	var distance := 2
	var script := "A"
	var dance := false
	var key := ""
	if ts:
		var entry: Array = mounted[page-original.size()]
		key = entry[0]
		caption = entry[3]+" · "+entry[4]
		details = "骑乘施法    闪光    "+key
	else:
		var row: Dictionary = original[page]
		actor = {"actor":row.actor,"job":"job_%02x" % row.job,"item":row.item,
			"sex":row.sex,"team":0}
		target.item = row.against
		distance = row.distance
		script = row.path
		dance = row.case==36
		caption = row.title
		details = "%s    %s    %s    %d 格" % [row.name,row.profession,row.weapon,distance]
	var from_left := left_opening and script!="S"
	if from_left and not ts:
		# The controlled recording moves the fighters to the opposite
		# hardware slots, including their native palette selection.
		actor.team = 1
		target.team = 0
	var first := 0 if from_left!=mirror else 1
	var sides := [target,actor] if first else [actor,target]
	for n in script.length():
		var path := script.left(n+1)
		var clip := Motion.plan(sides,first,distance,path,script==script.to_upper(),dance,"",mirror)
		if clip.is_empty():
			return false
		clip.final = path==script
		# One workbook case ends before a second impact was recorded.
		# Do not invent an extra flash on the unobserved continuation.
		clip.damage = 0
		if not ts and original[page].damage[n]!=null:
			clip.damage = int(original[page].damage[n])
		if ts:
			# Inspect the actual TS archive, even on jobs which normally
			# keep their original body. No equipment check is changed.
			var data: Array = Figures._book.casting[key]
			clip.models[first].merge({"key":key,"sheet":int(data[2]),"palette":int(data[3]),
				"shield":int(data[4]),"origin":"ts30"},true)
		markers[total] = "起手" if not n else ("反击" if clip.active!=first else "续攻")
		if clip.release>=0:
			var magic: bool = clip.models[clip.active].group==7 or clip.support or clip.models[clip.active].style>=128
			markers[total+clip.release] = "施法" if magic else "离手"
		if clip.dodge>=0:
			markers[total+clip.dodge] = "闪避"
		elif not dance:
			markers[total+clip.contact] = "回复" if clip.support else "命中"
		clip.begin = total
		clips.append(clip)
		total += int(clip.ticks)
	queue_redraw()
	return true


func _recording(index: int) -> bool:
	duel = presentation.select(index)
	clips = presentation.sequence(duel,mirror,ground,winter)
	if clips.is_empty() or ((cinematic or duel.distance>1) and not presentation.prepare(duel)):
		return false
	var changed: bool = duel.has("ground") and (ground!=ORIGINAL or winter)
	total = 0
	markers.clear()
	for clip: Dictionary in clips:
		var step: Array = duel.attacks[clip.order]
		var moment: int = clip.dodge if clip.dodge>=0 else clip.contact
		if not changed and (total!=step[0] or total+moment!=step[3]):
			return false
		markers[total] = "首击" if not clip.order else ("反击" if clip.order==1 and clip.first!=clip.active else "追击")
		if clip.has("hand") and clip.order:
			markers[total] = clip.hand[0]
		if clip.release>=0:
			var actor: Dictionary = clip.models[clip.active]
			markers[total+clip.release] = "施法" if actor.group==7 or actor.style>=128 else "离手"
		if clip.distance==3:
			var arrival := Prologue.Terrain.arrival_tick(clip)
			if arrival>0:
				markers[total+arrival] = "切景"
		markers[total+moment] = "闪避" if clip.dodge>=0 else "命中"
		if duel.pause>=0:
			markers[duel.pause] = "对白"
		if clip.has("collapse"):
			markers[total+clip.collapse] = "退场"
		total += int(clip.ticks)
	var sides: Array = clips[0].sides
	caption = sides[clips[0].first].name+"与"+sides[1-clips[0].first].name
	if duel.infantry:
		caption = sides[clips[0].first].title+" · "+caption
	var a: int = clips[0].first
	details = "%s    对    %s        %d 格" % [presentation.ITEMS[sides[a].item].name,
		presentation.ITEMS[sides[1-a].item].name,duel.distance]
	queue_redraw()
	return changed or (total==duel.ticks and (duel.fall<0 or markers.has(duel.fall)))


static func life(clip: Dictionary, tick: int) -> Vector2i:
	var hp: Vector2i = clip.hp
	var loss := Motion.damage_progress(clip.damage,tick-clip.contact)
	hp[1-clip.active] -= roundi(loss*clip.damage)
	if clip.leech>0:
		hp[clip.active] += roundi(clip.leech*Motion.healing_progress(clip.leech,tick-clip.contact))
	return hp


func seek(tick: int) -> void:
	playing = false
	cursor = clampi(tick,0,59 if level_preview else total-1)
	queue_redraw()


func _show_level() -> void:
	# Replay the reward from the first exchange with Sigurd at 99 EXP.
	# This is an HD preview. No extra order goes into the native record.
	cinematic = true
	if select_page(page,true,0):
		level_preview = true
		playing = true


func _process(delta: float) -> void:
	if armory.active:
		if armory.playing and armory.catalogue.focus<0:
			var previous := armory.cursor
			armory.advance(delta,battle_speed)
			audio.equipment(armory,previous)
			queue_redraw()
		return
	if playing and total and focus_index<0 and gallery.index<0 and gallery.frame<0:
		var span := total
		if level_preview:
			span = 60
		elif cinematic and recorded and not clips.is_empty():
			span = clips[-1].begin+Motion.play_ticks(clips[-1])
			if cursor>=span:
				cursor = 0.0
		var start := cursor
		var rate := 60.0 if level_preview else Motion.RATE
		cursor = Motion.advance_cursor(cursor,rate*delta*(battle_speed if cinematic else 1),span)
		if cinematic and recorded and not level_preview:
			audio.battle(clips,start,cursor)
		queue_redraw()


func _preview_sides(clip: Dictionary) -> Array:
	if ground==ORIGINAL:
		return clip.sides
	var sides: Array = clip.sides.duplicate()
	for side in 2:
		if ground[side]>=0:
			sides[side] = sides[side].duplicate()
			sides[side].terrain = ground[side]
	return sides


func _stage_clock() -> void:
	# Rebuild from the same commands. Patching a previously retimed clip
	# would accumulate a one-tick drift on every trip through the menu.
	if recorded and duel.has("ground") and duel.distance>1:
		if not _recording(duel.index):
			push_error("无法恢复实战记录的地形时序")
		cursor = minf(cursor,total-1)


func _landscape(code: Key) -> void:
	if not recorded or duel.distance<=1:
		return
	if code==KEY_BACKSPACE:
		ground = ORIGINAL
		winter = false
	elif code==KEY_Y:
		winter = not winter
	else:
		var slot := int(code==KEY_2)
		var cell: int = _preview_sides(clips[0])[slot].terrain
		for i in LANDSCAPES.size():
			if Prologue.Terrain.scene(LANDSCAPES[i],false)==Prologue.Terrain.scene(cell,false):
				var next: int = LANDSCAPES[(i+1)%LANDSCAPES.size()]
				var original_cell: int = clips[0].sides[slot].terrain
				ground[slot] = -1 if Prologue.Terrain.scene(next,false)==Prologue.Terrain.scene(original_cell,false) else next
				break
	playing = false
	_stage_clock()
	queue_redraw()


func _command(code: Key) -> void:
	if code==KEY_S:
		audio.toggle()
		queue_redraw()
		return
	if code not in [KEY_X,KEY_1,KEY_2,KEY_Y]:
		audio.stop()
	if armory.active:
		if code==KEY_X:
			battle_speed = battle_speed%3+1
		else:
			armory.command(code)
		queue_redraw()
		return
	if code==KEY_I and gallery.frame<0 and gallery.index<0 and focus_index<0:
		dragging = false
		armory.playing = true
		armory.select(armory.item)
		queue_redraw()
		return
	if gallery.frame>=0:
		var count: int = gallery.layouts[_entry()[2]].size()
		match code:
			KEY_B, KEY_ESCAPE: gallery.frame = -1
			KEY_LEFT, KEY_UP: gallery.frame = posmod(gallery.frame-1,count)
			KEY_RIGHT, KEY_DOWN: gallery.frame = (gallery.frame+1)%count
			KEY_HOME: gallery.frame = 0
			KEY_END: gallery.frame = count-1
		queue_redraw()
		return
	if gallery.index>=0:
		match code:
			KEY_P, KEY_ESCAPE, KEY_L: gallery.index = -1
			KEY_ENTER, KEY_SPACE, KEY_KP_ENTER: select_figure(gallery.index)
			_: gallery.move(code)
		queue_redraw()
		return
	if focus_index>=0:
		_browse(code)
		return
	if code==KEY_U:
		if level_preview:
			select_page(page,true,0)
		else:
			_show_level()
		return
	if cinematic and code==KEY_ESCAPE:
		code = KEY_V
	match code:
		KEY_X:
			if cinematic:
				battle_speed = battle_speed%3+1
				queue_redraw()
		KEY_1, KEY_2, KEY_Y, KEY_BACKSPACE: _landscape(code)
		KEY_V:
			level_preview = false
			if not recorded and not select_page(page,true):
				return
			cinematic = not cinematic and presentation.prepare(duel)
			dragging = false
			queue_redraw()
		KEY_T, KEY_C, KEY_H, KEY_J:
			cinematic = true
			var index := {KEY_T:Prologue.MOUNTED_INDEX,KEY_C:Prologue.INFANTRY_INDEX,
				KEY_H:Prologue.TERRAIN_INDEX,KEY_J:Prologue.SWORDS_INDEX}
			select_page(page,true,index[code])
		KEY_L:
			if figure>=0:
				gallery.index = figure
			else:
				focus_index = _record_start()+duel.index if recorded else page
			dragging = false
			queue_redraw()
		KEY_P:
			if figure>=0:
				select_page(page)
			else:
				gallery.index = last_figure
				dragging = false
				queue_redraw()
		KEY_B:
			if not _entry().is_empty():
				gallery.frame = 0
				dragging = false
				queue_redraw()
		KEY_W:
			if figure>=0:
				select_figure(figure,weapon+1,outcome)
		KEY_D:
			if figure>=0:
				select_figure(figure,weapon,outcome+1)
		KEY_SPACE:
			playing = not playing
			queue_redraw()
		KEY_LEFT: seek(floori(cursor)-1)
		KEY_RIGHT: seek(floori(cursor)+1)
		KEY_UP, KEY_PAGEUP, KEY_DOWN, KEY_PAGEDOWN:
			var step := -1 if code in [KEY_UP,KEY_PAGEUP] else 1
			if recorded:
				select_page(page,true,duel.index+step)
			elif figure>=0:
				select_figure(figure+step)
			else:
				select_page(page+step)
		KEY_HOME: seek(0)
		KEY_END: seek(total-1)
		KEY_G: select_page(original.size() if page<original.size() and figure<0 else 0)
		KEY_R:
			if recorded and return_to.x>=0:
				select_figure(return_to.x,return_to.y,return_to.z)
			else:
				select_page(page,not recorded)
		KEY_F:
			# Change the actual hardware opening. A mirrored view keeps
			# the existing recording and never changes its duration.
			if not recorded and not clips[0].support:
				left_opening = not left_opening
				mirror = false
				if figure>=0:
					select_figure(figure,weapon,outcome)
				else:
					select_page(page)
		KEY_M:
			var previous := cursor
			var rising := level_preview
			var reflected := Vector2i(ground.y,ground.x)
			var snow := winter
			mirror = not mirror
			if figure>=0:
				select_figure(figure,weapon,outcome)
			else:
				select_page(page,recorded,duel.get("index",0))
			cursor = previous
			level_preview = rising
			ground = reflected
			winter = snow
			if ground!=ORIGINAL or winter:
				_stage_clock()
		KEY_TAB:
			if level_preview:
				seek(0)
				return
			for tick: int in markers:
				if tick>floori(cursor):
					seek(tick)
					return
			seek(0)
		KEY_ESCAPE: _close()


func _notification(what: int) -> void:
	if what==NOTIFICATION_WM_CLOSE_REQUEST and get_tree().current_scene==self:
		_close()


func _close() -> void:
	if _closing:
		return
	_closing = true
	set_process(false)
	await audio.shutdown()
	get_tree().quit()


func _rail() -> Rect2:
	return Rect2(85,size.y-162,size.x-170,36)


func _gui_input(event: InputEvent) -> void:
	if armory.active and armory.catalogue.focus>=0:
		if event is InputEventMouseButton and event.pressed:
			if event.button_index in [MOUSE_BUTTON_WHEEL_UP,MOUSE_BUTTON_WHEEL_DOWN]:
				_command(KEY_PAGEUP if event.button_index==MOUSE_BUTTON_WHEEL_UP else KEY_PAGEDOWN)
			elif event.button_index==MOUSE_BUTTON_LEFT:
				for button: Array in buttons:
					if button[0].has_point(event.position):
						if button.size()==3:
							armory.select(button[1])
						else:
							_command(button[1])
						queue_redraw()
						return
		return
	if gallery.index>=0 or gallery.frame>=0:
		if event is InputEventMouseButton and event.pressed:
			if event.button_index in [MOUSE_BUTTON_WHEEL_UP,MOUSE_BUTTON_WHEEL_DOWN]:
				var back: bool = event.button_index==MOUSE_BUTTON_WHEEL_UP
				if gallery.index>=0:
					_command(KEY_PAGEUP if back else KEY_PAGEDOWN)
				else:
					_command(KEY_LEFT if back else KEY_RIGHT)
			elif event.button_index==MOUSE_BUTTON_LEFT:
				for b: Array in buttons:
					if b.size()==3 and b[0].has_point(event.position):
						match b[2]:
							"figure": select_figure(b[1])
							"group": gallery.index = b[1]
							"frame": gallery.frame = b[1]
							"key": _command(b[1])
						queue_redraw()
						return
		return
	if focus_index>=0:
		var click: bool = event is InputEventMouseButton and event.button_index==MOUSE_BUTTON_LEFT and event.pressed
		if click or event is InputEventMouseMotion:
			for button: Array in buttons:
				if button.size()==3 and button[0].has_point(event.position):
					if button[2]=="gallery" and click:
						_browse(KEY_P)
					elif button[2]=="case" and click:
						_open_case(button[1])
					elif click or button[2]=="case":
						focus_index = button[1]
						queue_redraw()
					return
		return
	if event is InputEventMouseButton and event.button_index==MOUSE_BUTTON_LEFT:
		dragging = not armory.active and not cinematic and event.pressed and _rail().has_point(event.position)
		if event.pressed and not dragging:
			for button: Array in buttons:
				if button.size()==2 and button[0].has_point(event.position):
					_command(button[1])
					return
			if cinematic or armory.active:
				_command(KEY_SPACE)
	if dragging and (event is InputEventMouseMotion or event is InputEventMouseButton):
		seek(roundi((event.position.x-_rail().position.x)/_rail().size.x*(total-1)))


func _unhandled_key_input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed:
		var navigating := gallery.index>=0 or focus_index>=0
		if not event.echo or event.keycode in [KEY_LEFT,KEY_RIGHT] or (navigating and event.keycode in [KEY_UP,KEY_DOWN]):
			_command(event.keycode)
		get_viewport().set_input_as_handled()


func _control(x: float, text: String, code: Key, highlight := false) -> void:
	var box := Rect2(x,size.y-96,180,57)
	buttons.append([box,code])
	_slab(box,Color("163745") if highlight else Color("0d2130"),GOLD if highlight else GILT,10)
	_label(box.position+Vector2(0,38),text,23,GOLD if highlight else PAPER,180,CENTER,true)


func _record_start() -> int:
	return original.size()+mounted.size()


func _open_case(index: int) -> void:
	if index>=_record_start():
		cinematic = true
		select_page(page,true,index-_record_start())
	else:
		select_page(index)


func _browse(code: Key) -> void:
	var recordings := focus_index>=_record_start()
	var first := _record_start() if recordings else (original.size() if focus_index>=original.size() else 0)
	var count := presentation.all_records().size() if recordings else (mounted.size() if first else original.size())
	var step := 0
	match code:
		KEY_L, KEY_ESCAPE:
			focus_index = -1
		KEY_P:
			focus_index = -1
			gallery.index = last_figure
		KEY_R: focus_index = _record_start()
		KEY_G: focus_index = 0 if first else original.size()
		KEY_TAB:
			focus_index = 0 if recordings else (original.size() if not first else _record_start())
		KEY_LEFT: step = -1
		KEY_RIGHT: step = 1
		KEY_UP: step = -COLUMNS
		KEY_DOWN: step = COLUMNS
		KEY_HOME: focus_index = first
		KEY_END: focus_index = first+count-1
		KEY_U: _show_level()
		KEY_T: _open_case(_record_start()+Prologue.MOUNTED_INDEX)
		KEY_C: _open_case(_record_start()+Prologue.INFANTRY_INDEX)
		KEY_H: _open_case(_record_start()+Prologue.TERRAIN_INDEX)
		KEY_J: _open_case(_record_start()+Prologue.SWORDS_INDEX)
		KEY_SPACE, KEY_ENTER, KEY_KP_ENTER:
			_open_case(focus_index)
	if step:
		focus_index = first+posmod(focus_index-first+step,count)
	queue_redraw()


func _record_catalogue() -> void:
	var records := presentation.all_records()
	var column := (size.x-144)/COLUMNS
	var height := (size.y-218)/ceilf(float(records.size())/COLUMNS)
	for i in records.size():
		var record: Dictionary = records[i]
		var sides := presentation.lineup(record)
		var first: int = 1-(record.attacks[0][1]&1)
		var at := Vector2(82+(i%COLUMNS)*column,145+floori(float(i)/COLUMNS)*height)
		var box := Rect2(at,Vector2(column-18,height-8))
		var selected := _record_start()+i==focus_index
		_slab(box,Color("194b58") if selected else Color("0a2130ee"),GOLD if selected else DIM,13)
		var portrait := presentation.avatar(sides[1])
		var edge := minf(96,box.size.y-16)
		if portrait:
			draw_texture_rect(portrait,Rect2(at+Vector2(13,(box.size.y-edge)*0.5),Vector2.ONE*edge),false)
		var pos := at+Vector2(edge+33,box.size.y*0.5)
		var width := box.size.x-edge-48
		var mounted_cast: bool = record.get("mounted",false)
		var nameplate: String = record.get("ground","TS30" if mounted_cast else "序章")
		if record.get("infantry",false):
			nameplate = sides[first].title
		_label(pos+Vector2(0,-22),"%02d   %s" % [i+1,nameplate],21,GOLD,width-85,LEFT,true)
		_digits(pos+Vector2(width-85,-22),"%d F" % record.ticks,21,MUTE,85,RIGHT)
		var title: String = sides[first].name+"  ·  "+sides[1-first].name
		_label(pos+Vector2(0,9),title,25,PAPER,width,LEFT,true)
		var events := PackedStringArray()
		for n in record.attacks.size():
			var cmd: int = record.attacks[n][1]
			if record.has("hands") and record.hands[n].size()>4:
				# Keep the skill visible even on a critical or a miss.
				events.append(record.hands[n][0]+("·必杀" if cmd&4 else ""))
			elif cmd&8:
				events.append(presentation.ITEMS[sides[first].item].name+" · 闪避" if n==0 else "闪避")
			elif cmd&4:
				events.append("必杀")
			elif not n:
				events.append(presentation.ITEMS[sides[first].item].name)
			elif record.has("hands"):
				events.append(record.hands[n][0])
			else:
				events.append("反击" if n==1 and (cmd&1)==first else "追击")
		if record.pause>=0:
			events.append("对白 %d 帧" % (record.fall-record.pause))
		var summary: String = record.get("summary","  /  ".join(events))
		_label(pos+Vector2(0,38),summary,20,ACCENT if selected else MUTE,width)
		if recorded and duel.index==i:
			_diamond(pos+Vector2(-10,-29),5,ACCENT)
		buttons.append([box,_record_start()+i,"case"])
	_center(size.y-30,"方向键  选择       回车  打开战斗       T  骑乘施法       C  步兵施法       H  远攻地形       J  魔法剑       U  升级       Tab  切换分组       L  返回",22,MUTE)


func _catalogue() -> void:
	var recordings := focus_index>=_record_start()
	var ts := not recordings and focus_index>=original.size()
	var first := original.size() if ts else 0
	var count := mounted.size() if ts else original.size()
	var start := size.x*0.5-292
	var row := (size.y-218)/11
	var column := (size.x-144)/COLUMNS
	draw_rect(Rect2(Vector2.ZERO,size),Color("03101eee"))
	_label(Vector2(85,91),"动作目录",39,PAPER,460,LEFT,true)
	buttons.clear()
	var tabs := ["实战回放    R","原版实测    44","TS30 骑乘    39"]
	var groups := [_record_start(),0,original.size()]
	for i in tabs.size():
		var box := Rect2(start+(i-1)*296,37,284,76)
		var active := i==(0 if recordings else (2 if ts else 1))
		_slab(box,Color("214552") if active else NIGHT,GOLD if active else BORDER,12)
		_label(box.position+Vector2(0,49),tabs[i],28,GOLD if active else MUTE,284,CENTER,true)
		buttons.append([box,groups[i],"group"])
	gallery._button(self,Rect2(start+592,37,284,76),"人物图鉴    P",0,"gallery")
	var back := Rect2(size.x-287,47,200,58)
	_slab(back,NIGHT,GILT,10)
	_label(back.position+Vector2(0,39),"返回   Esc",23,PAPER,200,CENTER)
	buttons.append([back,-1,"group"])
	if recordings:
		_record_catalogue()
		return
	for n in count:
		var at := Vector2(82+(n%COLUMNS)*column,145+floori(float(n)/COLUMNS)*row)
		var box := Rect2(at,Vector2(column-18,row-9))
		var selected := first+n==focus_index
		var title: String = mounted[n][3]+" · "+mounted[n][4] if ts else original[n].title
		var y := (box.size.y+19)*0.5
		_slab(box,Color("225260") if selected else Color("0a2130d0"),GOLD if selected else DIM,9)
		_digits(at+Vector2(18,y),"%02d" % (n+1),26,GOLD,48)
		_label(at+Vector2(76,y),title,24,PAPER if selected else Color("d3e0df"),box.size.x-90)
		if not recorded and first+n==page:
			_diamond(at+Vector2(59,box.size.y*0.5),4,ACCENT)
		buttons.append([box,first+n,"case"])
	_center(size.y-30,"方向键  选择       回车  打开       R  实战回放       Tab  切换分组       L  返回",22,MUTE)


func _counters(clip: Dictionary, tick: int) -> void:
	var hp := life(clip,tick)
	for i in 2:
		var actor: Dictionary = clip.sides[i]
		var color := Color("79deff") if actor.team==0 else Color("ff9380")
		var at := Vector2(82 if i==0 else size.x-572,size.y-322)
		_slab(Rect2(at,Vector2(490,78)),Color("051622ee"),color if clip.active==i else GILT,12)
		_label(at+Vector2(24,37),actor.name,24,PAPER,234,LEFT,true)
		_digits(at+Vector2(244,37),"HP   %d / %d" % [hp[i],actor.max_hp],25,color,222,RIGHT)
		_gauge(Rect2(at+Vector2(25,51),Vector2(440,10)),float(hp[i])/actor.max_hp,color,i==0,Color("303849"))


func _battle_portrait(side: Dictionary) -> Dictionary:
	return presentation.portraits[side.actor]


func _battle_weapon(id: int, at: Vector2) -> String:
	var item: Dictionary = presentation.ITEMS[id]
	var box := Rect2(at-Vector2(26,26),Vector2(52,52))
	_slab(box,item.color.darkened(0.72),Color(item.color,0.68),3)
	draw_texture_rect(presentation.art.weapon(item),box.grow(-1),false)
	return item.name


func _terrain_controls(sides: Array) -> void:
	var changed := ground!=ORIGINAL or winter
	var at := Vector2(size.x*0.5,size.y-305)
	if playing:
		if changed:
			_ink(Rect2(at-Vector2(180,21),Vector2(360,42)),Color("071522cf"))
			_center(at.y+8,"地形预览 · 结算不变",21,GOLD,true)
		return
	var labels := ["1   左侧 · "+LANDMARKS[sides[0].terrain],"2   右侧 · "+LANDMARKS[sides[1].terrain],
		"Y   "+("冬景" if winter else "常景"),"退格   还原"]
	var keys := [KEY_1,KEY_2,KEY_Y,KEY_BACKSPACE]
	var widths := [232,232,146,154]
	var x := at.x-400
	for i in keys.size():
		var box := Rect2(x,at.y-22,widths[i],46)
		var active: bool = ground[i]>=0 if i<2 else (winter if i==2 else changed)
		_slab(box,Color("143b48f2") if active else Color("061824ec"),GOLD if active else GILT,8)
		_label(box.position+Vector2(0,31),labels[i],21,PAPER,widths[i],CENTER,true)
		buttons.append([box,keys[i]])
		x += widths[i]+12


func _sound_button() -> void:
	var title := "静音   S" if audio.muted else "音效   S"
	armory.catalogue._arrow(self,Rect2(size.x-602,44,158,57),title,KEY_S)


func _battle_frame(clip: Dictionary, tick: int) -> void:
	if level_preview:
		clip = clips[-1]
	clip.fixed_camera = fixed_camera and clip.distance==2
	var cut := presentation.snapshot(clip,clip.order)
	cut.sides = _preview_sides(clip)
	if duel.pause>=0 and cursor>=duel.pause and cursor<duel.fall:
		cut.quote = duel.quote
	var duration := float(clip.ticks)
	if level_preview:
		var slot := 0 if mirror else 1
		var reward := Actors.Level.state(slot,cut.sides[slot].level+1,cursor/60.0)
		scene.present(self,cut,{},1.0,clip.contact/duration,cursor/60.0,presentation.effects,winter,reward)
	else:
		scene.present(self,cut,presentation.contact(cut),tick/duration,clip.contact/duration,cursor/Motion.RATE,presentation.effects,winter)
	buttons.clear()
	if duel.distance>1:
		_terrain_controls(cut.sides)
	_sound_button()
	Hud.speed_button(self,battle_speed)
	buttons.append([Hud.speed_rect(self),KEY_X])
	var at := Vector2(size.x-414,44)
	var box := Rect2(at,Vector2(168,57))
	buttons.append([box,KEY_V])
	_slab(box,Color("0c2231df"),GILT,10)
	_label(at+Vector2(0,38),"逐帧   V",23,PAPER,168,CENTER,true)
	if not playing:
		var title := ("TS30  " if duel.mounted else ("步兵  " if duel.infantry else ""))+"%02d / %02d" % [duel.index+1,presentation.records.size()]
		if level_preview:
			title = "升级演示    U"
		_slab(Rect2(66,44,252,57),Color("0c2231df"),GILT,10)
		_label(Vector2(66,82),"↑   "+title+"   ↓",23,PAPER,252,CENTER,true)
		buttons.append([Rect2(66,44,126,57),KEY_UP])
		buttons.append([Rect2(192,44,126,57),KEY_DOWN])
		var menu := Rect2(334,44,150,57)
		_slab(menu,Color("0c2231df"),GILT,10)
		_label(menu.position+Vector2(0,38),"目录   L",23,PAPER,150,CENTER,true)
		buttons.append([menu,KEY_L])
		var weapons := Rect2(66,118,150,57) if cut.has("quote") else Rect2(500,44,150,57)
		_slab(weapons,Color("0c2231df"),GILT,10)
		_label(weapons.position+Vector2(0,38),"武器   I",23,PAPER,150,CENTER,true)
		buttons.append([weapons,KEY_I])
		# Keep the frame counter below the controls, including on a flash.
		var counter := Rect2(size.x-260,117,194,47)
		_slab(counter,Color("061824e6"),GILT,8)
		_digits(counter.position+Vector2(0,33),"%03d / %03d" % [floori(cursor),59 if level_preview else total-1],
			26,PAPER,counter.size.x,CENTER)


func _draw() -> void:
	_field_stage.visible = false
	if armory.active:
		armory.draw(self)
		return
	if not total:
		return
	var now := floori(cursor)
	var clip: Dictionary = clips[0]
	for next: Dictionary in clips:
		if next.begin>now:
			break
		clip = next
	var tick: int = now-clip.begin
	if cinematic and focus_index<0 and gallery.index<0:
		_battle_frame(clip,tick)
		return
	var zoom := Actors.pixel_size(self,minf(size.x/256.0,(size.y-340.0)/100.0))
	var ts := not recorded and figure<0 and page>=original.size()
	var dim := 0.0
	if recorded and clip.distance>1 and focus_index<0 and gallery.index<0:
		dim = scene.terrain.ranged(self,_preview_sides(clip),clip,tick,Vector2.ZERO,cursor/Motion.RATE,winter)
	else:
		art.backdrop(self,"grove" if ts else "uplands",Vector2(0.50,0.64),1.09)
	if gallery.frame>=0:
		gallery.frames(self,_entry(),clip.models[clip.first])
		return
	if gallery.index>=0:
		gallery.catalogue(self)
		return
	if focus_index>=0:
		_catalogue()
		return
	var base := Vector2(size.x/2,size.y-338).round()
	var tone := Motion.display_tone(clip,tick,clip.damage)
	Actors.draw(self,clip,tick,base,zoom,tone,1,{},{},0)
	if dim>0:
		draw_rect(Rect2(Vector2.ZERO,size),Color(Color.BLACK,dim))
	if recorded:
		_counters(clip,tick)
	_ink(Rect2(0,0,size.x,142),NIGHT)
	var number := page-original.size()+1 if ts else page+1
	var heading := "序章  实战" if recorded else ("TS30  骑乘" if ts else "原版  实测")
	if figure>=0:
		heading = "人物  试演"
	elif recorded and duel.has("ground"):
		heading = "远攻  地形"
	elif recorded and duel.infantry:
		heading = "步兵  施法"
	elif recorded and duel.mounted:
		heading = "TS30  实战"
	_label(Vector2(84,60),heading,26,GOLD,320,LEFT,true)
	if recorded:
		var action: String = markers[clip.begin]
		if duel.pause>=0 and now>=duel.pause and now<duel.fall:
			action = "对白"
		_label(Vector2(84,105),"%02d   %s" % [duel.index+1,action],29,PAPER,190,LEFT,true)
	elif figure>=0:
		_digits(Vector2(84,104),"%03d / %03d" % [figure+1,gallery.units.size()],29,PAPER)
	else:
		_digits(Vector2(84,107),"%02d  /  %02d" % [number,mounted.size() if ts else original.size()],36,PAPER)
	_center(65,caption,39,PAPER,true)
	var note := details
	if recorded and (ground!=ORIGINAL or winter):
		var pair := _preview_sides(clip)
		note = "预览    "+LANDMARKS[pair[0].terrain]+"   /   "+LANDMARKS[pair[1].terrain]+("    冬景" if winter else "")
	_center(106,note,22,GOLD)
	var role: Dictionary = clip.models[clip.active]
	_label(Vector2(size.x-486,61),"M%02X   Q%02X" % [role.pack,clip.request],27,GOLD,400,RIGHT,true)
	var frames := []
	for slot in 4:
		var state := Motion.pose(clip,slot,tick)
		frames.append("F%02X" % state.x if state.x>=0 else "—")
	_label(Vector2(size.x-566,104),"    ".join(frames),23,PAPER,480,RIGHT)
	var rail := _rail()
	_ink(Rect2(0,size.y-234,size.x,264),Color("04101af9"))
	draw_rect(Rect2(0,size.y-220,size.x,220),Color("06121edc"))
	_rule(Vector2(0,size.y-220),size.x,GILT)
	var point := Vector2(rail.position.x,rail.get_center().y)
	_gauge(Rect2(point-Vector2(0,3),Vector2(rail.size.x,6)),float(now)/(total-1),ACCENT,false,Color("426073"))
	var label_x := -100.0
	for event: int in markers:
		var at := point+Vector2(rail.size.x*event/(total-1),0)
		_diamond(at,7,GOLD)
		# Two spells begin only ten ticks after their attack request.
		# Keep the labels legible without displacing the tick marks.
		label_x = maxf(at.x,label_x+59)
		if label_x>at.x:
			draw_line(at+Vector2(0,-9),Vector2(label_x,at.y-19),GILT,1.3,true)
		_label(Vector2(label_x-60,at.y-24),markers[event],20,GOLD,120,CENTER)
	var playhead := point+Vector2(rail.size.x*now/(total-1),0)
	draw_circle(playhead,11,Color("07212b"))
	draw_circle(playhead,8,ACCENT,true,-1,true)
	buttons.clear()
	var index_box := Rect2(282,42,168,60)
	_slab(index_box,Color("0c2231bf"),GILT,10)
	_label(index_box.position+Vector2(0,40),"目录    L",24,PAPER,168,CENTER,true)
	buttons.append([index_box,KEY_L])
	if not recorded and not clip.support:
		var side_box := Rect2(464,42,180,60)
		var side := "左先攻" if left_opening else "右先攻"
		_slab(side_box,Color("0c2231bf"),GILT,10)
		_label(side_box.position+Vector2(0,40),side+"   F",23,ACCENT if left_opening else PAPER,180,CENTER,true)
		buttons.append([side_box,KEY_F])
	_control(83,"上一人   ↑" if figure>=0 else "上一例   ↑",KEY_UP)
	_control(279,"暂停   空格" if playing else "播放   空格",KEY_SPACE,true)
	_control(475,"下一人   ↓" if figure>=0 else "下一例   ↓",KEY_DOWN)
	if figure>=0:
		if choices>1:
			_control(671,"换装备   W",KEY_W)
		else:
			_control(671,"镜像   M",KEY_M,mirror)
		if clip.support:
			_control(867,"下一事件   Tab",KEY_TAB)
		else:
			_control(867,"换结果   D",KEY_D)
		if _entry().is_empty():
			_control(1063,"下一事件   Tab",KEY_TAB)
		else:
			_control(1063,"拆帧   B",KEY_B)
		_control(1259,"返回   P",KEY_P)
	else:
		_control(671,"下一事件   Tab",KEY_TAB)
		if ts:
			_control(867,"骑乘实战   T",KEY_T)
		else:
			_control(867,"返回样例   R" if recorded else "序章实战   R",KEY_R,recorded)
		_control(1063,"人物图鉴   P",KEY_P)
		if ts:
			_control(1259,"拆帧   B",KEY_B)
		else:
			_control(1259,"战斗画面   V",KEY_V)
	_digits(Vector2(size.x-425,size.y-56),"%04d   /   %04d" % [now,total-1],36,ACCENT,340,RIGHT)
