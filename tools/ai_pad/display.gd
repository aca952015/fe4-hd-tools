extends Control
## A small readout of gestures that reached the player viewport. Keep real
## pointer movement and other controllers from changing an unattended run.

signal close_requested

const Nav = preload("res://tools/ai_pad/navigation.gd")
const Profile = preload("res://src/campaign/control_profile.gd")
const Xbox = Profile.Xbox
const DIR := {Nav.LEFT:"Left",Nav.RIGHT:"Right",Nav.UP:"Up",Nav.DOWN:"Down"}
const FACE := {Nav.A:"A",Nav.B:"B",Nav.X:"X",JOY_BUTTON_Y:"Y"}
const AXIS := {Nav.A:Vector2.DOWN,Nav.B:Vector2.RIGHT,Nav.X:Vector2.LEFT,JOY_BUTTON_Y:Vector2.UP}
const TOP := {Nav.LB:"LB",Nav.RB:"RB",Profile.LT:"LT",Profile.RT:"RT"}
const GOLD := Color("efcf8a")
const MINT := Color("82f7d9")
const INK := Color("081a26ee")
const EXTENT := Vector2(190,72)

var view
var injecting := false
var enabled := true
var stopped := ""
var _key := -1
var _chord := false
var _age := 9.0
var _frame := StyleBoxFlat.new()
var _origin := Vector2.ZERO
var _mouse_mode := Input.MOUSE_MODE_VISIBLE


func _ready() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS
	mouse_filter = Control.MOUSE_FILTER_IGNORE
	set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	_frame.bg_color = INK
	_frame.set_border_width_all(1)
	_frame.border_color = Color("bea979ba")
	_frame.set_corner_radius_all(19)
	_frame.shadow_color = Color("02080b78")
	_frame.shadow_size = 4
	_mouse_mode = Input.mouse_mode
	get_window().focus_entered.connect(_cursor.bind(true))
	get_window().focus_exited.connect(_cursor.bind(false))
	_cursor(get_window().has_focus())


func _cursor(focused: bool) -> void:
	if DisplayServer.get_name()!="headless":
		Input.mouse_mode = Input.MOUSE_MODE_HIDDEN if focused and not get_tree().paused else _mouse_mode


func _exit_tree() -> void:
	_cursor(false)


func freeze(reason: String) -> void:
	stopped = reason
	get_tree().paused = true
	_cursor(false)
	modulate.a = 1.0
	queue_redraw()


func _input(event: InputEvent) -> void:
	if injecting:
		return
	if event is InputEventKey and event.pressed and not event.echo:
		match event.keycode:
			KEY_F7: enabled = not enabled
			KEY_F8:
				if stopped=="":
					get_tree().paused = not get_tree().paused
					_cursor(get_window().has_focus())
					modulate.a = 1.0
			KEY_F10: close_requested.emit()
		queue_redraw()
	get_viewport().set_input_as_handled()


func show_key(code: int, chord: bool) -> void:
	_key = code
	_chord = chord
	_age = 0.0
	queue_redraw()


func _position_on_screen() -> Vector2:
	var d = view.director
	var edge := (size.x-1920.0)*0.5
	if view.frontend.menu=="records":
		return Vector2(size.x-320,4)
	if d.inspecting!="":
		return Vector2(368,4)
	if view.frontend.menu!="" or d.menu_group=="rewind" or d.result_visible:
		return Vector2(24,12)
	if d.castle_page=="arena":
		return Vector2(edge+564,15)
	if d.castle_page!="":
		return Vector2(edge+928,size.y-77)
	if d.gaining:
		return Vector2(24,12)
	if d.field_active() and d.selected!="" and d.destination<0:
		var label := "第 %d 回合     ·     %s" % [d.game.s.turn,d.game.objective()]
		if d._objective_bounds(label).position.x<608:
			return Vector2(402,80)
	return Vector2(402,10)


func _process(delta: float) -> void:
	if get_tree().paused:
		return
	if _age<1.6:
		_age += delta
		modulate.a = 1.0-smoothstep(0.82,1.52,_age)
		queue_redraw()
		_origin = _position_on_screen()


func _label(text: String, p: Vector2, width: float, points: int, tint: Color) -> void:
	draw_string(view.director._body,p,text,HORIZONTAL_ALIGNMENT_CENTER,width,points,tint)


func _draw() -> void:
	if get_tree().paused:
		var status := "已暂停    F8 继续    F10 退出" if stopped=="" else stopped+"    F10 退出"
		var w := minf(size.x-40,view.director._body.get_string_size(status,HORIZONTAL_ALIGNMENT_LEFT,-1,26).x+62)
		var o := Vector2((size.x-w)*0.5,20)
		draw_style_box(_frame,Rect2(o,Vector2(w,64)))
		_label(status,o+Vector2(12,42),w-24,26,GOLD)
		return
	if not enabled or _age>=1.52:
		return
	var d = view.director
	if d.castle_page!="" and d.castle_page!="arena" and d.castle_message!="" and d.inspecting=="":
		return
	var p := _origin.round()
	var pulse := 1.0-smoothstep(0.045,0.20,_age)
	var light := 1.0-smoothstep(0.18,0.6,_age)
	draw_style_box(_frame,Rect2(p,EXTENT))
	var left := p+Vector2(36,36)
	var right := p+Vector2(154,36)
	if DIR.has(_key):
		draw_circle(left,27+2*pulse,Color(MINT,0.11+0.18*pulse),true,-1,true)
	Xbox._icon(self,DIR.get(_key,"Pad") if light>0 else "Pad",left,21+pulse if DIR.has(_key) else 21,0.98 if DIR.has(_key) else 0.53)
	for key: int in FACE:
		var at: Vector2 = right+AXIS[key]*17.5
		var active := _key==key
		if active:
			draw_circle(at,14+pulse*2,Color(Xbox.FACE[FACE[key]],0.13+0.25*pulse),true,-1,true)
		Xbox._icon(self,FACE[key],at,12.0+1.3*pulse if active else 9.7,1.0 if active else 0.46)
	draw_string(ThemeDB.fallback_font,p+Vector2(65,31), "AI",HORIZONTAL_ALIGNMENT_CENTER,60,20,GOLD)
	var center := p+Vector2(95,48)
	if _chord:
		Xbox._icon(self,"View",center,11,1.0)
	elif TOP.has(_key):
		Xbox._icon(self,TOP[_key],center,13,1.0)
	else:
		for i in 3:
			draw_circle(center+Vector2((i-1)*10,0),2.5,Color(MINT,0.3+0.7*clampf(1.0-absf(_age*12-i),0.0,1.0)),true,-1,true)
