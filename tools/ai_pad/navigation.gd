extends RefCounted
## Read the scene, choose one physical gesture, then observe it again.
## No cursor placement, menu mutation, game commands or button macros.

const UP := JOY_BUTTON_DPAD_UP
const DOWN := JOY_BUTTON_DPAD_DOWN
const LEFT := JOY_BUTTON_DPAD_LEFT
const RIGHT := JOY_BUTTON_DPAD_RIGHT
const A := JOY_BUTTON_A
const B := JOY_BUTTON_B
const X := JOY_BUTTON_X
const LB := JOY_BUTTON_LEFT_SHOULDER
const RB := JOY_BUTTON_RIGHT_SHOULDER
const VIEW := JOY_BUTTON_BACK
const Profile := preload("res://src/campaign/control_profile.gd")
const CHORD := 200
const HOME := CHORD+B
const END := CHORD+A
const WAIT := -1
const FACILITY := {"sell":"pawn","buy":"pawn","repair":"repair","purchase":"shop",
	"deposit":"storage","take":"storage","duel":"arena","yield":"arena"}

var view
var d
var g
var error := ""
var delay := 0.0
var tiles := 0
var path_tiles := 0
var forecasts := 0
var next_cell := Vector2i(-1,-1)


func fail(message: String) -> int:
	if error.is_empty():
		error = message
	return WAIT


func tap(key: int, seconds := 0.21) -> int:
	delay = seconds
	return key


func pick(at: int, target: int, horizontal := false, after := 0.32) -> int:
	if target<0:
		return fail("目标选项不可用")
	if at==target:
		return tap(A,after)
	if horizontal:
		return tap(LEFT if at>target else RIGHT,0.155)
	return tap(UP if at>target else DOWN,0.155)


func move_tile(pos: int, select_unit: bool) -> int:
	var here: Vector2i = view.cursor.cell
	var delta: Vector2i = g.xy(pos)-here
	if delta==Vector2i.ZERO:
		if select_unit and view.cursor.targeted:
			return tap(A,0.32)
		if not select_unit and d.hover==pos:
			return tap(X,2.35)
		# A camera focus is not a movable cursor. Target this same tile by
		# moving away and back, exactly like a player would.
		delta = Vector2i.LEFT if here.x>0 else Vector2i.RIGHT
	var axis := Vector2i(signi(delta.x),0) if delta.x!=0 else Vector2i(0,signi(delta.y))
	next_cell = here+axis
	tiles += 1
	if d.selected!="":
		path_tiles += 1
	if axis.x:
		return tap(LEFT if axis.x<0 else RIGHT,0.115)
	return tap(UP if axis.y<0 else DOWN,0.115)


func landing(u: Dictionary, pos: int) -> int:
	if not d.costs.has(pos):
		return fail("移动范围内没有目标格 "+str(pos))
	var here: Vector2i = view.cursor.cell
	if here==g.xy(pos) and (view.cursor.targeted or u.pos==pos):
		return tap(A,0.38)
	# Follow the same passable path as the game's moving preview. For a
	# sortie the gate, rather than the keep, is the first visible tile.
	var route: Array = g.route(u.pos,pos,d._via)
	var at := route.find(g.index(here.x,here.y))
	if at>=0 and at+1<route.size():
		return move_tile(route[at+1],true)
	return move_tile(pos,true)


func orders(q: Array) -> int:
	var row := q.slice(2,5)
	if d.guard_menu==null and d.destination!=q[1]:
		return fail("落点与路线不符 "+str(d.destination))
	var options: Array = d.choices
	if d.guard_menu:
		if d.guard_menu.posting and q[2]=="guard":
			row = ["wait","",-1]
		elif q[1]!=d.guard_menu.site.pos and not d.aiming():
			row = ["sortie","",-1]
	if d.aiming():
		var wanted := options.find(["aim_at",q[3],-1])
		if wanted<0:
			return fail("找不到攻击目标 "+q[3])
		if d.choice==wanted:
			return tap(A,0.62)
		return tap(LB if d.choice>wanted else RB,0.29)
	if q[2] in ["attack","assault"] and not options.has(row) and row[0]!="sortie":
		row = ["post_"+q[2] if d.guard_menu else "aim","",-1]
	if row[0]=="equip" or (row[0]=="wait" and row[2]>=0):
		row = ["equip","",q[4]] if not d._weapon_parent.is_empty() else ["weapons","",-1]
	var index := options.find(row)
	if index<0:
		return fail("当前行动列表没有 "+str(row)+"   "+str(options))
	if d._previewing_attack() and d.choice==index:
		forecasts += 1
	return pick(d.choice,index,false,0.46)


func field(q: Array) -> int:
	if q[2]=="end":
		return tap(END,0.52)
	var u: Dictionary = g.s.units.get(q[0],{})
	if u.is_empty() or not g.available(q[0]):
		return fail("角色当前不能行动 "+q[0])
	if d.selected!="" and d.selected!=q[0]:
		return tap(B)
	if not d.choices.is_empty():
		return orders(q)
	if d.selected==q[0]:
		return landing(u,q[1])
	if u.has("inside"):
		return tap(HOME,0.42)
	return move_tile(u.pos,true)


func seat(uid: String) -> int:
	if not uid in d._places.values():
		return fail("大厅没有该角色 "+uid)
	var here: int = d.castle_place
	var target: int = d._places.find_key(uid)
	var width: int = g.castles.layout.seats.columns
	if here%width!=target%width:
		return tap(LEFT if here%width>target%width else RIGHT,0.155)
	return tap(UP if here>target else DOWN,0.155)


func city(q: Array) -> int:
	var page: String = d.castle_page
	var uid: String = q[0]
	var verb: String = q[2]
	var at: int = d.castle_index
	if d.castle_line!="":
		return tap(A,0.4)
	if not d.castle_confirm.is_empty():
		if d.castle_confirm.row!=q.slice(0,5):
			return fail("城内确认内容不符 "+str(d.castle_confirm.row))
		return tap(LEFT if d.confirm_cancel else A,0.44)
	if verb=="end":
		return tap(END,0.5)
	var inside: bool = g.s.units[uid].has("inside")
	if not g.s.has("visit") and not inside:
		return tap(HOME,0.32)
	if d.castle_uid!=uid:
		return seat(uid) if page=="hall" else tap(B)
	if page=="hall":
		if verb=="equip":
			return tap(Profile.LT,0.42)
		if verb=="stay":
			return tap(Profile.RT,0.42)
		return tap(A)
	var site: String = FACILITY.get(verb,"")
	var items: Array = d._castle_items()
	if page=="commands":
		var cmd := "sortie"
		if site!="":
			cmd = "town"
		elif verb in ["equip","stay"]:
			return tap(B)
		elif verb in ["promote","staff","dance","give","guard"]:
			cmd = verb
		if d._castle_block(cmd)!="":
			return fail(cmd+"  "+d._castle_block(cmd))
		return pick(at,items.find(cmd),true)
	if page=="town":
		if site=="":
			return tap(B,0.38)
		return pick(at,items.find(site),true)
	if page=="arena":
		if verb!="duel":
			return tap(B)
		return pick(at,items.find_custom(func(item):return item.player.slot==q[4]),false,0.48)
	if d.TRADE_TABS.has(page):
		if site!=page:
			return tap(B)
		var tab: int = d.TRADE_TABS[page].find(verb)
		if d.castle_counter:
			return pick(d.castle_tab,tab,true)
		if d.castle_tab!=tab:
			return tap(B)
		var index := items.find_custom(func(item):return item.pid==q[4])
		if index>=0 and items[index].issue!="":
			return fail(items[index].issue)
		return pick(at,index)
	if page=="staff":
		return pick(at,items.find(q[4]))
	if page in ["patient","give","equip","revive"]:
		return pick(at,items.find(q.slice(2,5)))
	return fail("未识别的城内页面 "+page)


func inspect_unit(uid: String) -> int:
	var u: Dictionary = g.s.units.get(uid,{})
	if u.is_empty() or not u.active:
		return fail("无法查看该角色 "+uid)
	if d.castle_page!="":
		if d.castle_line!="":
			return tap(A)
		if not u.has("inside") and not g.s.has("visit"):
			return tap(HOME)
		if d.castle_uid!=uid:
			return seat(uid) if d.castle_page=="hall" else tap(B)
		return tap(X,2.35)
	if d.selected!="" or d.terrain_cell>=0:
		return tap(B)
	if u.has("inside"):
		return tap(HOME,0.4)
	return move_tile(u.pos,false)


func undo(distance: int) -> int:
	if d.castle_page!="":
		return tap(HOME)
	if d.menu_group=="rewind":
		if distance<1 or distance>d._rewind_rows.size():
			return fail("悔棋步数超出可选范围")
		return pick(d.sub_cursor,distance-1,false,0.65)
	if d.menu_open:
		if not d._row_enabled("rewind"):
			return fail("当前不能悔棋")
		return pick(d.menu_cursor,d._menu_rows().find_custom(func(row):return row[2]=="rewind"),false,0.63)
	return tap(B,0.4)
