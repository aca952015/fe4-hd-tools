extends SceneTree
## Every playable rear member against melee, ranged and siege attacks.
## Check display roles against damage, training and experience ownership.
const Game=preload("res://src/campaign/campaign.gd")
const Scene=preload("res://src/campaign/battle_scene.gd")
var checks:=0
var failures:=0
var skips:={}
var stats:={}
var formations:={}
var steps:={}
var g:=Game.new()
var people:=[]
var heirs:={}
var preview:=preload("res://src/campaign/family_preview.gd").new()
var roles:={}
var clips:=0
var up:=0
var xp:=0
var protected:=0
var replied:=0
var cases:=0


func test(ok:bool,ctx:Array)->void:
	checks+=1
	if not ok:
		failures+=1
		if failures<14:print("FAIL ",ctx)


func _initialize()->void:
	g.configure(g.library.board(0))
	g.start(Game.EXTENDED)
	for actor in range(1,64):
		if g.data.actors[str(actor)].kind in ["child","carry"]:
			var k: String=g.data.actors[str(actor)].key
			var u: Dictionary=g.preview_successor(k,preview.proposed(g.progression.characters[k])).value.unit
			if u.actor!=actor:
				test(false,["unexpected successor",actor,u.actor])
				continue
			heirs[actor]={k:u}
		people.append(actor)
	for y in people:
		for x in [4,7,10,20,23]:
			if x==y:continue
			for enemy in [[69,40,1],[69,45,2],[11,53,2],[8,73,1],[8,73,2],[10,66,5],[21,71,7]]:
				if enemy[0] in [x,y]:continue
				for seednum in [3,5,21,22,31,32,34,49]:
					examine(x,y,enemy,seednum)
	test(people.size()==63 and roles.size()>=31 and cases==16672 and skips.is_empty(),["incomplete coverage",people.size(),roles.size(),cases,skips])
	for transition in ["->guard","->counter","guard->counter","counter->guard","guard->dodge","counter->dodge","guard->receive","counter->receive"]:
		test(formations.get(transition,0)>0,["uncovered transition",transition])
	test(xp>0 and up>0 and steps.size()>0,["missing rewards or steps"])
	print("FORMATIONS ",formations," steps ",steps.size())
	print("RELAY people=",people.size()," roles=",roles.size()," cases=",cases," clips=",clips," guards=",protected," assists=",replied," xp=",xp," levels=",up," attacks=",stats," skips=",skips," checks=",checks," failures=",failures)
	quit(int(failures!=0))


func examine(front:int,rear:int,enemy:Array,seednum:int)->void:
	g.reset_state(heirs.get(rear,{}),Game.EXTENDED)
	g.s.relations["0/1"]=1
	var lead:=g.spawn("f",front,0,g.index(43,11))
	var second:=g.spawn("s",rear,0,g.index(42,11))
	var foe:=g.spawn("e",enemy[0],1,g.index(43+enemy[2],11))
	foe.gear=[{"item":enemy[1],"left":40,"pid":0}]
	foe.hand=0
	if enemy[2]>=3:
		foe.profile.ranks.fire="A"
		foe.profile.ranks.thunder="A"
	if not g.usable(foe,0,enemy[2]):
		skips[enemy[1]]=skips.get(enemy[1],0)+1
		return
	g._vacate(second)
	second.pos=lead.pos
	lead.companion=second.id
	second.following=lead.id
	second.acted=true
	lead.skills=[]
	second.skills=["pavise"]
	foe.skills=["pursuit"]
	foe.stats.speed=34
	lead.stats.speed=0
	for actor in [foe,lead,second]:
		actor.stats.luck=0
		actor.stats.skill=90
		actor.level=20
		if not actor.profile.is_empty():actor.profile.level=20
		actor.xp=99
	foe.stats.skill=5
	lead.stats.luck=25
	foe.stats.str=2
	foe.stats.magic=1
	foe.stats.def=2
	foe.stats.res=2
	foe.hp=1 if seednum==32 else foe.stats.hp
	lead.stats.hp=78
	lead.hp=78
	g.s.seed=seednum
	g.take_cues()
	lead.kills=0
	second.kills=0
	lead.training.clear()
	second.training.clear()
	g._levels_gained=0
	g.exchange(foe,lead,0)
	var records:=g.take_cues()
	var key:=[front,rear,enemy,seednum]
	test(second.actor==rear,key+["role"])
	var hits:=records.filter(func(r):return r.kind=="contact")
	if hits.is_empty():
		test(false,key+["no hits"])
		return
	cases+=1
	roles[g.data.actors[str(rear)].job]=true
	stats[enemy[1]]=stats.get(enemy[1],0)+1
	var last=""
	var logical_hp=78
	var previous_world = null
	for hit in hits:
		if not hit.has("battle"):
			test(false,key+["no shot"])
			continue
		var shot:Dictionary=hit.battle
		var timing:=Scene.timing(hit)
		clips+=1
		var role:String=shot.get("relay",{}).get("role","")
		if shot.clip.is_empty():
			test(false,key+[role,shot.path,"empty clip",shot.sides.map(func(t):return [t.uid,t.job,t.item])])
			continue
		if hit.from==foe.id:
			test(shot.hp[1]==logical_hp and hit.to==lead.id and shot.sides[1].uid==lead.id,key+["logical",shot.hp[1],logical_hp,hit.to])
			logical_hp-=hit.damage
			test(Scene.Hud.health(shot,1,1.0)==logical_hp,key+["bar",role])
			if last!="" and last!="standby" and not hit.has("protector") and hit.hit:
				test(role=="receive" and not shot.enter_relay and not shot.relay.swap,key+["no swap",last,role])
				test(shot.clip.models[1]==Scene.Actors.Figures.select(shot.relay.rear,1,shot.distance,shot.relay.rear.item),key+["rear reaction",role])
				test(Scene.Motion.pose(shot.clip,1,shot.clip.contact,true).x>=0 and Scene.relay_pose(shot,timing.y,timing.y).behind.uid==lead.id, key+["visible hit",last])
		elif hit.from==lead.id:
			logical_hp+=hit.get("leech",0)
		if hit.from==second.id:
			replied+=1
			test(role=="counter",key+["missing counter"])
		if hit.has("protector"):
			protected+=1
			test(role=="guard" and shot.clip.models[1]==Scene.Actors.Figures.select(shot.relay.rear,1,shot.distance,shot.relay.rear.item),key+["wrong actor"])
			test(Scene.Motion.pose(shot.clip,1,shot.clip.contact,true).x>=0,key+["guard hidden"])
			test(Scene.relay_pose(shot,timing.y,timing.y).visible==1.0,key+["late"])
			if shot.enter_relay:
				var s_tick:=Scene.Actors.Signals.guard_start(shot.clip)
				var landed:=roundi((shot.relay_ready-shot.lead)*timing.x*Scene.Motion.RATE)
				var ready_time:float=shot.relay_ready
				var travel:float=ready_time-shot.relay_start
				test(shot.relay_start>=0 and ready_time<timing.y and landed<=maxi(0,s_tick),key+["intercept",landed,s_tick])
				test(is_equal_approx(travel*timing.x*Scene.Motion.RATE,16.0),key+["full entrance"])
				test(Scene.relay_pose(shot,ready_time,timing.y).visible==1.0,key+["is in place"])
		var key0:=str(last,"->",role)
		formations[key0]=formations.get(key0,0)+1
		if role!="":
			test(shot.enter_relay==(last=="") and shot.relay.swap==(last!="" and ((role=="standby")!=(last=="standby"))),key+["transition",last,role])
			if hit.from==foe.id and not hit.hit:
				test(role==("standby" if last=="standby" else "dodge"),key+["miss",last,role])
			if role=="dodge":
				test(not hit.hit and hit.damage==0 and not shot.relay.swap and not shot.enter_relay and shot.clip.models[1]==Scene.Actors.Figures.select(shot.relay.rear,1,shot.distance,shot.relay.rear.item),key+["evade"])
			if shot.enter_relay or shot.relay.swap:
				for adv in [true,false]:
					var model:Dictionary=shot.clip.models[1] if adv else Scene.Actors.Figures.select(Scene.relay_pose(shot,1,timing.y).behind,1,shot.distance,Scene.relay_pose(shot,1,timing.y).behind.item)
					var tag=[model.pack,model.sheet,adv]
					if steps.has(tag):continue
					var changed=false
					for step in range(17):
						var cell=Scene.Actors.Figures.relay_frame(model,step/16.0,adv)
						test(Scene.Actors.Figures.has_frame(model,cell),key+["bad frame",tag,cell])
						changed=changed or cell!=model.idle
					steps[tag]=changed
					test(changed,key+["idle slide",tag])
			last=role
			if shot.distance==1:
				test(shot.clip.has("cover_world"),key+["cover missing"])
				if not shot.enter_relay and not shot.relay.get("swap",false):
					test(previous_world==shot.clip.cover_world,key+["jump between strikes"])
				previous_world=shot.clip.cover_world
				var samples=[0,shot.clip.contact,shot.play_ticks-1]
				for j in samples:
					test(Scene.Actors.cover_column(shot.clip,j)+Scene.Motion.camera(shot.clip,j)==previous_world,key+["position",j])

			test(not shot.final or not shot.has("turn_at"),key+["exits at end"])
			var behind:Dictionary=Scene.relay_pose(shot,1,timing.y).behind
			test(not Scene.Actors.Figures.select(behind,1,shot.distance,behind.item).is_empty(),key+["no back actor"])
	for player in [lead,second]:
		var strikes:=hits.filter(func(hit):return hit.from==player.id)
		var expected:=0
		var total_kills:=0
		for h in strikes:
			if h.hit and h.reaction!="pavise":expected+=1
			if h.get("defeat")=="dead":
				total_kills+=1
				expected+=2
		test(player.training.values().reduce(func(a,b):return a+b,0)==expected,key+["practice",player.id,player.training,expected])
		test(player.kills==total_kills,key+["kill",player.id,player.kills,total_kills])
	var rewards:=records.filter(func(c):return c.get("display")=="xp")
	xp+=rewards.size()
	test(rewards.size()<=1,key+["duplicate xp"])
	for event in rewards:
		var rows:Array=event.xp_rows
		test(rows.map(func(row):return row.uid)==[lead.id,second.id],key+["wrong order"])
		test(rows[0].finish%100==lead.xp and rows[1].finish%100==second.xp,key+["amount"])
	for event in records.filter(Game._is_level):
		up+=1
		if not event.has("battle_result"):continue
		var shot:Dictionary=event.battle_result
		var clip:=Scene.track(shot)
		var member:Dictionary=shot.sides[1]
		test(event.uid==member.uid and not clip.is_empty() and clip.get("reward_model",clip.models[1])==Scene.Actors.Figures.select(member,1,shot.distance,member.item),key+["level"])
		if hits.back().battle.has("relay"):
			test(shot.has("relay") and Scene.relay_pose(shot,0,0,true).behind.uid!=event.uid,key+["level cast"])
