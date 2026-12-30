extends RefCounted
## Chapter 1 proceeds from a real chapter boundary. Evaluate combinations
## of movement, recruitment, attacks, healing and castle captures.
const LORD := 1
var session
var rng = RandomNumberGenerator.new()
var danger = {}
var target: int
var castle: int
var branch: int
var caution: int
var progress_weight: int
var cover_weight: int
var spacing_weight: int


func play(game, number: int, depth: int) -> bool:
	session = game
	# Preserve the strategy stream from the initial balance study.
	rng.seed = number * 195715 + 87
	caution = rng.randi_range(60, 160)
	progress_weight = rng.randi_range(10, 20)
	cover_weight = rng.randi_range(1, 6)
	spacing_weight = rng.randi_range(7, 16)
	var anchor = null
	for u in party():
		if u.actor == 4 and u.has("inside"):
			anchor = u.id
			if not session.dispatch([u.id, u.pos, "guard", "", -1]):
				return false
		elif not prepare(u):
			return false
	while session.s.turn <= 52 and session.s.status == "playing":
		var t = session.s.turn
		var dest = session.story_targets()
		if dest.is_empty():
			return false
		castle = dest[0]
		target = session.s.sites[castle].gate
		get_danger()
		var stable = session.s
		var saved = session.occupancy
		var initial_ground = session.ground.duplicate()
		var best = -1e12
		var final = stable
		var final_occ = saved
		var final_ground = initial_ground
		for attempt in range(depth):
			session.s = session._copy_action_state(stable)
			session._fields.clear()
			session._dirty = false
			session.occupancy = saved.duplicate()
			session.ground = initial_ground.duplicate()
			var members = party()
			branch = attempt
			caution = rng.randi_range(20, 90) if attempt % 2 == 0 else rng.randi_range(90, 250)
			progress_weight = rng.randi_range(9, 23)
			cover_weight = rng.randi_range(2, 8)
			spacing_weight = rng.randi_range(5, 17)
			if not play_turn(members, t, anchor):
				return false
			var score = score_turn()
			if score > best:
				final = session.s
				final_occ = session.occupancy
				final_ground = session.ground
				best = score
			if session.s.status == "won":
				break
		session.s = final
		session.occupancy = final_occ
		session.ground = final_ground
		session._fields.clear()
	return true


func score_turn():
	if session.s.status == "won":
		return 1e10 + party().size() * 1000
	if session.s.status == "lost":
		return -1e10
	var team = party()
	var value = (
		session.s.conquered.size() * 5000
		+ session.s.kills * 340
		+ session.s.get("rescued", 0) * 600
		+ team.size() * 12500
	)
	for u in team:
		var dist = session.distances(u, [target])[u.pos]
		if session.keep_at.has(u.pos):
			dist = session.distances(u, [target])[session.approach(u.pos)]
		if dist >= session.INF_COST:
			dist = session.distance(u.pos, target) * 5
		value += (
			u.level * 30 + u.hp * (35 if u.actor == LORD else 11) - dist * (12.0 if u.actor == LORD else 1.8)
		)
		if u.hp < 10:
			value -= 180
		if u.actor == LORD:
			value += min(u.hp, 23) * 60
			value -= danger.get(u.pos, 0) * 100
	var general = session.unit_at(session.s.sites[castle].pos)
	if not general.is_empty() and general.team > 0:
		value -= general.hp * 18
	return value


func play_turn(members, t, anchor):
	var order = {}
	for u in members:
		order[u.actor] = (
			rng.randi_range(1, 40)
			+ ((40 if branch % 3 == 0 else -4) if u.actor == LORD else 0)
			+ (-45 if u.has("inside") else 0)
			+ (-15 if session.ready_hand(u) < 0 else 0)
			+ u.level
		)
		if u.has("inside") and session.actor_of(u).move >= 8:
			order[u.actor] += 8
	members.sort_custom(func(a, b): return order[a.actor] > order[b.actor])
	for j in members.size():
		var u = members[j]
		if u.id == anchor:
			continue
		if not session.available(u.id) or (j >= 14 and u.has("inside") and u.actor not in [LORD, 8, 17]):
			continue
		var row = choose(u)
		if row == []:
			continue
		if not session.dispatch(row):
			return false
		if session.s.has("visit"):
			for item in session.offers(u, "repair"):
				if item.issue == "":
					if not session.dispatch([u.id, u.pos, "repair", "", item.pid]):
						return false
			if not session.dispatch([u.id, u.pos, "leave_town", "", -1]):
				return false
		if session.s.canto != "":
			row = choose(u)
			if row.is_empty():
				row = [u.id, u.pos, "wait", "", -1]
			if not session.dispatch(row):
				return false
		if session.s.status != "playing" or session.s.turn != t:
			break
	if session.s.status == "playing" and session.s.turn == t:
		if not session.end_turn():
			return false
	return true


func get_danger():
	danger = {}
	for u in session.s.units.values():
		if not session.on_field(u) or not session.hostile(0, u.team):
			continue
		var w = session.ready_hand(u)
		if w < 0:
			continue
		var reach = session.max_reach(u)
		var cells = {}
		var steps = session.reachable(u) if not session.keep_at.has(u.pos) else {u.pos: 0}
		for at in steps:
			for k in session.adjacent[at]:
				cells[k] = true
				if reach > 1:
					for p in session.adjacent[k]:
						cells[p] = true
		for k in cells:
			danger[k] = danger.get(k, 0) + 1


func step_heal(u):
	var best = 99
	var medic = null
	for z in party():
		if not session.on_field(z) or z.actor == u.actor:
			continue
		if (
			range(z.gear.size()).any(func(i): return session.can_heal(z, i, 1))
			and session.distance(z.pos, u.pos) < best
		):
			medic = z
			best = session.distance(z.pos, u.pos)
	return medic


func goal(u):
	if u.actor == LORD:
		if u.hp < 16 and step_heal(u) != null:
			return step_heal(u).pos
		return target
	var boss = session.find_actor(LORD)
	if session.ready_hand(u) < 0 or session.s.sites[castle].team == 0:
		return session.approach(boss.pos)
	return target


func choose(u):
	var costs = session.reachable(u)
	if costs.is_empty():
		return []
	var dest = goal(u)
	var scores = session.distances(u, [dest])
	var lord_u = session.find_actor(LORD)
	var answer = []
	var maxval = -1e9
	var weight = clampf(33.0 / u.hp, 0.5, 4.0) * (0.4 if u.actor == LORD else 1.15)
	for p in costs:
		var travel = (
			min(scores[p], 10000) if scores[p] != session.INF_COST else 10000 + session.distance(dest, p) * 5
		)
		var base = -travel * progress_weight + session.data.terrain[session.terrain(p)].avoid * cover_weight
		if u.actor != LORD:
			base -= spacing_weight * session.distance(lord_u.pos, p) * 2
			if p == target:
				base -= 3000
		base -= danger.get(p, 0) * caution * weight
		base += rng.randi_range(0, 30)
		if p == session.s.sites[0].gate:
			base -= 2000
		if session.gate_at.has(p) and p != dest:
			base -= 150
		if p == u.pos and u.has("inside"):
			base -= 3000
		for choice in session.options(u, p):
			var val = base
			var other = session.s.units.get(choice[1], {})
			if choice[0].begins_with("warp_") or choice[0] == "recall":
				continue
			match choice[0]:
				"return_ring", "return_home", "guard":
					continue
				"town":
					if session.s.canto != "" or u.actor != LORD or u.gold <= 2000:
						continue
					if not u.gear.any(
						func(z): return session.data.items[str(z.item)].kind == 0 and z.left < 16
					):
						continue
					val += 15000
				"enter", "dance_field":
					continue
				"wait":
					if choice[2] != -1:
						continue
				"visit":
					val += 1200
				"rescue":
					val += 1400
				"talk":
					val += 45000
				"seize":
					val += 60000
				"heal":
					val += 480 + (other.stats.hp - other.hp) * 90 + (1600 if other.actor == LORD else 0)
				"attack", "assault":
					var f = session.forecast(u, other, p, choice[2], choice[0] == "assault")
					if f.first.hit < 2:
						continue
					var dmg = f.first.damage * f.first.count
					var risk = f.reply.get("damage", 0) * f.reply.get("count", 0)
					val += 40 + min(dmg, other.hp) * f.first.hit / 4
					if dmg >= other.hp:
						val += 520
					if session.keep_at.has(other.pos) or other.pos == target:
						val += 2000
					if other.actor < 64 and (not other.acted):
						val -= 50
					if (
						risk >= u.hp
						and f.reply.get("hit", 0) > 0
						and (dmg < other.hp or f.first.hit < 80)
						and branch % 4 != 2
					):
						continue
					if f.first.damage >= other.hp and f.first.hit >= 90:
						risk = 0
					val -= risk * f.reply.get("hit", 0) / 5 * weight
					if session.s.canto == "" and u.skills.has("canto"):
						val += costs[p] * -10
			if val > maxval:
				maxval = val
				answer = [u.id, p] + choice
	if answer.size() > 0 and answer[1] == u.pos and answer[2] == "wait" and session.s.canto == "":
		return []
	return answer


func party():
	return session.s.units.values().filter(func(u): return u.active and u.team == 0)


func prepare(u):
	if not u.has("inside"):
		return true
	if session.promotion_issue(u) == "":
		if not session.dispatch([u.id, u.pos, "promote", "", -1]):
			return false
	for item in session.offers(u, "repair"):
		if item.issue == "" and u.gold >= item.unit_cost:
			if not session.dispatch([u.id, u.pos, "repair", "", item.pid]):
				return false
	if session.ready_hand(u) < 0:
		for item in session.offers(u, "purchase"):
			if item.issue == "" and session.data.items[str(item.item)].kind == 0:
				if not session.dispatch([u.id, u.pos, "purchase", "", item.pid]):
					return false
				break
	if u.actor != LORD and u.level < 12:
		return true
	for count in 32:
		var w = session.ready_hand(u)
		if w < 0:
			break
		var duel = session.arena_match(u, w)
		if duel.is_empty():
			break
		if (
			not session.s.has("duel")
			and (
				u.hp <= duel.enemy.damage * duel.enemy.count + 5
				or duel.player.hit < 60
				or (
					u.hp * duel.player.damage * duel.player.count
					< 2 * duel.foe.hp * duel.enemy.damage * duel.enemy.count
				)
			)
		):
			break
		if not session.dispatch([u.id, u.pos, "duel", "", w]):
			return false
		if u.hp <= 4:
			break
	if session.s.has("duel"):
		if not session.dispatch([u.id, u.pos, "yield", "", -1]):
			return false
	for item in session.offers(u, "repair"):
		if item.issue == "" and u.gold >= item.unit_cost:
			if not session.dispatch([u.id, u.pos, "repair", "", item.pid]):
				return false
	if session.promotion_issue(u) == "":
		if not session.dispatch([u.id, u.pos, "promote", "", -1]):
			return false
	return true
