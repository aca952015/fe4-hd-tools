extends RefCounted
const Game=preload("res://src/campaign/campaign.gd")


static func setup(g: Game, seednum=21, front=55, other=36, actor=385, weapon=2, distance=1) -> Array:
	var k: String=g.data.actors[str(front)].key
	var heirs:={}
	if g.data.actors[str(front)].kind=="child":
		var preview = preload("res://src/campaign/family_preview.gd").new()
		var u: Dictionary=g.preview_successor(k,preview.proposed(g.progression.characters[k])).value.unit
		heirs[k]=u
	g.reset_state(heirs,Game.EXTENDED)
	g.s.relations["0/1"]=1
	var lead:=g.spawn("f",front,0,g.index(43,11))
	var second:=g.spawn("s",other,0,g.index(42,11))
	var foe:=g.spawn("e",actor,1,g.index(43+distance,11))
	g._vacate(second)
	second.pos=lead.pos
	lead.companion=second.id
	second.following=lead.id
	second.acted=true
	for unit in [lead,second,foe]:
		var id:int=[lead,second,foe].find(unit)
		unit.gear=[{"item":[52,1,weapon][id],"left":40,"pid":0}]
		unit.hand=0
		unit.level=[16,22,21][id]
		unit.stats.hp=[43,62,62][id]
		unit.stats.def=[18,23,14][id]
		unit.stats.str=[18,17,18][id]
		unit.stats.luck=11 if id==0 else 0
		unit.stats.speed=[14,10,22][id]
		unit.stats.skill=[10,25,8][id]
		unit.hp=unit.stats.hp
		unit.skills=[[],["pavise"],["pursuit"]][id]
		if not unit.profile.is_empty():unit.profile.level=unit.level
		unit.xp=[20,80,0][id]
	g.s.seed=seednum
	g.take_cues()
	return [lead,second,foe]
