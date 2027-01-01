extends "res://tools/ai_pad/run.gd"
## End-to-end controller smoke test. The production launcher makes every
## decision. This test only observes the viewport and exercises its input gate.

var checks := 0
var failures := 0
var pressed := 0
var released := 0
var arrows := 0
var decisions := 0
var injected := 0
var snapshots := 0
var state_checked := false


func expect(value: bool, message: String) -> void:
	checks += 1
	if not value:
		failures += 1
		push_error(message)


func _key(code: Key) -> void:
	for down in [true,false]:
		var ev := InputEventKey.new()
		ev.keycode = code
		ev.pressed = down
		root.push_input(ev,true)


func _start() -> void:
	check = true
	super._start()
	if done:
		return
	data.last = data.first
	var dir := scratch.get_current_dir()
	expect(view.control_scheme==Profile.PAD,"手柄操作方案")
	expect(view.director.manual_slot.get_base_dir()==dir,"手动存档隔离")
	expect(view.director.completion_slot.get_base_dir()==dir,"章节存档隔离")
	expect(view.frontend.prefs.path.get_base_dir()==dir,"偏好隔离")
	expect(not display.enabled,"无画面检查默认关闭按键提示")
	_key(KEY_F7)
	expect(display.enabled,"显示按键")
	_key(KEY_F7)
	expect(not display.enabled,"隐藏按键")
	_key(KEY_F8)
	expect(paused,"暂停")
	_frame()
	expect(player.presses==0,"暂停时不发操作")
	_key(KEY_F8)
	expect(not paused,"继续")


func _button(code: int, down: bool) -> void:
	if down:
		pressed += 1
	else:
		released += 1
	super._button(code,down)


func _send(key: int) -> void:
	var d = view.director
	if not state_checked and d.field_active() and d.selected=="":
		var cursor: Vector2i = view.cursor.cell
		var before: int = d.game.s.seed
		var ev := InputEventJoypadButton.new()
		ev.device = 42
		ev.button_index = JOY_BUTTON_X
		ev.pressed = true
		root.push_input(ev,true)
		ev.pressed = false
		root.push_input(ev,true)
		_key(KEY_ESCAPE)
		expect(d.inspecting=="" and not d.menu_open,"外部手柄和键盘不干扰路线")
		var file: Array = data.checks[player.step]
		var probe := Pilot.new()
		probe.setup(view,data)
		probe.step = player.step
		# Deliberately alter the expected seed, never the game.
		file[2] += 1
		expect(probe.next()==Pilot.WAIT and probe.error!="","检查点偏差时不发输入")
		file[2] -= 1
		expect(view.cursor.cell==cursor and before==d.game.s.seed,"拒绝操作没有副作用")
		state_checked = true
	if d.gaining and d.reroll_prompt and key==Pilot.A:
		decisions += 1
	if d.inspecting=="unit" and key==Pilot.B:
		snapshots += 1
	var cell: Vector2i = view.cursor.cell
	var moving: bool = player.next_cell.x>=0
	super._send(key)
	injected += 1
	expect(view.gamepad._held.is_empty(),"手柄按键已全部松开")
	if moving:
		arrows += 1
		var delta: Vector2i = view.cursor.cell-cell
		expect(absi(delta.x)+absi(delta.y)==1,"每次十字键只移动一个相邻格")


func _success() -> void:
	expect(pressed==released and pressed>=injected,"成对按下并松开")
	expect(injected==player.presses and arrows==player.tiles and arrows>0,"实际地图操作与统计一致")
	expect(decisions==player.rerolls,"每次重骰都有确认")
	expect(snapshots==player.inspected,"实际进入人物情报")
	expect(state_checked,"已测试操作偏差")
	if data.entry.id=="00":
		expect(player.path_tiles>0 and player.forecasts>0,"移动路径和攻击预判")
		expect(player.undos==1 and player.withdrawn==2,"再移动后悔棋")
		expect(player.levels==18 and player.rerolls==25,"选择与确认成长")
	print("AI_PAD_TEST checks=",checks," failures=",failures)
	if failures:
		_stop("手柄专项测试失败")
		return
	super._success()
