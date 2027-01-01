extends SceneTree
## Opt-in launcher for the stock scene. No changes to the normal startup,
## campaign, save format or input mappings.

const Scene := preload("res://scenes/hd_maps.tscn")
const Pilot := preload("res://tools/ai_pad/pilot.gd")
const Route := preload("res://tools/ai_pad/route.gd")
const Profile := preload("res://src/campaign/control_profile.gd")
const Display := preload("res://tools/ai_pad/display.gd")
const DEVICE := 83

class SilentBank extends "res://src/campaign/audio_bank.gd":
	func stream(_file: String) -> AudioStreamOggVorbis:
		return null

var data := Route.new()
var player := Pilot.new()
var view
var scratch := DirAccess.create_temp("fe4-ai-pad")
var check := false
var silent := false
var delay := 0.0
var waiting := 0.0
var display: Display
var show_pad := true
var speed := 1.0
var _reading := []
var elapsed := 0.0
var done := false
var _closing := false
var start_time := Time.get_ticks_msec()


func _initialize() -> void:
	call_deferred("_start")


func _start() -> void:
	var route := "res://tools/ai_pad/route"
	var first := "00"
	var last := "11"
	for arg in OS.get_cmdline_user_args():
		if arg.begins_with("--route="):
			route = arg.trim_prefix("--route=")
		elif arg.begins_with("--from="):
			first = arg.trim_prefix("--from=")
		elif arg.begins_with("--to="):
			last = arg.trim_prefix("--to=")
		elif arg.begins_with("--only="):
			first = arg.trim_prefix("--only=")
			last = first
		elif arg=="--check":
			check = true
		elif arg=="--silent":
			silent = true
		elif arg=="--clean":
			show_pad = false
		elif arg.begins_with("--tempo="):
			speed = arg.trim_prefix("--tempo=").to_float()
			if speed<0.5 or speed>2.0:
				_stop("操作速度范围为 0.5 到 2")
				return
		elif arg=="--trace":
			player.trace = true
		else:
			_stop("未知参数 "+arg)
			return
	if check and DisplayServer.get_name()!="headless":
		_stop("请用 --headless 运行检查")
		return
	silent = silent or check or DisplayServer.get_name()=="headless"
	if not scratch or not data.open(route,first,last):
		_stop(data.error if scratch else "无法创建临时存档目录")
		return
	view = Scene.instantiate()
	view.child_entered_tree.connect(_isolate)
	root.add_child(view)
	current_scene = view
	if not view.ready_for_input or not view.frontend:
		_stop("正式场景初始化失败")
		return
	var dir := scratch.get_current_dir()
	if view.director.saves.base.get_base_dir()!=dir or view.frontend.prefs.path.get_base_dir()!=dir:
		_stop("临时目录隔离失败")
		return
	var prefs = view.frontend.prefs
	var before: Dictionary = prefs.values.duplicate()
	prefs.values.controls = Profile.PAD
	prefs.values.grid = 1
	if silent:
		prefs.values.music_volume = 0
		prefs.values.sound_volume = 0
		prefs.values.voice_volume = 0
	prefs.apply(view,before)
	view.sound.levels(prefs.values)
	player.setup(view,data)
	var layer := CanvasLayer.new()
	layer.layer = 90
	root.add_child(layer)
	display = Display.new()
	display.view = view
	display.enabled = show_pad and not check
	layer.add_child(display)
	display.close_requested.connect(_close)
	auto_accept_quit = false
	root.close_requested.connect(_close)
	print("PAD_START ",first," -> ",last," check=",check," controls=",view.control_scheme)
	delay = 0.65
	process_frame.connect(_frame)


func _isolate(node: Node) -> void:
	var dir := scratch.get_current_dir()
	if node==view.sound and silent:
		node.bank = SilentBank.new()
	elif node==view.director:
		node.manual_slot = dir.path_join("ai.json")
		node.completion_slot = dir.path_join("ending.json")
		if data.previous_save!="":
			DirAccess.make_dir_recursive_absolute(node.saves.folder(1))
			var slot := FileAccess.open(node.saves.manual(1),FileAccess.WRITE)
			if slot:
				slot.store_string(data.previous_save)
				slot.close()
	elif node==view.frontend:
		node.prefs.path = dir.path_join("interface.json")


func _button(code: int, down: bool) -> void:
	if code in [Profile.LT,Profile.RT]:
		var axis := InputEventJoypadMotion.new()
		axis.device = DEVICE
		axis.axis = JOY_AXIS_TRIGGER_LEFT if code==Profile.LT else JOY_AXIS_TRIGGER_RIGHT
		axis.axis_value = 1.0 if down else 0.0
		root.push_input(axis,true)
		return
	var ev := InputEventJoypadButton.new()
	ev.device = DEVICE
	ev.button_index = code
	ev.pressed = down
	ev.pressure = 1.0 if down else 0.0
	root.push_input(ev,true)


func _send(key: int) -> void:
	var chord := key>=Pilot.CHORD
	var code := key-Pilot.CHORD if chord else key
	if player.trace:
		print("PAD_KEY ",key," ",player.diagnostics())
	display.injecting = true
	if chord:
		_button(Pilot.VIEW,true)
	_button(code,true)
	_button(code,false)
	if chord:
		_button(Pilot.VIEW,false)
	display.injecting = false
	if not check:
		display.show_key(code,chord)
	delay = player.delay/speed


func _close() -> void:
	if _closing:
		return
	_closing = true
	done = true
	paused = true
	await view.sound.shutdown()
	quit(0 if display.stopped=="" else 1)


func _stop(reason: String) -> void:
	done = true
	printerr("PAD_STOP ",reason)
	if player.view:
		printerr(player.diagnostics())
	if display and DisplayServer.get_name()!="headless":
		display.freeze("AI 已停止    %s 第 %d 步    %s" % [data.entry.id,player.step+1,reason.left(40)])
		return
	quit(1)


func _success() -> void:
	done = true
	print("PAD_PASS chapters=",data.last-data.first+1," actions=",player.acted-player.withdrawn,
		" undo=",player.rewinds," withdrawn=",player.withdrawn,
		" arena=",player.arena_wins," gold=",player.arena_gold," losses=",player.arena_losses," yields=",player.arena_yields,
		" inspect=",player.inspected," levels=",player.levels," rerolls=",player.rerolls,
		" forecast=",player.forecasts," tiles=",player.tiles," path_tiles=",player.path_tiles,
		" gestures=",player.presses," clock=",elapsed," seconds=",(Time.get_ticks_msec()-start_time)/1000.0)
	if DisplayServer.get_name()=="headless":
		_close()


# Pause once per newly visible decision, in addition to the button cadence.
# Do not send a timed series of commands during a movie, a battle or a load.
func _reading_time() -> float:
	var d = view.director
	var token := []
	var seconds := 0.0
	if view.frontend.menu=="":
		if d.gaining and d.announcement.display=="level" and d.growth_time>=d.growth_duration and not d.reroll_prompt:
			token = ["level",d.announcement.index,d.announcement.rerolls,d.growth_choice]
			seconds = 0.78
		elif d.arena_state=="result" and not d.gaining:
			token = ["result"]
			seconds = 0.75
		elif d.result_visible and not d.busy:
			token = ["chapter"]
			seconds = 2.8
		elif d.field_active() and d._previewing_attack():
			token = ["forecast",d.choice]
			seconds = 0.8
		elif d.field_active() and d.aiming():
			token = ["aim",d.choice]
			seconds = 0.22
	if token==_reading:
		return 0.0
	_reading = token
	return seconds/speed


func _frame() -> void:
	if done or paused:
		return
	var delta: float = root.get_process_delta_time()
	elapsed += delta
	delay -= delta
	if not check:
		if delay>0.0:
			return
		delay = _reading_time()
		if delay>0.0:
			return
	var slice := Time.get_ticks_msec()
	for i in (2048 if check else 1):
		var key := player.next()
		if player.error!="":
			_stop(player.error)
			return
		if player.finished:
			_success()
			return
		if key!=Pilot.WAIT:
			waiting = 0.0
			_send(key)
		elif view.frontend.book.loading:
			if Time.get_ticks_msec()-start_time>300000:
				_stop("章节预览读取超时")
			return
		elif check:
			# Advance presentation time only. The same button path handles
			# every menu, growth wheel, arena interruption and movement.
			var d = view.director
			if player.arena_wait>0.0:
				d._process(player.arena_wait)
			elif d.busy:
				d._process(1.0 if d.world.chapter>=0 else maxf(2.0,d._timer+0.001))
			waiting += 1.0
		else:
			waiting += delta
		if waiting>(20000.0 if check else 1800.0):
			_stop("等待游戏交还控制超时")
			return
		if check and Time.get_ticks_msec()-slice>80:
			return
