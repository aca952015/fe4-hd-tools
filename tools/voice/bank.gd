extends SceneTree
## Compare the runtime index, decoded takes, credits and on-disk bytes.
const Bank = preload("res://src/campaign/audio_bank.gd")
const ROOT := "res://hd_data/audio/"


func inventory(folder: String, found: Dictionary) -> void:
	var dir := DirAccess.open(ROOT+folder)
	if dir==null:
		push_error("Missing folder "+folder)
		return
	for child in dir.get_directories():
		inventory(folder+"/"+child,found)
	for name in dir.get_files():
		if name.get_extension().to_lower()=="ogg":
			found[folder+"/"+name] = true


func _initialize() -> void:
	var bank := Bank.new()
	if not bank.load_index(""):
		quit(1)
		return
	var manifest: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(OS.get_cmdline_user_args()[0]))
	var files := {}
	inventory("voice",files)
	var same := 0
	var failures := 0
	for key: String in manifest:
		var path := "res://"+key
		if FileAccess.get_sha256(path)!=manifest[key]:
			push_error("Mismatched bytes: "+key)
			failures+=1
		if not key.begins_with("hd_data/audio/voice/"):
			continue
		var file := key.trim_prefix("hd_data/audio/")
		var stream := bank.stream(file)
		if not files.has(file) or not bank.voices.sizes.has(file) or stream==null or stream.get_length()<=0:
			push_error("Missing or invalid take: "+file)
			failures+=1
		else:
			same+=1
	if same!=files.size() or same!=bank.voices.sizes.size() or same!=manifest.size()-2:
		failures+=1
	print("VOICE_BANK takes=",same," tables=2 failures=",failures)
	quit(int(failures>0))
