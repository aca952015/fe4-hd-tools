extends SceneTree
const Mixer=preload("res://src/campaign/audio_mixer.gd")
var game:=Mixer.new()
var starts:=0
var ends:=0
var fails:=0
var capture:=AudioEffectCapture.new()
var vc:=AudioEffectCapture.new()
var peak:=0.0
var overs:=0
var vpeak:=0.0
var audible:=0
var got:=0


func _initialize(): _run.call_deferred()


func drain():
	var buf:=capture.get_buffer(capture.get_frames_available())
	var vbuf:=vc.get_buffer(vc.get_frames_available())
	for q:Vector2 in vbuf:
		vpeak=maxf(vpeak,maxf(absf(q.x),absf(q.y)))
	for q:Vector2 in buf:
		var a:=maxf(absf(q.x),absf(q.y))
		peak=maxf(peak,a)
		if a>1.0:overs+=1
		if a>0.001:audible+=1
		got+=1


func _run():
	root.add_child(game)
	if not game.bank.load_index(""):
		quit(1)
		return
	game.dub.started.connect(func(_name,_file):starts+=1)
	game.dub.finished.connect(func():ends+=1)
	for pair in [[vc,"Voice"],[capture,"Master"]]:
		pair[0].buffer_length=2.0
		AudioServer.add_bus_effect(AudioServer.get_bus_index(pair[1]),pair[0])
	await create_timer(0.15).timeout
	var path:=OS.get_cmdline_user_args()[0]
	var sample_rate:float=AudioServer.get_mix_rate()
	print("MIX sample=",sample_rate," voice_bus=",game.dub.bus)
	var entries=FileAccess.get_file_as_string(path.path_join("live.tsv")).split("\n",false)
	var clipped:=0
	for txt in entries:
		var data=txt.split("\t")
		var level=data[0].to_int()
		var file:String=data[1]
		var expected:float=game.bank.stream(file).get_length()
		var event:String=data[2]
		if event=="battle_cutin":event="battle"
		game.levels({"voice_volume":level})
		peak=0.0
		overs=0
		vpeak=0.0
		got=0
		audible=0
		capture.clear_buffer()
		vc.clear_buffer()
		var stamp:=Time.get_ticks_msec()
		var prev:=starts
		game.dub.speak(game.bank,event,[file])
		var played:=0.0
		var duration:=game.dub.duration
		while game.dub.category!="" and (Time.get_ticks_msec()-stamp)<(duration+2.5)*1000:
			drain()
			played=maxf(played,game.dub.get_playback_position())
			await process_frame
		var wall:float=(Time.get_ticks_msec()-stamp)*0.001
		await create_timer(0.055).timeout
		drain()
		var ok:=starts==prev+1 and ends==starts and got>=1 and audible>0 and absf(duration-expected)<0.003 and played>=duration-0.18 and capture.get_discarded_frames()==0 and vc.get_discarded_frames()==0
		if not ok:fails+=1
		if peak>1.0:clipped+=1
		var line="%d\t%s\t%.6f\t%.6f\t%d\t%.4f\t%.4f\t%.4f\t%d\t%d"%[level,file,peak,vpeak,overs,wall,played,duration,got,int(ok)]
		print("LIVE_CLIP ",line)
	for bus in ["Voice","Master"]:
		var idx=AudioServer.get_bus_index(bus)
		AudioServer.remove_bus_effect(idx,AudioServer.get_bus_effect_count(idx)-1)
	print("LIVE_MIX started=",starts," ended=",ends," over=",clipped," failures=",fails)
	await game.shutdown()
	quit(int(fails>0 or clipped>0 or starts==0))
