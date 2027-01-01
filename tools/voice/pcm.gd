extends SceneTree
## Write interleaved samples from Godot's mixer for one bounded batch of voices.
const Bank = preload("res://src/campaign/audio_bank.gd")


func _initialize() -> void:
	var bank := Bank.new()
	if not bank.load_index(""):
		quit(1)
		return
	var folder := OS.get_cmdline_user_args()[0]
	var keys := FileAccess.get_file_as_string(folder.path_join("keys.txt")).split("\n",false)
	var out := FileAccess.open(folder.path_join("index.tsv"),FileAccess.WRITE)
	var pack := FileAccess.open(folder.path_join("samples.pcm"),FileAccess.WRITE)
	var rate := roundi(AudioServer.get_mix_rate())
	if not out or not pack:
		quit(1)
		return
	for file in keys:
		var stream := bank.stream(file)
		if stream==null:
			quit(1)
			return
		var player := stream.instantiate_playback()
		player.start()
		var data := player.mix_audio(1.0,roundi(stream.get_length()*rate)+128)
		player.stop()
		pack.store_buffer(data.to_byte_array())
		out.store_line("%s\t%d\t%d"%[file,data.size(),rate])
	pack.close()
	out.close()
	print("VOICE_PCM count=",keys.size()," rate=",rate)
	quit()
