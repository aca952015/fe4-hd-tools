extends RefCounted
## The route is read-only. Every operation is paired with its pre-action
## checkpoint. The native chapter end save is the independent final oracle.

const Numbers = preload("res://src/core/json_util.gd")
const CHAPTERS := ["00","01","02","03","04","05","g1","06","g2","07","g3","08","09","10","11"]

var folder := ""
var chapters := []
var error := ""
var first := 0
var last := CHAPTERS.size()-1
var timeline := []
var checks := []
var inspections := []
var orders := []
var entry := {}
var previous_save := ""


func _fail(message: String) -> bool:
	error = message
	return false


func _decode(doc: String) -> Variant:
	return Numbers.normalize_ints(JSON.parse_string(doc))


func open(path: String, start: String, finish: String) -> bool:
	folder = path
	first = CHAPTERS.find(start)
	last = CHAPTERS.find(finish)
	if first<0 or last<first:
		return _fail("章节范围错误，请用 00 到 11 或 g1、g2、g3")
	var file := folder.path_join("index.json")
	if not FileAccess.file_exists(file):
		return _fail("未找到手柄路线目录 "+file)
	var index = _decode(FileAccess.get_file_as_string(file))
	if not index is Dictionary or index.get("game")!="FE4-HD" or index.get("schema")!=1 or index.get("mode")!="extended" or index.get("extended_version")!=3:
		return _fail("需要扩展模式的手柄路线")
	if not index.get("chapters") is Array or index.chapters.size()!=CHAPTERS.size():
		return _fail("需要完整的 15 章目录")
	chapters = index.chapters
	for i in range(maxi(0,first-1),last+1):
		var c = chapters[i]
		if not c is Dictionary or c.get("id")!=CHAPTERS[i] or c.get("zip")!=CHAPTERS[i]+".zip":
			return _fail("目录顺序或文件名不符 "+CHAPTERS[i])
		if not c.has_all(["save_sha256","turns","inspections","rewinds","commands","steps","arena_wins","arena_gold"]) or c.get("previous")!=("" if i==0 else CHAPTERS[i-1]):
			return _fail("章节元数据不完整 "+c.id)
		var zip := folder.path_join(c.zip)
		if not FileAccess.file_exists(zip) or FileAccess.get_sha256(zip)!=c.get("sha256"):
			return _fail("章节包缺失或校验失败 "+c.id)
	if first>0:
		var prior: Dictionary = chapters[first-1]
		var z := ZIPReader.new()
		if z.open(folder.path_join(prior.zip))!=OK:
			return _fail("无法读取上章存档")
		previous_save = z.read_file("chapter-end.json").get_string_from_utf8()
		z.close()
		if previous_save.is_empty() or previous_save.sha256_text()!=prior.save_sha256:
			return _fail("上章存档校验失败")
	return chapter(first)


func chapter(i: int) -> bool:
	entry = chapters[i]
	var z := ZIPReader.new()
	var file := folder.path_join(entry.zip)
	if FileAccess.get_sha256(file)!=entry.sha256 or z.open(file)!=OK:
		return _fail("无法打开章节包 "+entry.id)
	if z.read_file("chapter-end.json").get_string_from_utf8().sha256_text()!=entry.save_sha256:
		z.close()
		return _fail("章末存档摘要不符 "+entry.id)
	var data := {}
	for id in ["timeline","checks","inspect","commands"]:
		var rows = _decode(z.read_file(id+".json").get_string_from_utf8())
		if not rows is Array:
			z.close()
			return _fail("章节数据错误 "+id)
		data[id] = rows
	z.close()
	timeline = data.timeline
	checks = data.checks
	inspections = data.inspect
	orders = data.commands
	if timeline.size()!=entry.steps or checks.size()!=timeline.size() or inspections.size()!=entry.inspections or orders.size()!=entry.commands:
		return _fail("步骤或检查点数量不符 "+entry.id)
	# Validate the journal before sending input. Undo entries remove real
	# committed moves. Inspections and cursor movement add no game orders.
	var history := []
	var seen := 0
	var rewinds := 0
	for step in timeline.size():
		var line = timeline[step]
		var state = checks[step]
		if not line is Array or line.size()!=2 or not state is Array or state.size()!=3 or state[1]!=history.size():
			return _fail("检查点序号不符 "+str(step+1))
		match line[0]:
			"act":
				var q = line[1]
				if not q is Array or q.size() not in [5,6] or not q[0] is String or not q[1] is int or not q[2] is String or not q[3] is String or not q[4] is int:
					return _fail("指令内容错误 "+str(step+1))
				if q.size()==6 and (not q[5] is Array or not q[5].all(_valid_level)):
					return _fail("升级选择超出规则 "+str(step+1))
				history.append(q)
			"inspect":
				if seen>=inspections.size() or not inspections[seen] is Dictionary or inspections[seen].get("id")!=line[1] or inspections[seen].get("chapter_index")!=history.size():
					return _fail("查看角色与步骤不符 "+str(step+1))
				seen += 1
			"undo":
				if not line[1] is int or line[1]<1 or line[1]>history.size():
					return _fail("悔棋步数不符 "+str(step+1))
				history.resize(history.size()-line[1])
				rewinds += 1
			_:
				return _fail("未知操作 "+str(step+1))
	if history!=orders or seen!=inspections.size() or rewinds!=entry.rewinds:
		return _fail("有效指令与路线不符 "+entry.id)
	return true


static func _valid_level(value: Variant) -> bool:
	if value is int:
		return value>=0 and value<=2
	return value is Array and value.size()==2 and value[0] is int and value[1] is int and (
		value[1]>=0 and value[1]<=value[0] and value[0]<=2)
