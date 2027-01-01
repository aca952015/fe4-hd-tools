extends "res://tests/test_voice_playback.gd"
## Resolve every scripted child/substitute combination with both subtitle languages.
## Toggle the remaining children separately so unrelated substitutions cannot leak.

func _run()->void:
	view = load(ProjectSettings.get_setting("application/run/main_scene")).instantiate()
	root.add_child(view)
	current_scene = view
	panel=view.director
	g=panel.game
	sound=view.sound
	clips=sound.bank.voices
	var probe:=Game.new()
	probe.library.boards=view.library.boards
	var data: Dictionary=JSON.parse_string(FileAccess.get_file_as_string(Bank.INDEX))
	var seen:={}
	var interactions:=0
	panel.game=probe
	for i in range(6,12):
		check(probe.configure(view.library.boards[i]),"configure")
		probe.reset_state()
		var slots:={}
		for c in range(50,64):
			var pair:="%s／%s"%[probe.data.actors[str(c)].name,probe.data.actors[str(probe.slot_of(c))].name]
			slots[c]=pair
		for tag:String in data.story:
			var source:Dictionary=data.story[tag]
			if not source.has("watch_children"):continue
			var id:String=source.dialogue_id
			if not probe.data.dialogue.has(id):continue
			var n:int=tag.right(3).to_int()
			var raw:String=probe.data.dialogue[id].lines[n].content
			var needed:=[]
			for c:int in slots:
				if slots[c] in raw:needed.append(c)
			check(needed==source.watch_children.map(func(x):return int(x)),"match original name references "+tag+" "+str(needed))
			check(int(pow(2,needed.size()))==source.cast_variants.size()+1,"all combinations supplied "+tag)
			for mask in (1<<needed.size()):
				var keys:=PackedStringArray()
				var names:=[]
				for p in needed.size():
					var alt:bool=bool(mask & (1<<p))
					names.append(slots[needed[p]].split("／")[int(alt)])
					if alt:keys.append(str(needed[p]))
				var file:String=source.file if not mask else source.file.trim_suffix(".ogg")+"__sub_"+"_".join(keys)+".ogg"
				for others in [false,true]:
					probe.s.permanent.clear()
					for c in range(50,64):
						if (c in needed and not (str(c) in keys)) or (c not in needed and others):
							probe.s.permanent[str(c-28)]=true
					for lang in [0,1]:
						panel.preferences=Preferences.defaults().merged({"language":lang},true)
						var pages:Array=panel._bubbles(id,"",{},-1)
						var act:Array=pages.filter(func(pg):return pg.row==n and pg.subpage==0)
						if not check(not act.is_empty(),tag+" missing page"):continue
						var files:Array=clips.story(act[0])
						check(files==[file],"chosen "+file+" got "+str(files))
						var printed:=""
						for pg:Dictionary in pages:
							if pg.row==n:printed+="".join(pg.lines)
						for who:String in names:
							check(who in printed,"caption "+tag+" "+who+" "+printed)
						if not seen.has(file):
							var stream=sound.bank.stream(file)
							check(stream and stream.get_length()>0.04,"stream "+file)
							seen[file]=0
						seen[file] |= 1 << (2*int(others)+lang)
						interactions+=1
	var expected:=0
	for row:Dictionary in data.story.values():
		if row.has("watch_children"):
			expected+=1+row.get("cast_variants",{}).size()
	check(expected>0 and seen.size()==expected,"every cast recording reached")
	check(seen.values().all(func(bits):return bits==15),"both languages and unrelated family choices")
	print("CAST_MATRIX recordings=",seen.size()," interactions=",interactions," checks=",checks," failures=",failures)
	panel.game=g
	await sound.shutdown()
	quit(int(failures>0))
