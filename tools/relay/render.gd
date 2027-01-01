extends "res://tests/campaign_input.gd"
const Sample=preload("sample.gd")
const Battle=preload("res://src/campaign/battle_scene.gd")
var hub
var out:String


func _initialize():
	_run.call_deferred()


func _run():
	out=OS.get_cmdline_user_args()[0]
	var movie:=OS.get_cmdline_user_args().has("movie")
	view = load(ProjectSettings.get_setting("application/run/main_scene")).instantiate()
	root.add_child(view)
	current_scene = view
	panel = view.director
	g = panel.game
	hub = view.frontend
	hub.book.close()
	hub.prefs.path = "user://test-battle-%d.json" % OS.get_process_id()
	hub.prefs.read()
	hub.prefs.apply(view)
	await physics_frame
	await physics_frame
	hub._start_game()
	skip_chapter_intro()
	panel.set_process(false)
	panel._clear_ui()
	g.configure(g.library.board(9))
	var seednum:=int(OS.get_cmdline_user_args()[2])
	var actors=Sample.setup(g,seednum)
	g.s.conquered=[]
	var lead:Dictionary=actors[0]
	var rear:Dictionary=actors[1]
	var foe:Dictionary=actors[2]
	if OS.get_cmdline_user_args().has("only_guard"):
		rear.gear.clear()
		rear.hand=-1
	if OS.get_cmdline_user_args().has("brave"):
		foe.gear[0].item=10
	if OS.get_cmdline_user_args().has("lethal"):
		lead.hp=10
	panel._show_frame(g.snapshot())
	panel.look_at_cell(lead.pos)
	var in_map:=OS.get_cmdline_user_args().has("map")
	if in_map:
		view.pitch=220.0
		view._sync()
	hub.set_battle(int(in_map))
	g.exchange(foe,lead,0)
	for stage in g.cues:
		if stage.kind=="contact":
			print("CONTACT ",stage.from, " -> ",stage.to," ",stage.hit," ",stage.damage," ",stage.get("defeat","")," hp=",stage.battle.hp, " shown=",stage.battle.sides[1].uid, " active=",stage.battle.get("relay",{}).get("role","-"))
	print("FINAL leader ",lead.hp," helper ",rear.hp," survivor ",g.unit_at(lead.pos).id)
	g.flush()
	var committed := g.serialize()
	panel._play()
	var j:=0
	var shots:=0
	var screen:Image
	var frame_time=0
	var capture_limit=1300
	var previous=""
	var coords=FileAccess.open(out.path_join("anchors.tsv"),FileAccess.WRITE)
	coords.store_line("frame\tcut\trole\tvisible\tdepth\tcamera\tx\tscreen_x\tscreen_y")
	var output=FileAccess.open(out.path_join("sequence.tsv"),FileAccess.WRITE)
	output.store_line("frame\tcut\tlocal_frame\ttick\tvisible\tcamera\tphase")
	while (panel.impact.has("battle") or panel.gaining) and j<capture_limit:
		var cut=panel.current_battle()
		var clip=Battle.track(cut)
		var phase:float=panel.strike_phase if not panel.gaining else 1.0
		var tick:int=clip.ticks-1 if panel.gaining else Battle.Motion.tick_at(clip,phase,panel.strike_point,cut.get("lead",0.0),cut.get("play_ticks",clip.ticks))
		var pose=Battle.relay_pose(cut,phase,panel.strike_point,panel.gaining,panel._reward_pose().get("t",1.0))
		var label=(panel.announcement.uid+"-level" if panel.announcement.display=="level" else "xp") if panel.gaining else cut.path
		if previous!=label:
			print("CUT ",j," role ",cut.get("relay",{}).get("role","solo")," ",label," lead ",cut.get("lead",0.0)," start ",cut.get("relay_start",0.0)," ready ",cut.get("relay_ready",-1)," strike ",panel.strike_point," span ",panel._duration)
			previous=label
			frame_time=0
		var cam:=Battle.Motion.camera(clip,Battle.Motion.object_tick(clip,tick))
		var visible=pose.get("visible",0)
		var depth=Battle.Actors.cover_depth(pose) if not pose.is_empty() else 0.0
		var f=Battle.Motion.object_tick(clip,tick)
		var x=Battle.Motion.pose(clip,1,f,true).y if not clip.has("cover_world") else Battle.Actors.cover_column(clip,f,depth)
		var y=725.0-49*depth
		coords.store_line("%d\t%s\t%s\t%.6f\t%.6f\t%d\t%d\t%.2f\t%.2f"%[j,label,cut.get("relay",{}).get("role","solo"),visible,depth,cam,x,clamp(x*7.5+depth*336,154,1766),y])
		output.store_line("%d\t%s\t%d\t%d\t%.6f\t%d\t%.6f"%[j,label,frame_time,tick,visible,cam,phase])
		if movie or frame_time==0 or frame_time==4 or frame_time==7 or (not panel.gaining and (tick in [0,16,42,50,55,59,62,64,67,69,71,74,79,81,85,100] or (visible>0.0 and visible<1.0 and j%3==0))):
			panel.queue_redraw()
			await process_frame
			RenderingServer.force_draw(false)
			screen=root.get_texture().get_image()
			if shots==0: print("SCREEN ",screen.get_size()," ",panel.size)
			if movie:
				check(screen.save_jpg(out.path_join("%04d.jpg"%j),0.97)==OK,"save frame")
			else:
				screen.resize(960,540,Image.INTERPOLATE_LANCZOS)
				check(screen.save_png(out.path_join("%04d-%s-%03d.png"%[j,label,tick]))==OK,"save frame")
			shots+=1
		panel._process(1.0/60.0)
		j+=1
		frame_time+=1
		if panel.gaining and frame_time>40 and label=="xp":break
	output.close()
	coords.close()
	check(j>110 and j<capture_limit,"normal clock")
	check(g.serialize()==committed,"playback state")
	await view.sound.shutdown()
	print("RELAY_RENDER frames=",j," shots=",shots," checks=",checks," failures=",failures)
	quit(int(failures>0))
