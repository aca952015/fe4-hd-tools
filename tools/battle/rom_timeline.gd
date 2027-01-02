extends SceneTree
## Query the sibling game's display clock without loading the world or a save.
## The ROM stores slots in right/left order, the viewer in left/right order.

const Viewer = preload("res://tools/battle/viewer.gd")
const Motion = Viewer.Motion


func _initialize() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size()<2 or not Motion.load_bank():
		quit(1)
		return
	var source := Viewer.Prologue.new()
	var result := {}
	for key in args.slice(1):
		var duel := source.select(int(key)-1)
		var clips := source.sequence(duel)
		var rows := []
		if duel.index!=int(key)-1 or clips.is_empty():
			push_error("Missing prologue battle "+key)
			quit(1)
			return
		for clip: Dictionary in clips:
			for tick in Motion.play_ticks(clip):
				var shown := Motion.object_tick(clip,tick)
				var pair := []
				for side in [1,0]:
					var pose := Motion.pose(clip,side,shown,true)
					pair.append([pose.x,pose.y,pose.z,pose.w] if pose.x>=0 else null)
				var hp := Viewer.life(clip,tick)
				rows.append([clip.begin+tick,pair,[hp.y,hp.x]])
		result[key] = rows
	var file := FileAccess.open(args[0],FileAccess.WRITE)
	if not file:
		quit(1)
		return
	file.store_string(JSON.stringify(result))
	file.close()
	print("ROM_TIMELINE ",result.size())
	quit()
