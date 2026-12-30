extends RefCounted
## The archive keys are independent of campaign recruitment and equipment
## rules. Each entry names an actual body, palette, weapon group and layouts.
const Figures = preload("res://src/campaign/battle_figures.gd")
const Actors = preload("res://src/campaign/battle_actors.gd")
const GROUPS := ["我方","转职","主要敌将","章节敌将","通用职业","其他配色"]
const PER_PAGE := 20
const COLUMNS := 4
var units := []
var groups := []
var layouts := []
var index := -1
var frame := -1
var _thumbnails := {}
var _frames := {}


func configure(data: Dictionary) -> void:
	layouts = data.layouts
	units.clear()
	groups.clear()
	for section: Dictionary in data.archives:
		if section.ts:
			continue
		var group := {"begin":units.size(),"count":0}
		var names := {}
		for mode: Array in section.entries:
			var key: String = mode[0]
			if not names.has(key):
				names[key] = units.size()
				units.append({"group":groups.size(),"name":mode[3],"job":mode[4],"modes":[]})
				group.count += 1
			units[names[key]].modes.append(mode)
		groups.append(group)


static func identity(mode: Array) -> Dictionary:
	var key: String = mode[0]
	var generic := key.begins_with("class_")
	var job := key.get_slice("_",1 if generic else 3)
	var actor := {"key":"" if generic else key.get_slice("_job_",0),
		"job":"job_"+job,"item":mode[5]}
	if generic:
		actor.sex = key.get_slice("_",2)
		actor.team = int(key.get_slice("_",3))
	return actor


static func distance(mode: Array) -> int:
	if mode[5] in [58,59,60,61,66,71,76,82]:
		return 3
	return 2 if mode[1] in [3,5,6,7] else 1


func move(code: Key) -> void:
	var section: int = units[index].group
	var group: Dictionary = groups[section]
	var step := 0
	match code:
		KEY_G, KEY_TAB: index = groups[(section+1)%groups.size()].begin
		KEY_LEFT: step = -1
		KEY_RIGHT: step = 1
		KEY_UP: step = -COLUMNS
		KEY_DOWN: step = COLUMNS
		KEY_HOME: index = group.begin
		KEY_END: index = group.begin+group.count-1
		KEY_PAGEUP, KEY_PAGEDOWN:
			var delta := -1 if code==KEY_PAGEUP else 1
			var page := floori(float(index-group.begin)/PER_PAGE)
			var pages := ceili(float(group.count)/PER_PAGE)
			index = group.begin+posmod(page+delta,pages)*PER_PAGE
	if step:
		index = group.begin+posmod(index-group.begin+step,group.count)


func _thumbnail(mode: Array) -> Array:
	var key: String = mode[0]
	if _thumbnails.has(key):
		var cached: Array = _thumbnails[key]
		_thumbnails.erase(key)
		_thumbnails[key] = cached
	else:
		var actor := identity(mode)
		var model := Figures.select(actor,1,distance(mode),actor.item,mode[1]==10)
		var image := Figures.compose(model,model.idle)
		var rect := image.get_used_rect()
		var zoom := mini(3,floori(minf(148.0/rect.size.x,118.0/rect.size.y)))
		var texture := CanvasTexture.new()
		texture.diffuse_texture = ImageTexture.create_from_image(image.get_region(rect))
		texture.texture_filter = CanvasItem.TEXTURE_FILTER_NEAREST
		if _thumbnails.size()>=PER_PAGE*2:
			_thumbnails.erase(_thumbnails.keys().front())
		_thumbnails[key] = [texture,Vector2(rect.size*maxi(zoom,1))]
	return _thumbnails[key]


func _button(ui, box: Rect2, label: String, id: int, action: String, active := false) -> void:
	ui._slab(box,Color("214552") if active else ui.NIGHT,ui.GOLD if active else ui.GILT,10)
	ui._label(box.position+Vector2(0,box.size.y*0.5+9),label,24,ui.GOLD if active else ui.PAPER,
		box.size.x,ui.CENTER,true)
	ui.buttons.append([box,id,action])


func catalogue(ui) -> void:
	ui.buttons.clear()
	ui.draw_rect(Rect2(Vector2.ZERO,ui.size),Color("030f1be8"))
	var section: int = units[index].group
	var group: Dictionary = groups[section]
	var page := floori(float(index-group.begin)/PER_PAGE)
	var start: int = group.begin+page*PER_PAGE
	var pages := ceili(float(group.count)/PER_PAGE)
	ui._label(Vector2(83,87),"人物图鉴",38,ui.PAPER,224,ui.LEFT,true)
	for i in groups.size():
		var label := "%s  %d" % [GROUPS[i],groups[i].count]
		_button(ui,Rect2(319+i*217,36,205,76),label,groups[i].begin,"group",i==section)
	_button(ui,Rect2(ui.size.x-279,43,192,62),"返回   Esc",-1,"group")
	var w: float = (ui.size.x-145)/COLUMNS
	var h: float = (ui.size.y-253)/(PER_PAGE/COLUMNS)
	for i in mini(PER_PAGE,group.begin+group.count-start):
		var id := start+i
		var unit: Dictionary = units[id]
		var at := Vector2(82+(i%COLUMNS)*w,147+floori(float(i)/COLUMNS)*h)
		var box := Rect2(at,Vector2(w-17,h-12))
		var selected := id==index
		ui._slab(box,Color("1d4858") if selected else Color("0b2131ef"),ui.GOLD if selected else ui.DIM,11)
		var thumb := _thumbnail(unit.modes[0])
		var center := at+Vector2(83,box.size.y*0.5)
		ui.draw_texture_rect(thumb[0],Rect2((center-thumb[1]*0.5).round(),thumb[1]),false)
		ui._digits(at+Vector2(171,36),"%03d" % (id+1),22,ui.GOLD)
		ui._label(at+Vector2(220,36),"%d 组" % unit.modes.size(),19,ui.MUTE,box.size.x-243,ui.RIGHT)
		ui._label(at+Vector2(170,81),unit.name,27,ui.PAPER,box.size.x-186,ui.LEFT,true)
		ui._label(at+Vector2(170,119),unit.job,22,ui.MUTE,box.size.x-186)
		if ui.figure==id:
			ui._diamond(at+Vector2(232,28),5,ui.ACCENT)
		ui.buttons.append([box,id,"figure"])
	_button(ui,Rect2(83,ui.size.y-90,192,56),"上一页",KEY_PAGEUP,"key")
	_button(ui,Rect2(ui.size.x-279,ui.size.y-90,192,56),"下一页",KEY_PAGEDOWN,"key")
	ui._center(ui.size.y-52,"%d / %d      方向键  选择       回车  打开       G  切换分组       PgUp / PgDn  翻页" %
		[page+1,pages],23,ui.MUTE)


static func body(model: Dictionary, layout: int) -> Image:
	# A ballista also has fixed equipment pieces. Clearing the two
	# handheld slots alone would leave the machine on the body sheet.
	return Figures.compose(model,layout,true).get_region(Rect2i(0,0,128,128))


func _sheet(model: Dictionary, layout: int) -> CanvasTexture:
	var key := Vector3i(model.sheet,model.palette,layout)
	if _frames.has(key):
		var recent: CanvasTexture = _frames[key]
		_frames.erase(key)
		_frames[key] = recent
	else:
		var image := CanvasTexture.new()
		image.diffuse_texture = ImageTexture.create_from_image(body(model,layout))
		image.texture_filter = CanvasItem.TEXTURE_FILTER_NEAREST
		if _frames.size()>=24:
			_frames.erase(_frames.keys().front())
		_frames[key] = image
	return _frames[key]


func frames(ui, entry: Array, model: Dictionary) -> void:
	# The native canvases exclude the weapon, shield and extra shadow
	# rows. Do not advance the motion clock while inspecting the atlas.
	ui.buttons.clear()
	var list: Array = layouts[entry[2]]
	ui.draw_rect(Rect2(Vector2.ZERO,ui.size),Color("031221db"))
	var middle: float = ui.size.x*0.5
	var image := _sheet(model,list[frame])
	var dim := 128*Actors.pixel_size(ui,minf((ui.size.y-420)/128.0,ui.size.x/128.0),true)
	var box := Rect2(Actors.snap(ui,Vector2(middle-dim.x/2.0,122)),dim)
	ui.draw_rect(box,Color("0a2030"))
	ui.draw_texture_rect(image,box,false)
	ui.draw_rect(box,ui.GILT,false,2)
	ui._label(Vector2(84,73),"原始拆帧",34,ui.GOLD,316,ui.LEFT,true)
	ui._center(72,ui.caption,36,ui.PAPER,true)
	ui._digits(Vector2(ui.size.x-456,73),"F%02X    %02d / %02d" % [list[frame],frame+1,list.size()],
		30,ui.ACCENT,366,ui.RIGHT)
	var start := clampi(frame-4,0,maxi(list.size()-9,0))
	var count := mini(list.size(),9)
	for i in count:
		var n := start+i
		var at := Vector2(middle-count*94+188*i,ui.size.y-272)
		var tile := Rect2(at,Vector2(174,164))
		ui._slab(tile,Color("214552") if n==frame else ui.NIGHT,ui.GOLD if n==frame else ui.DIM,8)
		var small := _sheet(model,list[n])
		ui.draw_texture(small,at+Vector2(23,0))
		ui._digits(at+Vector2(0,148),"F%02X" % list[n],21,ui.GOLD if n==frame else ui.MUTE,174,ui.CENTER)
		ui.buttons.append([tile,n,"frame"])
	_button(ui,Rect2(83,ui.size.y-85,192,56),"上一帧   ←",KEY_LEFT,"key")
	_button(ui,Rect2(ui.size.x-279,ui.size.y-85,192,56),"下一帧   →",KEY_RIGHT,"key")
	_button(ui,Rect2(middle-145,ui.size.y-85,290,56),"返回动作    B",KEY_B,"key")
