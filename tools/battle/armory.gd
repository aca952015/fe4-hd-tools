extends RefCounted
## Read-only equipment study. It never equips a campaign unit. Use the
## production actor, prelude, spell and shield clocks, including mirror mode.

const Actors = preload("res://src/campaign/battle_actors.gd")
const Windup = preload("res://src/campaign/battle_windup.gd")
const Hud = preload("res://src/campaign/battle_hud.gd")
const Motion = Actors.Motion
const Weapons = Actors.Figures.Weapons
const FAMILY := ["剑","枪","斧","弓","杖","火","雷","风","光","暗"]
const INFANTRY := {"actor":69,"job":"job_26","sex":"M","item":40,"team":1}
const IDLE := 24
const ACCENT := Color("8be4df")
var catalogue := preload("res://tools/battle/weapon_catalog.gd").new()
var order := []
var groups := []
var item := 21
var active := false
var mirrored := false
var playing := true
var block := true
var critical := 0
var zero := false
var cue := {}
var can_block := false
var clip := {}
var beats := []
var cursor := 0.0
var begin := 0
var length := 0
var total := 0
var description := ""


func _catalogue() -> void:
	if not order.is_empty() or not Weapons.load_bank():
		return
	for family in FAMILY.size():
		groups.append(order.size())
		for key: String in Weapons._catalog:
			if Weapons._catalog[key].family==family:
				order.append(int(key))


func select(id: int) -> bool:
	_catalogue()
	var design := Weapons.pattern(id)
	if design.is_empty():
		return false
	var family := int(design.family)
	var staff := family==4
	var tome := family>=5
	var siege := id in [58,59,60,61]
	var reach := 4 if siege else (2 if tome or family==3 or id in [31,45] else 1)
	# A broken item has no attack of its own. Mount it on a family
	# stance without granting it a usable command, a hit or a spell.
	var pose_item: int = [0,28,40,49,88,62,62,62,62,62][family] if design.broken else id
	var role: Array = [[1,6],[1,6],[14,3],[7,2],[12,56]][family] if family<5 else [8,59]
	if siege:
		role = [0,67+id-58]
	elif tome and id!=62:
		# Only the book and its raised-palm motion are shown, so all
		# schools can be inspected in the small offline viewer.
		pose_item = 62
	var actor := {"actor":role[0],"job":"job_%02x" % role[1],"item":pose_item,
		"team":0,"sex":"F" if staff else "M"}
	var sides := [actor,INFANTRY] if mirrored else [INFANTRY,actor]
	var pose_only: bool = design.broken or staff or tome and id!=62
	var mode := 0 if pose_only or siege else critical
	var mark: String = "S" if staff else ["A","B","D"][mode]
	var sample := Motion.plan(sides,int(not mirrored),reach,mark,true,false,mark,mirrored)
	if sample.is_empty():
		return false
	catalogue.focus = -1
	item = id
	clip = sample
	var model: Dictionary = clip.models[clip.active]
	model.item = item
	can_block = not pose_only and not siege
	var shield := can_block and block
	var damage := 0 if can_block and (block or zero) else (3 if mode==0 else 15)
	cue = {"item":item,"weapon":design.name,"reaction":"pavise" if shield else "",
		"hit":not pose_only,"damage":damage,"critical":mode>0}
	if not staff:
		Motion.finish(clip,mode==2)
		Motion.react(clip,damage,shield)
		Actors.Fx.Impact.reserve(clip,damage,shield)
	if pose_only:
		clip.spell_plane = {}
	beats = Windup.battle_stages(cue,true)
	if staff and id==98:
		beats = [Windup.staff_seal(design.name)]
	begin = IDLE+roundi(Motion.RATE*Windup.duration(beats))
	length = Motion.play_ticks(clip)
	description = "大盾  ·  伤害 0" if shield else "攻击  ·  %d 格" % reach
	if mode>0:
		description = "必杀击败" if mode==2 else "必杀"
	elif can_block and zero:
		description = "扩展模式  ·  伤害 0"
	if pose_only:
		description = "破损展示" if design.broken else ("举杖动作" if staff else "施法起手")
		length = 1 if design.broken and not tome else clip.release+42
	total = begin+length+IDLE
	cursor = 0.0
	active = true
	return true


func advance(seconds: float, speed: int) -> void:
	if playing and catalogue.focus<0:
		cursor = Motion.advance_cursor(cursor,seconds*Motion.RATE*speed,total)


func command(code: Key) -> void:
	if catalogue.focus>=0:
		catalogue.command(self,code)
		return
	var index := order.find(item)
	var family := int(Weapons.pattern(item).family)
	match code:
		KEY_I, KEY_ESCAPE, KEY_V: active = false
		KEY_L: catalogue.focus = index
		KEY_SPACE: playing = not playing
		KEY_UP, KEY_DOWN: select(order[posmod(index+(-1 if code==KEY_UP else 1),order.size())])
		KEY_TAB, KEY_PAGEDOWN, KEY_PAGEUP:
			select(order[groups[posmod(family+(-1 if code==KEY_PAGEUP else 1),groups.size())]])
		KEY_M:
			var saved := cursor
			mirrored = not mirrored
			select(item)
			cursor = saved
		KEY_D, KEY_N, KEY_K:
			if can_block:
				block = code==KEY_D and not block
				zero = code==KEY_N and not zero
				critical = (critical+1)%3 if code==KEY_K else 0
				select(item)
		KEY_HOME, KEY_END, KEY_LEFT, KEY_RIGHT:
			playing = false
			var step := -1 if code==KEY_LEFT else 1
			cursor = clampi(floori(cursor)+step,0,total-1)
			if code==KEY_HOME or code==KEY_END:
				cursor = 0 if code==KEY_HOME else total-1


func _button(ui, x: float, title: String, key: Key, highlight := false) -> void:
	var box := Rect2(x,ui.size.y-104,224,61)
	ui._slab(box,Color("123749") if highlight else Color("0b1c2b"),ACCENT if highlight else ui.GILT,9)
	ui._label(box.position+Vector2(0,41),title,26,ACCENT if highlight else ui.PAPER,224,ui.CENTER,true)
	ui.buttons.append([box,key])


func draw(ui) -> void:
	if catalogue.focus>=0:
		ui.art.backdrop(ui,"grove",Vector2(0.50,0.64),1.09)
		catalogue.draw(ui,self)
		return
	var design := Weapons.pattern(item)
	var now := floori(cursor)
	var tick := clampi(now-begin,0,length-1)
	var prelude := Windup.sample(beats,(now-IDLE+0.0001)/Motion.RATE) if now<begin else {}
	var guard := Actors.Signals.guard(clip,tick) if can_block and block and now>=begin else {}
	var scale := Actors.pixel_size(ui,7)
	var mid := Vector2(ui.size.x*0.5,ui.size.y-355)
	if clip.support or not can_block and clip.distance<3:
		ui.art.backdrop(ui,"grove" if design.family>=4 else "uplands",Vector2(0.50,0.64),1.09)
	else:
		var terrain := 4 if design.family>=4 else 3
		ui.scene.terrain.ranged(ui,[{"terrain":terrain},{"terrain":terrain}],clip,tick,Vector2.ZERO,cursor/Motion.RATE,false)
	var tone := Motion.screen_tone(clip,tick,cue.damage)
	var scatter := 0
	if clip.has("collapse") and tick>=clip.collapse:
		tone = 0
		scatter = Actors.Scatter.side(INFANTRY,1-clip.active)*(tick-clip.collapse)
	if now>=begin and cue.critical:
		prelude = Windup.activation(cue,tick,clip.contact)
	var places := Actors.draw(ui,clip,tick,mid,scale,tone,1,prelude,guard,scatter,false,{},true)
	if now>=begin:
		Actors.Fx.Impact.draw(ui,Actors._equipped,clip,tick,places,scale,cue)
	ui.buttons.clear()
	ui._ink(Rect2(0,0,ui.size.x,144),ui.NIGHT)
	ui._label(Vector2(72,56),"武器试演    /    %s    %03d" % [FAMILY[design.family],item],25,ACCENT,435)
	ui._label(Vector2(72,109),design.name,42,ui.PAPER,460,ui.LEFT,true)
	var beat := guard if prelude.is_empty() else prelude
	if beat.is_empty():
		ui._center(88,description,35,ui.GOLD,true)
	else:
		Actors.Fx.invocation(ui,beat,Vector2(mid.x,72))
	catalogue._arrow(ui,Rect2(ui.size.x-422,44,172,57),"图鉴    L",KEY_L)
	ui._sound_button()
	Hud.speed_button(ui,ui.battle_speed)
	ui.buttons.append([Hud.speed_rect(ui),KEY_X])
	var rail: float = ui.size.y-147.0
	ui._ink(Rect2(0,rail-67,ui.size.x,214),ui.NIGHT)
	ui._label(Vector2(72,rail-20),"武器   %03d / %03d" % [order.find(item)+1,order.size()],25,ui.GOLD)
	ui._center(rail-20,"←   逐帧   →",24,ui.PAPER)
	ui._digits(Vector2(ui.size.x-362,rail-20),"%03d / %03d" % [now,total-1],28,ui.PAPER,290,ui.RIGHT)
	ui.draw_rect(Rect2(72,rail,ui.size.x-144,4),Color("304a56"))
	ui.draw_rect(Rect2(72,rail,(ui.size.x-144)*now/(total-1),4),ACCENT)
	_button(ui,72,"上一件   ↑",KEY_UP)
	_button(ui,330,"下一件   ↓",KEY_DOWN)
	_button(ui,588,"分类   Tab",KEY_TAB)
	if can_block:
		var crit_title: String = ["必杀   K","必杀中   K","必杀击败   K"][critical]
		catalogue._arrow(ui,Rect2(595,rail-62,176,51),crit_title,KEY_K)
		catalogue._arrow(ui,Rect2(1149,rail-62,176,51),"无伤   N",KEY_N)
		_button(ui,846,"大盾   %s   D" % ("开" if block else "关"),KEY_D,block)
	else:
		_button(ui,846,"回到起手",KEY_HOME)
	_button(ui,1104,"镜像   M",KEY_M,mirrored)
	_button(ui,1362,"暂停   空格" if playing else "播放   空格",KEY_SPACE,not playing)
	_button(ui,1620,"返回   I",KEY_I)
