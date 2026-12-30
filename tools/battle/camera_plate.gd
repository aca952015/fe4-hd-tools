extends "res://tools/battle/viewer.gd"
## The battle field without the lower HUD. Keep the original 256-column
## field and the same ground line as the frame captured from the cartridge.
## Clip selection, terrain, object submission and spells use the live path.
var shot := {}
var frame := 0


func _ready() -> void:
	set_process(false)
	library.effects = presentation.effects
	setup_skin()
	_field_stage = Stage.new()
	add_child(_field_stage)
	if not presentation.prepare(presentation.select(0)):
		push_error("Camera comparison scenery unavailable")


func _draw() -> void:
	_field_stage.visible = false
	if shot.is_empty():
		return
	var t := frame
	var side: int = shot.active
	var item: int = shot.models[side].item
	var stamp: float = (shot.begin+t)/Motion.RATE
	var cut := {"sides":shot.sides,"source":side,"ranged":shot.distance>1,
		"single":shot.single,"dance":shot.dance}
	var cue := {"item":item,"hit":shot.dodge<0,"damage":shot.damage,
		"critical":shot.critical,"reaction":"pavise" if shot.blocked else ""}
	var dim := scene._setting(self,cut,shot,t,smoothstep(0,shot.contact,t),Vector2.ZERO,stamp,shot.winter)
	var zoom := Actors.pixel_size(self,minf(size.x/256.0,(size.y-300.0)/105.0))
	var mid := Actors.snap(self,Vector2(size.x*0.5,size.y-355))
	var tone := Motion.screen_tone(shot,t,shot.damage)
	var scatter := 0
	if shot.has("collapse") and t>=shot.collapse:
		tone = 0
		scatter = Actors.Scatter.side(shot.sides[1-side],1-side)*(t-shot.collapse)
	if shot.support:
		scene._support_effect(self,cue,cut,shot,t,mid,zoom)
	var pulse := scene.Windup.activation(cue,t,shot.contact)
	var guard := Actors.Signals.guard(shot,t) if shot.blocked else {}
	var points := Actors.draw(self,shot,t,mid,zoom,tone,1,pulse,guard,scatter,false,{},true)
	if not shot.support:
		Actors.Fx.Impact.draw(self,Actors._equipped,shot,t,points,zoom,cue)
	if dim>0:
		draw_rect(Rect2(Vector2.ZERO,size),Color(Color.BLACK,dim))
