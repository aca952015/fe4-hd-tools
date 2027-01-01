extends "res://tools/ai_pad/navigation.gd"
## Player-side state machine. The game, including the arena's automatic
## exchanges and all level-up decisions, remains the sole writer of state.

const Route = preload("res://tools/ai_pad/route.gd")
var route: Route
var chapter := 0
var step := 0
var seen := 0
var undos := 0
var rewinds := 0
var presses := 0
var levels := 0
var arena_wait := 0.0
var arena_wins := 0
var arena_gold := 0
var arena_losses := 0
var arena_yields := 0
var _wins := {}
var _payout := 0
var rerolls := 0
var inspected := 0
var acted := 0
var withdrawn := 0
var finished := false
var trace := false
var _loading := false
var _step_presses := 0


func setup(scene, data: Route) -> void:
	view = scene
	d = scene.director
	g = d.game
	route = data
	chapter = route.first
	_loading = chapter>0


func diagnostics() -> String:
	return str([route.entry.id,step+1,route.timeline[step] if step<route.timeline.size() else "end",
		g.s.turn,g.s.record.size(),view.frontend.menu,view.cursor.cell,d.hover,d.terrain_cell,
		d.selected,d.destination,d.castle_page,d.castle_uid,d.castle_index,d.castle_line,d.arena_state,
		d.inspecting,d.menu_group,d.prompt,d.busy,d.toast,d.castle_message])


func _frontend(h) -> int:
	if h.modal!="":
		if h.modal!="load" or not _loading:
			return fail("遇到未计划的确认框 "+h.modal)
		return tap(LEFT if h.confirm_cancel else A,0.64)
	if h.book.loading:
		return WAIT
	match h.menu:
		"opening":
			return tap(A,0.92)
		"title":
			return pick(h.cursor,h.titles.find("continue" if _loading else "new"),false,0.68)
		"mode":
			var modes: Array = g.MODES.keys()
			return pick(modes.find(h.new_mode),modes.find(g.EXTENDED),false,0.66)
		"series":
			if h.new_mode!=g.EXTENDED or h.series_used[h.new_series-1]:
				return fail("仅允许在独立空槽开始扩展模式")
			return tap(A,0.68)
		"records":
			if not _loading or h.book.slots.is_empty() or h.book.slots[0].text!=route.previous_save:
				return fail("未找到正确的上章记录")
			return pick(h.record,0,false,0.58)
	return fail("未预期的标题页面 "+h.menu)


func _next() -> void:
	step += 1
	_step_presses = 0
	if trace or step%100==0:
		print("PAD_STEP ",route.entry.id," ",step,"/",route.timeline.size()," T",g.s.turn," ",presses," taps")


func _checkpoint_matches() -> bool:
	var expected: Array = route.checks[step]
	if [g.s.turn,g.s.record.size(),g.s.seed]!=expected:
		fail("回合、指令数或随机状态不符，期望 "+str(expected)+" 当前 "+str([g.s.turn,g.s.record.size(),g.s.seed]))
		return false
	return true


func _sync_action() -> void:
	if step>=route.timeline.size():
		return
	var line: Array = route.timeline[step]
	var count: int = g.s.record.size()
	var before: int = route.checks[step][1]
	if count==before:
		return
	if line[0]=="undo" and count==before-line[1]:
		undos += 1
		rewinds += 1
		withdrawn += line[1]
		_next()
		return
	if line[0]!="act" or count!=before+1:
		fail("指令数发生意外变化")
		return
	var actual: Array = g.s.record.back()
	if actual.slice(0,5)!=line[1].slice(0,5):
		fail("执行内容与路线不符 "+str(actual))
		return
	if g.has_level_offers():
		return
	if actual!=line[1]:
		fail("升级选择与路线不符 "+str(actual))
		return
	if actual[2]=="yield":
		arena_yields += 1
	acted += 1
	_next()


func _level() -> int:
	var gain: Dictionary = d.announcement
	if gain.display!="level" or d.growth_time<d.growth_duration or d._spin!=0:
		return WAIT
	if step>=route.timeline.size() or route.timeline[step][0]!="act" or not g.has_level_offers():
		return fail("没有对应的升级操作")
	var order: Array = route.timeline[step][1]
	var plan: Array = order[5] if order.size()>5 else []
	var draw = plan[gain.index] if gain.index<plan.size() else 0
	var wanted: int = draw[0] if draw is Array else draw
	var choice: int = draw[1] if draw is Array else wanted
	if wanted>2 or choice<0 or choice>wanted or gain.rerolls>wanted:
		return fail("重骰超出规则")
	if gain.rerolls<wanted:
		if d._reveals.size()>=4:
			return fail("当前已有至少四项成长，拒绝继续重骰")
		if not g.can_reroll(gain):
			return fail("当前无法重骰")
		if d.reroll_prompt:
			if d.confirm_cancel:
				return tap(LEFT)
			rerolls += 1
			return tap(A,0.4)
		return tap(X,0.56)
	if d.reroll_prompt:
		return fail("意外的重骰提示")
	if d.growth_choice!=choice:
		return tap(LEFT if choice<d.growth_choice else RIGHT,0.65)
	levels += 1
	return tap(A,0.36)


func _arena() -> int:
	var q: Array = []
	if step<route.timeline.size() and route.timeline[step][0]=="act":
		q = route.timeline[step][1]
	var another: bool = not q.is_empty() and q[2]=="duel" and q[0]==d.castle_uid
	var same: bool = another and q[4]==d.arena_bout.player.attack.slot
	if d.arena_state=="play":
		# The arena chains identical weapons itself. Interrupt an exchange
		# with B only when the next one needs a different weapon or a yield.
		if d.arena_bout.outcome=="continue" and not same:
			# Let the spectator see the strikes before pressing B. Leave a
			# short margin before the automatic start of the next exchange.
			var left: float = d.Fighters.duration(d.arena_bout)-d.arena_time
			if left>0.28:
				arena_wait = left-0.20
				return WAIT
			return tap(B,0.35)
		return WAIT
	var action := "gear" if another else "leave"
	if d.arena_state=="pause":
		action = ("resume" if same else "gear") if another else "yield"
	var choices: Array = d._arena_choices()
	var target := choices.find_custom(func(r):return r[0]==action)
	if target==d.arena_cursor and d.arena_state=="result":
		var bout: Dictionary = d.arena_bout
		if bout.outcome=="win":
			if bout.level!=_wins.get(bout.uid,0)+1 or bout.income!=bout.purse:
				return fail("竞技场胜次或实收赏金不符 "+bout.uid)
			_wins[bout.uid] = bout.level
			_payout += bout.income
			arena_wins += 1
			arena_gold += bout.income
		elif bout.outcome=="loss":
			arena_losses += 1
	return pick(d.arena_cursor,target,false,0.42)


func _inspect(uid: String) -> int:
	if d.inspecting=="":
		return inspect_unit(uid)
	if d.inspecting!="unit" or seen>=route.inspections.size():
		return fail("人物情报页面不符")
	var u: Dictionary = d.inspected
	var check: Dictionary = route.inspections[seen]
	if u.get("id")!=uid or uid!=check.id or u.hp!=check.h or u.stats!=check.stats or u.gold!=check.g or u.level!=check.l:
		return fail("情报页角色或属性不符 "+str(u.get("id")))
	seen += 1
	inspected += 1
	_next()
	return tap(B,0.29)


func _finish_chapter() -> int:
	if not d.result_visible or g.s.status!="won" or g.s.turn!=route.entry.turns or g.s.record!=route.orders:
		return fail("章末胜利、回合或指令核验失败")
	if seen!=route.entry.inspections or undos!=route.entry.rewinds:
		return fail("属性或悔棋次数不符")
	if not _wins.values().all(func(n):return n==7) or _wins.size()*7!=route.entry.arena_wins or _payout!=route.entry.arena_gold:
		return fail("本章竞技场七胜或赏金核验失败")
	var sha: String = g.serialize().sha256_text()
	if sha!=route.entry.save_sha256:
		return fail("章末存档与预期不符 "+sha)
	print("PAD_OK ",route.entry.id," T",g.s.turn," actions=",g.s.record.size()," inspect=",seen," undo=",undos,
		" arena=",_wins.size()*7," gold=",_payout," save=",sha)
	if chapter==route.last:
		finished = true
		return WAIT
	chapter += 1
	if not route.chapter(chapter):
		return fail(route.error)
	_loading = true
	step = 0
	seen = 0
	undos = 0
	_wins.clear()
	_payout = 0
	_step_presses = 0
	return WAIT


func _cross_chapter() -> int:
	if d.busy:
		return WAIT
	if not d.result_visible or g.s.status!="won" or g.serialize().sha256_text()!=route.chapters[chapter-1].save_sha256:
		return fail("上一章结算页不符")
	var action := "enter_gaiden" if route.entry.id.begins_with("g") else "next_chapter"
	var target: int = d._result_actions().find_custom(func(row):return row[1]==action)
	if d.result_cursor==target:
		_loading = false
	return pick(d.result_cursor,target,false,0.58)


func _gesture() -> int:
	if view.frontend.menu!="":
		return _frontend(view.frontend)
	if g.s.mode!="extended" or g.s.extended_version!=3:
		return fail("当前战役不是扩展模式 v3")
	if _loading:
		return _cross_chapter()
	_sync_action()
	if error!="":
		return WAIT
	if d.gaining:
		return _level()
	if d.arena_state!="":
		return _arena()
	if d.busy:
		return WAIT
	if d._save_warning!="":
		return fail(d._save_warning)
	if step==route.timeline.size():
		return _finish_chapter()
	if not _checkpoint_matches():
		return WAIT
	var line: Array = route.timeline[step]
	if d.prompt!="":
		if (d.prompt=="rewind" and line[0]=="undo" and d.sub_cursor+1==line[1]) or (
				d.prompt=="end" and line[0]=="act" and line[1][2]=="end"):
			return tap(LEFT if d.confirm_cancel else A,0.4)
		return fail("意外的确认请求 "+d.prompt)
	match line[0]:
		"inspect":
			return _inspect(line[1])
		"undo":
			return undo(line[1])
		"act":
			if d.menu_open or d.inspecting!="" or d.result_visible or d.help_visible:
				return fail("有未关闭的页面")
			if d.castle_page!="":
				return city(line[1])
			return field(line[1])
	return fail("未知的路线步骤")


func next() -> int:
	delay = 0.0
	arena_wait = 0.0
	if next_cell.x>=0:
		if view.cursor.cell!=next_cell:
			return fail("十字键移动不符，预期 "+str(next_cell)+" 实际 "+str(view.cursor.cell))
		next_cell = Vector2i(-1,-1)
	if view.target_step!=0 and d.field_active():
		return fail("镜头方位发生变化")
	var key := _gesture()
	if key!=WAIT:
		presses += 1
		_step_presses += 1
		if _step_presses>175:
			return fail("页面未响应，停止按键")
	return key
