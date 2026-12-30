extends RefCounted
## A small effect-only mixer for the standalone viewer. Consume the same
## native ticks and Ogg assets as the campaign, including skipped ticks at 3x.
const Sounds = preload("res://src/campaign/battle_sounds.gd")
const Signals = preload("res://src/campaign/battle_signals.gd")
const MIX := "res://content/campaign/sfx_mix.json"
const FOLDER := "res://hd_data/audio/"
const CUES := [Sounds.SEAL,Sounds.CRITICAL,Sounds.HIT,Sounds.HEAVY,Sounds.BLOCK]
const VOICES := 6
var muted := false
var _mix := {}
var _streams := {}
var _player: AudioStreamPlayer
var _mixer: AudioStreamPlaybackPolyphonic
var _voices := PackedInt64Array()
var _next := 0


static func file(id: int) -> String:
	return "sfx/battle/sfx_bat_b%02X_p2_%02X.ogg" % [id>>8,id&255]


func setup(panel: Control) -> void:
	muted = "--muted" in OS.get_cmdline_user_args()
	var table = JSON.parse_string(FileAccess.get_file_as_string(MIX))
	if not table is Dictionary:
		return
	for id: int in CUES:
		var path := file(id)
		var data := FileAccess.get_file_as_bytes(FOLDER+path)
		if not table.has(path) or data.size()!=table[path][0]:
			push_error("战斗音效文件不完整 "+path)
			continue
		var stream := AudioStreamOggVorbis.load_from_buffer(data)
		if stream:
			stream.loop = false
			_streams[id] = stream
			_mix[id] = float(table[path][1])*0.001
	# There is no background music in the viewer. Starting the output
	# driver after a long silent spell can block the impact for 25–27 ms.
	# Keep one mixer alive. Its empty channels produce no samples.
	var mixer := AudioStreamPolyphonic.new()
	# A stopped channel can take one audio buffer to release. Reserve
	# those slots across a cut, but keep at most six active voices.
	mixer.polyphony = 2*VOICES
	_player = AudioStreamPlayer.new()
	_player.stream = mixer
	_voices.resize(VOICES)
	_voices.fill(-1)
	panel.add_child(_player)


func prepare() -> void:
	if muted or _mixer or not _player or not _player.is_inside_tree() or not _player.stream:
		return
	_player.play()
	_mixer = _player.get_stream_playback()


func stop() -> void:
	for voice in _voices:
		if voice>=0 and _mixer.is_stream_playing(voice):
			_mixer.stop_stream(voice)
	_voices.fill(-1)
	_next = 0


func toggle() -> void:
	muted = not muted
	if muted:
		stop()


func shutdown() -> void:
	if not _mixer:
		return
	stop()
	var pending: WeakRef = weakref(_mixer)
	_mixer = null
	_player.stop()
	_player.stream = null
	# The driver releases the last playback on the following mix.
	var deadline := Time.get_ticks_msec()+250
	while pending.get_ref()!=null and Time.get_ticks_msec()<deadline:
		await _player.get_tree().process_frame


func effect(id: int, volume: float) -> void:
	prepare()
	if muted or not _mixer or not _streams.has(id):
		return
	var voice := _voices[_next]
	if voice>=0 and _mixer.is_stream_playing(voice):
		_mixer.stop_stream(voice)
	_voices[_next] = _mixer.play_stream(_streams[id],0.0,linear_to_db(0.8*volume*_mix[id]))
	_next = (_next+1)%VOICES


static func _crossed(start: float, end: float, tick: int) -> bool:
	return start<tick and tick<=end if end>=start else start<tick or tick<=end


func strike(clip: Dictionary, at: int, from: float, to: float, damage: int,
		critical: bool, blocked := false) -> void:
	if muted or clip.dodge>=0 or clip.support:
		return
	if _crossed(from,to,at+clip.contact):
		var id := Sounds.HEAVY if critical else Sounds.HIT
		effect(Sounds.BLOCK if blocked or damage==0 else id,0.65 if blocked else 0.46)
	if critical and not blocked and _crossed(from,to,at+Sounds.critical_tick(clip)):
		effect(Sounds.CRITICAL,0.60)


func equipment(view, start: float) -> void:
	if muted:
		return
	prepare()
	if not view.beats.is_empty() and view.beats[-1].key=="relic" and (
			_crossed(start,view.cursor,view.begin-Signals.INTRO)):
		effect(Sounds.SEAL,0.65)
	if view.can_block:
		strike(view.clip,view.begin,start,view.cursor,view.cue.damage,view.cue.critical,view.block)


func battle(clips: Array, start: float, end: float) -> void:
	prepare()
	for clip: Dictionary in clips:
		var critical := str(clip.path).right(1).to_upper() in ["B","D"]
		strike(clip,clip.begin,start,end,clip.damage,critical)
