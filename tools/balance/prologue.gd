extends RefCounted
## Heuristic prologue player. Only the planner consumes this RNG.
## A simulation branch includes the enemy phase, so four alternatives
## measure a player with foresight, not the odds of a blind first attempt.
var game
var protect: String
var opening: int
var rng = RandomNumberGenerator.new()
# Arden holds the home castle. The other actors join as the story progresses.
var priority = [17, 1, 2, 3, 6, 10, 14, 5, 7]
# Preferred village indices by actor. Orders still go through the field controller.
var village = {2: [3], 14: [4, 6], 10: [5], 6: [7]}
var danger = {}
var caution = 60
var progress_weight = 14
var cover_weight = 5
var healing_weight = 90
var spacing_weight = 15
var talk = 500
var capture = 240
var noise = 10


func _restore(checkpoint):
	game.s = game._copy_action_state(checkpoint.state)
	game.occupancy = checkpoint.occupancy.duplicate()
	game.ground = checkpoint.ground.duplicate()
	game._fields.clear()
	game._dirty = false


func play(session, number: int, steps: int, safety: String, weapon: int) -> bool:
	game = session
	protect = safety
	opening = weapon
	rng.seed = number * 715 + 1721
	while game.s.turn <= 35 and game.s.status == "playing":
		var t = game.s.turn
		var saved = game._checkpoint()
		find_danger()
		var best = -INF
		var pick
		for k in range(steps):
			_restore(saved)
			caution = rng.randi_range(30, 225)
			progress_weight = rng.randi_range(7, 25)
			cover_weight = rng.randi_range(2, 13)
			healing_weight = rng.randi_range(40, 150)
			spacing_weight = rng.randi_range(4, 40)
			talk = rng.randi_range(250, 1300)
			capture = rng.randi_range(10, 100)
			noise = rng.randi_range(1, 60)
			for n in priority.size():
				var i = rng.randi_range(0, priority.size() - 1)
				var swap = priority[n]
				priority[n] = priority[i]
				priority[i] = swap
			if k % 2 == 0:
				priority.erase(17)
				priority.insert(0, 17)
			for a in priority:
				var u = game.find_actor(a)
				if u.is_empty() or not game.available(u.id) or not game.on_field(u):
					continue
				var cmd = choose(u)
				if not game.dispatch(cmd):
					return false
				if game.s.canto != "" and game.s.status == "playing":
					var next = choose(u)
					if not game.dispatch(next):
						return false
				if game.s.status != "playing" or game.s.turn != t:
					break
			if game.s.turn == t and game.s.status == "playing":
				if not game.end_turn():
					return false
			var q = grade()
			if q > best:
				best = q
				pick = game._checkpoint()
			if q > 1e8:
				break
		_restore(pick)
	return true


func grade():
	if game.s.status == "won":
		return 1e9 + game.s.ending.members.size() * 20000 + game.s.ending.villages * 1000
	if game.s.status == "lost":
		return -1e9
	var q = game.s.kills * 300 + game.s.sites.filter(func(u): return u.visitor != "").size() * 1300
	var target = game.s.sites[2 if game.flag(0) else 1]
	if game.flag(0):
		q += 6000
	if game.flag(19):
		q += 900
	for u in game.s.units.values():
		if u.team == 0 and u.active:
			q += 15000 + min(28, u.hp) * (19 if u.actor == 1 else 8) + u.level * 20 + u.xp / 5.0
			if u.hp < 12:
				q -= 150
			if u.actor == 1:
				var dis = game.distances(u, [target.gate])[u.pos]
				if dis > 1000:
					dis = game.distance(u.pos, target.gate) * 5
				q -= dis * 9
			elif u.actor != 4:
				q -= game.distance(u.pos, target.gate) * 4
		elif u.team == 1 and u.active:
			if u.actor == 64 or u.actor == 65:
				q -= u.hp * 19
			else:
				q -= u.hp * 1.8
	return q


func find_danger():
	danger.clear()
	for foe in game.s.units.values():
		if not game.on_field(foe) or foe.team != 1:
			continue
		var order = game._orders(foe)
		if order.mode in ["pillage", "wait"]:
			continue
		var set_ = {}
		var budget = game.reachable(foe) if not game.keep_at.has(foe.pos) else {foe.pos: 0}
		for prop in budget:
			var p = game.approach(prop)
			if game.slot_for(foe, 1) >= 0:
				for k in game.adjacent[p]:
					set_[k] = true
			if game.slot_for(foe, 2) >= 0:
				for k in game.adjacent[p]:
					for j in game.adjacent[k]:
						set_[j] = true
		for p in set_:
			danger[p] = danger.get(p, 0) + 1


func goal(u):
	for id in village.get(u.actor, []):
		if game.can_visit(game.s.sites[id]):
			return game.s.sites[id].gate
	if u.actor == 17 or (u.hp < 18 and game.find_actor(17) and u.actor != 1):
		var buddy = game.find_actor(1 if u.actor == 17 else 17)
		return game.approach(buddy.pos)
	return game.s.sites[2 if game.flag(0) else 1].gate


func choose(u):
	var where = goal(u)
	var costs = game.reachable(u)
	var scores = game.distances(u, [where])
	var choice = [u.id, u.pos, "wait", "", -1]
	var best = -1000000000
	var friend = game.find_actor(1)
	var vulnerability = (
		clampf(30.0 / u.hp, 0.7, 4)
		* (0.34 if u.actor == 1 else 1.4 if u.actor in [5, 6, 7, 10, 14, 17] else 0.85)
	)
	for p in costs:
		var base = -min(scores[p], 1000) * progress_weight
		if p == where and u.actor != 1 and not game.village_at.has(where):
			base -= 200
		if u.actor != 1 and game.gate_at.has(p):
			base -= 5000
		base += game.data.terrain[game.terrain(p)].avoid * cover_weight
		if u.actor != 1 and not game.village_at.has(where):
			base -= game.distance(friend.pos, p) * spacing_weight
		base -= danger.get(p, 0) * caution * vulnerability
		if u.actor == 10 and protect in ["mage", "both"]:
			# Prefer terrain outside the known threat map and avoid crossing
			# the leading axe knight's line until they are reunited.
			base -= danger.get(p, 0) * 820
			var guard = game.find_actor(14)
			if not guard.is_empty() and game.s.turn <= 8:
				base -= maxi(0, game.distance(p, guard.pos) - 4) * 60
		if u.actor == 1 and protect in ["lord", "both"]:
			var threats = danger.get(p, 0)
			if game.s.turn <= 8:
				base -= maxi(0, threats - maxi(1, u.hp / 12)) * 260
		base += rng.randi_range(0, noise)
		for cmd in game.options(u, p):
			var value = base
			match cmd[0]:
				"guard", "enter", "enter_town", "town":
					continue
				"visit":
					value += 5000
				"seize":
					value += 10000
				"talk":
					value += talk
				"heal":
					var buddy = game.s.units[cmd[1]]
					value += (
						400 + (buddy.stats.hp - buddy.hp) * healing_weight + (1300 if buddy.actor == 1 else 0)
					)
				"attack", "assault":
					if (
						opening >= 0
						and game.s.turn == 1
						and u.actor == 1
						and cmd[1] == "G00-02"
						and cmd[2] != opening
					):
						continue
					var foe = game.s.units[cmd[1]]
					var f = game.forecast(u, foe, p, cmd[2], cmd[0] == "assault")
					var dmg = f.first.damage * f.first.count
					var risk = f.reply.get("damage", 0) * f.reply.get("count", 0)
					if risk >= u.hp and f.reply.get("hit", 0) > 0 and dmg < foe.hp:
						continue
					value += 40 + min(foe.hp, dmg) * f.first.hit / 8
					if dmg >= foe.hp:
						value += 220
					if foe.actor in [64, 65]:
						value += capture * 16
					if foe.actor == 71:
						value += 400
					if f.first.damage >= foe.hp and f.first.hit >= 95:
						risk = 0
					value -= risk * f.reply.get("hit", 0) / 6 * vulnerability
				"wait":
					if cmd[2] >= 0:
						value -= 50
			if value > best:
				best = value
				choice = [u.id, p] + cmd
	return choice
