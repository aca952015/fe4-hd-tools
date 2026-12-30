extends SceneTree
## Optional export step. Remove unused cells in a temporary copy of an
## atlas, preserving the dimensions, pixel values and region coordinates.


func _subset(file: String, regions: Array, output: String) -> bool:
	var atlas := Image.new()
	var source := FileAccess.get_file_as_bytes(file)
	if atlas.load_webp_from_buffer(source)!=OK:
		return false
	atlas.convert(Image.FORMAT_RGBA8)
	var kept := Image.create_empty(atlas.get_width(),atlas.get_height(),false,Image.FORMAT_RGBA8)
	for box: Array in regions:
		var cell := Rect2i(box[0],box[1],box[2],box[3])
		if not Rect2i(Vector2i.ZERO,atlas.get_size()).encloses(cell):
			return false
		kept.blit_rect(atlas,cell,cell.position)
	var data := kept.save_webp_to_buffer(false,1.0)
	# Prefer the original if it is already smaller, or if a codec
	# discarded even a transparent pixel's original RGB components.
	var decoded := Image.new()
	if data.size()>=source.size() or decoded.load_webp_from_buffer(data)!=OK or decoded.get_data()!=kept.get_data():
		data = source
	var stream := FileAccess.open(output,FileAccess.WRITE)
	return stream!=null and stream.store_buffer(data)


func _initialize() -> void:
	var manifest := OS.get_cmdline_user_args()[0]
	var sheets: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(manifest))
	for path: String in sheets:
		if not _subset("res://"+path,sheets[path],manifest.get_base_dir().path_join(path.get_file())):
			push_error("Unable to package "+path)
			quit(1)
			return
	quit()
