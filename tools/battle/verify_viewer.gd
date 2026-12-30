extends SceneTree
## Run against the source project and its compact ZIP. A pointer to a
## relocated spell page can change, so compare the referenced bytes.

func _initialize() -> void:
	_verify.call_deferred()


func _verify() -> void:
	var viewer = load("res://tools/battle/preview.tscn").instantiate()
	root.add_child(viewer)
	viewer.set_process(false)
	var cache := {}
	var stream := HashingContext.new()
	stream.start(HashingContext.HASH_SHA256)
	var frames := 0
	var records: int = viewer.presentation.all_records().size()
	for index in records:
		for mirror in [false,true]:
			viewer.mirror = mirror
			viewer.cinematic = true
			if not viewer.select_page(0,true,index) or viewer.duel.index!=index or viewer.total!=viewer.duel.ticks:
				push_error("Incomplete battle recording "+str(index+1))
				quit(1)
				return
			stream.update(JSON.stringify(viewer.markers).to_utf8_buffer())
			for clip: Dictionary in viewer.clips:
				for tick in clip.ticks:
					var a: Vector4i = viewer.Motion.pose(clip,0,tick,true)
					var b: Vector4i = viewer.Motion.pose(clip,1,tick,true)
					var m: Vector3i = viewer.Actors.Magic.sample(clip,tick)
					stream.update(PackedInt32Array([viewer.Motion.camera(clip,tick),a.x,a.y,a.z,a.w,
						b.x,b.y,b.z,b.w,int(m.x>=0),m.z]).to_byte_array())
					if m.x>=0:
						var key := Vector2i(m.x,m.y)
						if not cache.has(key):
							var page: PackedByteArray = viewer.Actors.Magic._page(m.x)
							var bounds: Vector2i = viewer.Actors.Magic.FIELD
							var end := m.y+2+4*page.decode_u16(m.y)+bounds.x*bounds.y
							var digest := HashingContext.new()
							digest.start(HashingContext.HASH_SHA256)
							digest.update(page.slice(m.y,end))
							cache[key] = digest.finish()
						stream.update(cache[key])
					frames += 1
	print("VIEWER_REPLAYS ",records*2," ",frames," ",stream.finish().hex_encode())
	quit()
