extends RefCounted
## Controller-only recordings, plus playable extension loadouts. The data
## contains orders and timings, never rendered poses or an emulator state.

const Art = preload("res://src/campaign/field_art.gd")
const Strip = preload("res://src/hd_maps/frame_strip.gd")
const Terrain = preload("res://src/campaign/battle_terrain.gd")
const Motion = preload("res://src/campaign/battle_motion.gd")
const Numbers = preload("res://src/core/json_util.gd")
const INPUT := "res://validation/battle/routes.json"
const PORTRAITS := "res://content/fe4.portraits.json"
const EFFECTS := "res://hd_data/vfx/effects.json"
const ROSTER := {
	1:["辛格尔德","领主骑士"],2:["诺伊修","S骑士"],3:["阿雷克","S骑士"],5:["菲恩","枪骑士"],
	7:["米迪尔","弓骑士"],8:["雷文","吟游诗人"],14:["雷克斯","斧骑士"],25:["塞利斯","领主骑士"],50:["斯卡萨哈","剑士"],
	57:["帕蒂","盗贼"],62:["琳","舞娘"],69:["维尔丹兵","野盗"],77:["冈多尔夫","斗士"],
}
const ITEMS := {
	0:{"id":0,"name":"铁剑","weapon_type":0,"color":Color("d5e7ff")},
	1:{"id":1,"name":"钢剑","weapon_type":0,"color":Color("d5e7ff")},
	15:{"id":15,"name":"火焰之剑","weapon_type":0,"color":Color("d5e7ff")},
	16:{"id":16,"name":"大地之剑","weapon_type":0,"color":Color("d5e7ff")},
	17:{"id":17,"name":"雷电之剑","weapon_type":0,"color":Color("d5e7ff")},
	18:{"id":18,"name":"风之剑","weapon_type":0,"color":Color("d5e7ff")},
	19:{"id":19,"name":"光之剑","weapon_type":0,"color":Color("d5e7ff")},
	28:{"id":28,"name":"铁枪","weapon_type":1,"color":Color("97e9ff")},
	31:{"id":31,"name":"投枪","weapon_type":1,"color":Color("97e9ff")},
	40:{"id":40,"name":"铁斧","weapon_type":2,"color":Color("ebbe88")},
	45:{"id":45,"name":"投斧","weapon_type":2,"color":Color("ebbe88")},
	49:{"id":49,"name":"铁弓","weapon_type":3,"color":Color("bada99")},
	62:{"id":62,"name":"火焰","weapon_type":5,"color":Color("ff966c")},
	72:{"id":72,"name":"风刃","weapon_type":7,"color":Color("81e6ab")},
	76:{"id":76,"name":"暴风雪","weapon_type":7,"color":Color("81e6ab")},
	77:{"id":77,"name":"闪光","weapon_type":8,"color":Color("fff4d9")},
}
# Separate the extension from the unmodified input recordings. These
# panel values are checked against a promoted Seliph in the live campaign.
const MOUNTED_INDEX := 10
const INFANTRY_INDEX := MOUNTED_INDEX+1
# Skill grants for the controller routes and Seliph test. The native
# hit command alone cannot distinguish a brave strike from a pursuit.
const PURSUITS := {0:2,2:2,3:2,5:2,8:2,MOUNTED_INDEX:1}
const MOUNTED := {
	"roles":[[25,6,52,77],[69,38,36,40]],
	"stats":[[52,20,100,19,14,1],[36,1,-1,-1,0,25]],
	"distance":2,"entry":18,"pause":-1,"fall":1013,"ticks":1130,
	"attacks":[[0,0x1360,71,436],[535,0x1170,585,950]],
}
# These four are resolved FE4-HD battles with Lewyn as father. The
# panel retains Wind, even though the actor uses the wind sword track.
# Per-strike inventory snapshots store action, practice, wear and uses.
const INFANTRY := [
	{"roles":[[57,0x3f,26,72],[69,38,36,40]],"stats":[[26,1,100,8,2,1],[36,1,-1,-1,0,25]],
		"ticks":140,"fall":-1,"attacks":[[0,0x0860,24,108]],"hands":[["攻击",1,0,50]]},
	{"roles":[[57,0x40,52,72],[69,38,36,40]],"stats":[[52,20,100,16,12,1],[36,1,-1,-1,0,25]],
		"ticks":612,"fall":495,"attacks":[[0,0x1060,24,108],[176,0x1060,200,285],[353,0x0474,377,463]],
		"hands":[["攻击",1,0,50],["连续",1,1,50,"adept"],["追击",3,1,49,"pursuit"]]},
	{"roles":[[50,0x16,25,72],[69,38,36,40]],"stats":[[25,1,100,9,5,1],[36,1,-1,-1,0,25]],
		"ticks":482,"fall":-1,"attacks":[[0,0x0960,19,104],[172,0x0960,191,277],[345,0x0960,364,450]],
		"hands":[["攻击",1,0,50],["追击",1,1,50,"pursuit"],["连续",1,0,49,"adept"]]},
	{"roles":[[62,0x32,25,72],[69,38,36,40]],"stats":[[25,3,100,8,1,1],[36,1,-1,-1,0,25]],
		"ticks":140,"fall":-1,"attacks":[[0,0x0860,24,108]],"hands":[["攻击",1,0,50]]},
]
# Resolved extension commands. Slots in the recording are right then left,
# as in the input route. Keep the attacker's inventory through a counter.
const TERRAIN_INDEX := INFANTRY_INDEX+4
const SWORDS_INDEX := TERRAIN_INDEX+3
const TERRAIN := [
	{"roles":[[57,0x3f,26,76],[69,38,36,40]],"stats":[[26,1,72,15,2,3],[36,1,-1,-1,0,4]],
		"distance":4,"ground":"森林 · 平原","ticks":430,"fall":-1,
		"attacks":[[0,0x0f60,17,316]],"hands":[["攻击",1,0,50]]},
	{"roles":[[14,3,33,45],[69,38,36,45]],"stats":[[33,4,100,20,9,3],[36,1,60,15,5,15]],
		"distance":2,"ground":"桥 · 平原","ticks":331,"fall":-1,
		"attacks":[[0,0x0f20,58,72],[205,0x0029,238,238]],"hands":[["攻击",1,0,50],["反击",0,0,50]]},
	{"roles":[[7,2,32,49],[69,38,36,45]],"stats":[[32,2,100,19,7,18],[36,1,25,15,5,3]],
		"distance":2,"ground":"平原 · 村庄","ticks":637,"fall":520,
		"attacks":[[0,0x0e20,44,55],[103,0x0029,136,136],[265,0x0e20,309,321],[410,0x0830,454,467]],
		"hands":[["攻击",1,0,50],["反击",0,0,50],["追击",1,1,50,"pursuit"],["突击",3,1,49,"accost"]]},
	# The five equipped swords in item order. Earth Sword starts below
	# full health. The wind sword shares its action with infantry sample 12.
	{"roles":[[2,0,33,15],[69,38,36,45]],"stats":[[33,3,100,14,8,18],[36,1,34,15,0,3]],
		"distance":2,"ground":"平原 · 村庄","ticks":297,"fall":-1,
		"attacks":[[0,0x0e60,45,143],[171,0x0029,204,204]],"hands":[["攻击",1,0,50],["反击",0,0,50]]},
	{"roles":[[57,0x3f,14,16],[69,38,36,40]],"stats":[[26,1,100,14,2,1],[36,1,-1,-1,0,25]],
		"distance":2,"ground":"道路 · 密林","ticks":674,"fall":-1,"leech":[12],
		"attacks":[[0,0x0e60,24,418]],"hands":[["攻击",1,0,10]]},
	{"roles":[[1,6,35,17],[69,38,36,40]],"stats":[[35,5,100,14,9,3],[36,1,-1,-1,0,4]],
		"distance":2,"ground":"森林 · 平原","ticks":568,"fall":-1,
		"attacks":[[0,0x0e60,41,178],[309,0x0e60,336,473]],"hands":[["攻击",1,0,50],["追击",1,1,50,"pursuit"]]},
	{"roles":[[57,0x3f,26,18],[69,38,36,40]],"stats":[[26,1,100,14,2,1],[36,1,-1,-1,0,25]],
		"distance":2,"ground":"道路 · 密林","ticks":140,"fall":-1,
		"attacks":[[0,0x0e60,24,108]],"hands":[["攻击",1,0,50]]},
	{"roles":[[2,0,33,19],[69,38,36,40]],"stats":[[33,3,100,14,8,3],[36,1,-1,-1,0,15]],
		"distance":2,"ground":"桥 · 平原","ticks":461,"fall":-1,
		"attacks":[[0,0x0e60,45,410]],"hands":[["攻击",1,0,50]]},
	{"roles":[[5,1,32,31],[69,38,36,40]],"stats":[[32,1,78,21,7,18],[36,1,-1,-1,5,3]],
		"distance":2,"ground":"平原 · 村庄","ticks":328,"fall":-1,
		"attacks":[[0,0x1020,76,102],[182,0x1020,258,285]],"hands":[["攻击",1,0,50],["追击",1,1,50,"pursuit"]]},
	{"roles":[[8,0x3b,34,62],[69,38,36,40]],"stats":[[34,6,100,20,5,4],[36,1,-1,-1,0,25]],
		"distance":2,"ground":"道路 · 森林","ticks":146,"fall":-1,
		"attacks":[[0,0x1460,17,112]],"hands":[["攻击",1,0,50]]},
	# The same enemy evades a spell and an arrow. The bow follow-up
	# lands after the defender has recovered its original position.
	{"roles":[[2,0,33,17],[69,38,36,40]],"stats":[[33,3,96,14,8,3],[36,1,-1,-1,0,4]],
		"distance":2,"ground":"森林 · 平原","ticks":277,"fall":-1,"settlement":false,
		"attacks":[[0,0x0068,45,156]],"hands":[["攻击",0,0,50]]},
	{"roles":[[7,2,32,49],[69,38,36,40]],"stats":[[32,2,66,19,7,25],[36,1,-1,-1,5,1]],
		"distance":2,"ground":"密林 · 道路","ticks":255,"fall":-1,
		"attacks":[[0,0x0028,44,50],[145,0x0e20,189,200]],"hands":[["攻击",0,0,50],["追击",1,1,50,"pursuit"]]},
	# The throwing axe allows a reply from the displaced stance. A follow-up
	# hits, Accost opens another round, then Pursuit fires from the same spot.
	{"roles":[[7,2,32,49],[69,38,36,45]],"stats":[[32,2,70,19,7,25],[36,1,55,15,5,1]],
		"distance":2,"ground":"密林 · 道路","ticks":785,"fall":-1,"summary":"双方闪避  /  追击  /  突击",
		"attacks":[[0,0x0028,44,50],[103,0x0029,136,136],[265,0x0e20,309,322],
			[410,0x0028,454,460],[513,0x0821,546,561],[675,0x0028,719,725]],
		"hands":[["攻击",0,0,50],["反击",0,0,50],["追击",1,1,50,"pursuit"],
			["突击",0,1,49,"accost"],["反击",0,0,48],["追击",0,1,48,"pursuit"]]},
]
var art := Art.new()
var portraits := {}
var effects := {}
var room := {"masonry":null,"details":null,"wildwood":null}
var records := []


static func inputs() -> Array:
	var rows: Array = Numbers.normalize_ints(JSON.parse_string(FileAccess.get_file_as_string(INPUT)))
	for i in rows.size():
		rows[i].index = i
	return rows


func all_records() -> Array:
	if records.is_empty():
		records = inputs()
		records.append(MOUNTED.merged({"index":records.size(),"mounted":true}))
		for duel: Dictionary in INFANTRY:
			records.append(duel.merged({"index":records.size(),"infantry":true,"entry":18,"pause":-1,"distance":2}))
		for duel: Dictionary in TERRAIN:
			records.append(duel.merged({"index":records.size(),"entry":18,"pause":-1}))
	return records


func select(index: int) -> Dictionary:
	var rows := all_records()
	return rows[posmod(index,rows.size())].merged({"mounted":false,"infantry":false})


static func lineup(record: Dictionary) -> Array:
	var sides := []
	for k in [1,0]:
		var r: Array = record.roles[k]
		var stats: Array = record.stats[k]
		var incoming: int = record.roles[1-k][3]
		var spell: bool = record.distance==2 and incoming in Motion.Figures.SPELL_SWORDS
		var key := "person_%02x" % r[0]
		sides.append({"key":key,"actor":r[0],"job":"job_%02x"%r[1],"team":k,
			"name":ROSTER[r[0]][0],"title":"盗贼战士" if r[1]==0x40 else ROSTER[r[0]][1],
			"sex":"-" if r[0]==69 else ("F" if r[0] in [57,62] else "M"),"hp":r[2],"item":r[3],
			"max_hp":stats[0],"level":stats[1],"hit":stats[2],"power":stats[3],
			"guard":stats[4],"terrain":stats[5],"magic":spell or ITEMS[incoming].weapon_type>=5,
			"profile":"generic_card_221" if r[0]==69 else key})
	return sides


static func sequence(row: Dictionary, mirror := false, ground := Vector2i(-1,-1), winter := false) -> Array:
	var sides := lineup(row)
	var stages := Vector2i()
	for slot in 2:
		# The override is in screen order. Resolve the stage on the native
		# side before mirroring the finished action and its timeline.
		var cell := ground[1-slot if mirror else slot]
		stages[slot] = Terrain.scene(cell if cell>=0 else sides[slot].terrain,winter)
	var hp := Vector2i(sides[0].hp,sides[1].hp)
	var first: int = 1-(row.attacks[0][1]&1)
	var path := ""
	for order: Array in row.attacks:
		var command: int = order[1]
		var hit := {"hit":not (command&8),"critical":bool(command&4)}
		path += Motion.mark(hit,(command&1)==first,bool(command&16))
	var clips := []
	var offset := 0
	for i in row.attacks.size():
		var word: int = row.attacks[i][1]
		var clip := Motion.plan(sides,first,row.distance,path.left(i+1),path==path.to_upper(),false,path)
		if clip.is_empty():
			return []
		clip.begin = offset
		clip.order = i
		clip.damage = word>>8
		clip.final = i==row.attacks.size()-1
		clip.settlement = clip.final and row.get("settlement",true)
		if clip.final:
			Motion.finish(clip,bool(word&16))
		clip.leech = row.leech[i] if row.has("leech") else 0
		Motion.react(clip,clip.damage,false,clip.leech)
		if row.has("ground"):
			# Extension fixtures use the terrain shown on the two cards.
			# Controller recordings retain their original, absolute times.
			Motion.Clock.schedule(clip,stages[1-first],stages[first])
		if row.pause>=0:
			# In the game the reader decides when to continue. Here keep
			# exactly the number of ticks taken by this input sequence.
			if clip.get("collapse",-1)!=row.pause or clip.has("wait_at"):
				return []
			clip.impact_end = row.pause
			clip.wait_at = row.pause
			clip.extra = row.fall-row.pause
			clip.collapse += clip.extra
			clip.ticks += clip.extra
		clip.hp = hp
		clip.sides = sides
		clip.record = row.index
		clip.range_tiles = row.distance
		clip.mounted = row.get("mounted",false)
		if row.has("hands"):
			clip.hand = row.hands[i]
			if clip.hand.size()>4:
				clip.skill = clip.hand[4]
		elif PURSUITS.get(row.index,-1)==i:
			clip.skill = "pursuit"
		hp[1-clip.active] -= clip.damage
		hp[clip.active] += clip.leech
		if mirror:
			# Reverse the finished display. Asking for the opposite
			# opening would run a different hardware script.
			clip.models.reverse()
			clip.sides = [sides[1],sides[0]]
			clip.first = 1-clip.first
			clip.active = 1-clip.active
			clip.hp = Vector2i(clip.hp.y,clip.hp.x)
		clips.append(clip)
		offset += int(clip.ticks)
	return clips


func _load_art() -> bool:
	var people = JSON.parse_string(FileAccess.get_file_as_string(Art.PORTRAITS))
	var icons = JSON.parse_string(FileAccess.get_file_as_string(Art.ICONS))
	var strips = JSON.parse_string(FileAccess.get_file_as_string(EFFECTS))
	if not people is Dictionary or not icons is Dictionary or not strips is Dictionary:
		return false
	# Older releases restore highlights from a separate mask. Redrawn
	# sheets carry the highlights in their own alpha channel.
	if "white_backing" in art and FileAccess.file_exists(PORTRAITS):
		var profiles = JSON.parse_string(FileAccess.get_file_as_string(PORTRAITS))
		if not profiles is Dictionary:
			return false
		art.set("white_backing",profiles.get("whiteBacking",{}))
	for row: Dictionary in people.characters:
		if not art._index(row.id+"/avatar",row.avatar,people.avatarSheets,Art.PORTRAITS):
			return false
	for row: Dictionary in icons.icons:
		if not art._index(row.id,row,icons.sheets,Art.ICONS):
			return false
	for key: String in ["sk_critical_vfx","sk_pursuit_vfx","sk_adept_vfx","sk_accost_vfx"]:
		var strip := Strip.new()
		if not strip.configure(EFFECTS.get_base_dir().path_join(strips.clipDirectory),strips.effects[key]):
			return false
		effects[key] = strip
	return true


func avatar(side: Dictionary) -> Texture2D:
	if effects.is_empty() and not _load_art():
		return null
	return art.texture(side.profile+"/avatar")


func prepare(record: Dictionary) -> bool:
	var loaded := {}
	for side: Dictionary in lineup(record):
		var face := avatar(side)
		if not face or not art.weapon(ITEMS[side.item]):
			return false
		loaded[side.actor] = {"texture":face,"rect":Rect2(Vector2.ZERO,face.get_size())}
	if not room.masonry:
		# Even outdoor recordings can preview a castle on either side.
		var image := Image.new()
		if image.load_webp_from_buffer(FileAccess.get_file_as_bytes("res://hd_data/masonry.webp"))!=OK:
			return false
		image.generate_mipmaps()
		room.masonry = ImageTexture.create_from_image(image)
	portraits = loaded
	return true


static func snapshot(clip: Dictionary, index: int) -> Dictionary:
	var ranged: bool = clip.distance>1
	var action := "攻击" if index==0 else ("反击" if index==1 and clip.active!=clip.first else "追击")
	var cut := {"clip":clip,"sides":clip.sides,"source":clip.active,"hp":[clip.hp.x,clip.hp.y],
		"damage":clip.damage,"final":clip.final,"settlement":clip.settlement,"ranged":ranged,
		"action":action,"distance":clip.range_tiles,"practice":0,"wear":0,"close":index>0 and not ranged}
	# Only live campaign fixtures supply FE4-HD inventory snapshots.
	if clip.leech>0:
		cut.leech = clip.leech
	if clip.has("hand"):
		cut.action = clip.hand[0]
		cut.practice = clip.hand[1]
		cut.wear = clip.hand[2]
		cut.left = [25,25]
		cut.left[clip.first] = clip.hand[3]
	elif clip.record==0 or clip.mounted:
		cut.practice = 3 if clip.final else (1 if index==0 else 0)
		cut.wear = int(clip.final)
		cut.left = [50,50]
		if clip.mounted:
			cut.left[1-clip.first] = 25
	return cut


static func contact(cut: Dictionary) -> Dictionary:
	var item: Dictionary = ITEMS[cut.sides[cut.source].item]
	var cue := {"hit":cut.clip.dodge<0,"critical":cut.clip.path.right(1).to_upper() in ["B","D"],
		"item":item.id,"family":item.weapon_type,"damage":cut.damage,"ranged":cut.ranged}
	if cut.clip.has("skill"):
		cue.skill = cut.clip.skill
		if cue.skill=="adept":
			cue.part = 1
	if cut.has("leech"):
		cue.leech = cut.leech
	return cue
