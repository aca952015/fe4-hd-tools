extends RefCounted
## Inspect the same indexed designs as the combat renderer. A catalogue
## thumbnail is made only when its page is opened.

const Figures = preload("res://src/campaign/battle_figures.gd")
const Weapons = Figures.Weapons
const Windup = preload("res://src/campaign/battle_windup.gd")
const COLS := 5
const ROWS := 5
const PAGE := ROWS*COLS
const ACCENT := Color("8be4df")
var focus := -1
var _images := {}


func picture(item: int) -> CanvasTexture:
	if _images.has(item):
		return _images[item]
	var art := Weapons.pattern(item)
	var colors := Figures._colors(art.palette,0)
	var data := PackedInt32Array()
	data.resize(64*64)
	for i in art.ink.size():
		var ink: int = art.ink[i]
		if not ink:
			continue
		var x: int = art.start.x+i%int(art.width)
		var y: int = art.start.y+floori(float(i)/art.width)
		var px := 32+x
		var py := 32+y
		match int(art.family):
			0,2:
				py = 41-y
			1,4:
				py = 32-int(art.height)/2+y-art.start.y
			3:
				if item in [58,59,60,61]:
					py = 5+y
				elif y>=0:
					# One limb curves above and below the hand.
					px = 25+x+roundi(y*y/34.0)
					data[(32-y)*64+px] = colors[ink]
				else:
					px = 18+y+24
					py = 32+x
			_:
				py = 27+y
		data[py*64+px] = colors[ink]
	var tex := CanvasTexture.new()
	tex.texture_filter = CanvasItem.TEXTURE_FILTER_NEAREST
	tex.diffuse_texture = ImageTexture.create_from_image(Image.create_from_data(64,64,false,
		Image.FORMAT_RGBA8,data.to_byte_array()))
	_images[item] = tex
	return tex


func command(view, code: Key) -> void:
	var count: int = view.order.size()
	match code:
		KEY_I, KEY_L, KEY_ESCAPE: focus = -1
		KEY_ENTER, KEY_KP_ENTER, KEY_SPACE: view.select(view.order[focus])
		KEY_UP: focus = maxi(0,focus-COLS)
		KEY_DOWN: focus = mini(count-1,focus+COLS)
		KEY_LEFT, KEY_RIGHT: focus = posmod(focus+(-1 if code==KEY_LEFT else 1),count)
		KEY_HOME: focus = 0
		KEY_END: focus = count-1
		KEY_PAGEUP, KEY_PAGEDOWN:
			var page := posmod(focus/PAGE+(-1 if code==KEY_PAGEUP else 1),ceili(float(count)/PAGE))
			focus = mini(count-1,page*PAGE+focus%PAGE)
		KEY_TAB:
			var family := int(Weapons.pattern(view.order[focus]).family)
			focus = view.groups[(family+1)%view.groups.size()]


func _arrow(ui, rect: Rect2, title: String, code: Key) -> void:
	ui._slab(rect,Color("102535"),ui.GILT,9)
	ui._label(rect.position+Vector2(0,39),title,25,ui.PAPER,rect.size.x,ui.CENTER,true)
	ui.buttons.append([rect,code])


func draw(ui, view) -> void:
	var count: int = view.order.size()
	var page := focus/PAGE
	var width: float = (ui.size.x-140)/COLS
	var height: float = (ui.size.y-234)/ROWS
	ui.buttons.clear()
	ui._ink(Rect2(Vector2.ZERO,ui.size),Color("051422eb"))
	ui._label(Vector2(78,82),"武器图鉴",43,ui.PAPER,350,ui.LEFT,true)
	ui._center(76,"方向键选择     ·     Tab 切换类别     ·     回车试演",26,ACCENT)
	ui._digits(Vector2(ui.size.x-394,78),"%02d   /   %02d" % [page+1,ceili(float(count)/PAGE)],33,ui.GOLD,310,ui.RIGHT)
	for n in PAGE:
		var index := page*PAGE+n
		if index>=count:
			break
		var item: int = view.order[index]
		var design := Weapons.pattern(item)
		var rect := Rect2(70+n%COLS*width,114+n/COLS*height,width,height).grow(-6)
		var on := index==focus
		var holy := Windup.RELICS.has(item) or item==98
		var tint: Color = ui.GOLD if holy else (Color("aeb8c2") if design.broken else ACCENT)
		ui._slab(rect,Color("1c4353") if on else Color("081b29d9"),ACCENT if on else tint.darkened(0.59),11)
		var pos := rect.position+Vector2(73,rect.size.y*0.5)
		var size := 128.0 if design.family==1 or item in [58,59,60,61] else (320.0 if design.family>=5 else 192.0)
		ui.draw_texture_rect(picture(item),Rect2(pos.round()-Vector2.ONE*size*0.5,Vector2.ONE*size),false)
		var x := pos+Vector2(57,0)
		ui._label(x-Vector2(0,16),"%03d    %s%s" % [item,view.FAMILY[design.family],"    神器" if holy else ""],22,tint,205)
		ui._label(x+Vector2(0,31),design.name,28,ui.PAPER,205,ui.LEFT,true)
		ui.buttons.append([rect,item,"weapon"])
	_arrow(ui,Rect2(78,ui.size.y-91,202,56),"上一页",KEY_PAGEUP)
	_arrow(ui,Rect2(ui.size.x-280,ui.size.y-91,202,56),"下一页",KEY_PAGEDOWN)
	_arrow(ui,Rect2(ui.size.x/2-140,ui.size.y-91,280,56),"返回试演    L",KEY_L)
