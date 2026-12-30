extends SceneTree
## Use the runtime texture loader on a checkout or a standalone --main-pack.
## Read only. No image files or saves are exported.

const Portraits = preload("res://src/campaign/dialogue_portraits.gd")
const Art = preload("res://src/campaign/field_art.gd")
const SIZES := {"avatar":Vector2i(256,256),"bust":Vector2i(512,640)}
const ACTORS := "res://content/campaign/shared.json"
const CAST := "res://content/fe4.voices.json"

var profiles := Portraits.new()
var digest := HashingContext.new()
var seen := {}
var voices := {}
var failures := 0


func _require(ok: bool, reason: String) -> bool:
	if not ok:
		failures += 1
		if failures<=20:
			printerr("PORTRAIT_ERROR ",reason)
	return ok


func _record(key: String, value: String) -> void:
	digest.update((key+"\t"+value+"\n").to_utf8_buffer())


func _pixels(key: String, texture: Texture2D, kind: String) -> String:
	var img := texture.get_image()
	if not _require(img!=null and img.get_size()==SIZES[kind],"dimensions "+key):
		return ""
	img.clear_mipmaps()
	img.convert(Image.FORMAT_RGBA8)
	var mask := BitMap.new()
	mask.create_from_image_alpha(img,0.5)
	var area := img.get_width()*img.get_height()
	var filled := mask.get_true_bit_count()
	_require(filled>area/10 and filled<area,"empty or opaque "+key)
	var hash := HashingContext.new()
	hash.start(HashingContext.HASH_SHA256)
	hash.update(img.get_data())
	return hash.finish().hex_encode()


func _atlas(path: String) -> int:
	var book: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(path))
	var count := 0
	for kind: String in SIZES:
		for row: Dictionary in book.characters:
			var key: String = row.id+"/"+kind
			var texture := profiles.art.texture(key)
			if not _require(texture!=null,"missing "+key):
				continue
			if row.has("aliasOf"):
				var target: String = row.aliasOf+"/"+kind
				_require(profiles.art.aliases.get(key)==target and texture==profiles.art.texture(target),"alias "+key)
				if row.id.begins_with("person_") and row.aliasOf.begins_with("person_"):
					var actor: int = row.id.trim_prefix("person_").hex_to_int()
					var source: int = row.aliasOf.trim_prefix("person_").hex_to_int()
					_require(voices.has(actor) and voices.get(actor)==voices.get(source),"different characters "+key+" and "+target)
				_record(key,target)
				continue
			var hash := _pixels(key,texture,kind)
			_require(not seen.has(hash),"duplicate "+key+" and "+seen.get(hash,""))
			seen[hash] = key
			_record(key,hash)
			count += 1
	return count


func _binding(label: String, picture: Dictionary, kind: String, expected := "") -> void:
	if not _require(picture.get("texture")!=null,"unbound "+label):
		return
	var profile: String = picture.get("profile","")
	if profile.is_empty():
		# A user-provided override has no atlas profile. Compare its original
		# bytes, since overrides do not have to match the atlas dimensions.
		var path: String = picture.get("path","")
		if not _require(not path.is_empty() and FileAccess.file_exists(path),"missing override "+label):
			return
		profile = path+"@"+FileAccess.get_sha256(path)
	else:
		_require(profile.ends_with("/"+kind) and (expected.is_empty() or profile==expected),"wrong profile "+label+" "+profile)
	_record(label,profile)


func _initialize() -> void:
	digest.start(HashingContext.HASH_SHA256)
	profiles.setup(null)
	var cast: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(CAST))
	var actors: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(ACTORS)).actors
	for key: String in cast.voices:
		for id in cast.voices[key].actors:
			voices[int(id)] = key
	var main := _atlas(Art.PORTRAITS)
	var side := _atlas(Art.GAIDEN)
	var classes: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(Portraits.INDEX)).classes
	var dialogue := 0
	for kind: String in SIZES:
		for actor: Dictionary in actors.values():
			var direct: String = actor.key+"/"+kind
			var expected: String = direct if actor.kind!="generic" or profiles.art.regions.has(direct) else ""
			_binding("actor "+direct,profiles.unit_view(actor.id,-1,kind,actor),kind,expected)
		for job: String in classes:
			var spec := {"job":job.get_slice(":",0),"sex":job.get_slice(":",1)}
			_binding("class "+job+"/"+kind,profiles.unit_view(-1,-1,kind,spec),kind,classes[job]+"/"+kind)
		for code: String in cast.speakers:
			if code.is_valid_int() or code in profiles.COUNTERS:
				_binding("speaker "+code+"/"+kind,profiles.view(code,kind),kind)
				dialogue += 1
	_require(main>0 and side>0 and not actors.is_empty() and not classes.is_empty() and dialogue>0,"empty catalogue")
	print("PORTRAITS main=",main," side=",side," aliases=",profiles.art.aliases.size(),
		" actors=",actors.size()," classes=",classes.size()," speakers=",dialogue/2,
		" sha256=",digest.finish().hex_encode()," failures=",failures)
	quit(int(failures>0))
