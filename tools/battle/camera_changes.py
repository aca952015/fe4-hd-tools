"""Build a three-column replay of the six camera controls.

Compare the original recording with two real Godot projects. The older
project may diverge. Only publish if the new one passes the ROM audit.
"""
import argparse
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import numpy as np

import camera_book as book
import camera_matrix as matrix
import camera_playback as playback
from camera_survey import Shot, catalog
from verify_camera_book import literal, pictures, require


EXAMPLES = {
    '3702-2-AA-45-31-1-25-25-0-0': ('飞斧回手', '左侧接住投斧后再次投掷。观察第一次横移和第二击落点。'),
    '3c04-2-Am-62-49-0-25-25-0-0': ('回避后收招', '弓手反击落空。观察右侧人物如何退步并回到待机姿势。'),
    '3c3c-1-Am-62-62-0-25-25-0-0': ('反击后停镜', '双方各施法一次。反击落空后检查是否多出一段移镜。'),
    '130e-1-AMa-62-1-1-25-25-0-0': ('连攻后换边', '左侧第二次施法落空，右侧反击。观察第三击入镜的位置。'),
    '3c80-2-MaM-62-15-1-25-25-0-0': ('魔法剑反击', '右侧以火焰之剑反击。观察左侧再次施法时的站位。'),
    '3c37-2-MAM-62-45-0-25-25-0-0': ('连续回避', '左侧先回避、再受击、再回避。观察第三击前人物与镜头的起点。'),
}


def differences(original, previous):
    """Compare only live ticks. Mark a missing tail separately from drift."""
    end = min(len(original), len(previous))
    require(end > 0, 'Empty battle')
    delta = np.abs(original[:end].astype(np.int32) - previous[:end, :3])
    peak = delta.max(axis=0).tolist()
    changed = np.flatnonzero(delta.any(axis=1))
    first = end if len(original) != len(previous) else None
    largest = None
    if changed.size:
        first = int(changed[0])
        largest = int(np.argmax(delta[:, 2] if peak[2] else delta.max(axis=1)))
    return peak, [first, largest]


def measure(args, project, folder, roles, cases):
    folder.mkdir()
    manifest, prefix = folder/'inputs.json', folder/'tracks'
    matrix.inputs(manifest, roles, cases)
    matrix.godot(manifest, prefix, engine=args.godot, project=project)
    return matrix.tracks(prefix, cases, args.cache)


def compare(args, folder, roles, cases):
    old = measure(args, args.before, folder/'old', roles, cases)
    new = measure(args, matrix.ROOT, folder/'new', roles, cases)
    entries, jobs = [], [[], []]
    for (_, _, _, prior, _, previous), (trial, ref, obs, orders, rom, current) in zip(old, new):
        require(bool(prior) and bool(orders), 'Missing HD action '+trial.key)
        recorded = matrix.reference(trial, roles, rom, [], obs['events'], *ref[6:])
        require(json.loads(matrix.compact(recorded)) == ref, 'Unexpected original '+trial.key)
        faults = matrix.audit(trial, obs, orders, current, rom, [])
        require(not faults, f'New HD diverges from ROM: {trial.key} {faults}')
        peak, jumps = differences(rom, previous)
        lengths = [len(rom), len(previous), len(current)]
        ticks = list(range(max(lengths)))
        values = []
        for track in (rom, previous, current):
            values.append(track[:, :3].tolist() + [[None]*3]*(len(ticks)-len(track)))
        for tasks, sequence, length in zip(jobs, (prior, orders), lengths[1:]):
            require(sum(o[7] for o in sequence) == length, 'Unexpected shortened playback')
            tasks.append(dict(id=len(tasks)+1, t=ref[1], n=len(rom), p=length, pics=ticks))
        events = []
        for mark, order in zip(trial.word, orders):
            side = '左' if bool(trial.left) != mark.islower() else '右'
            hit = order[5] < 0
            events.append([order[1]+order[4 if hit else 5], side+('侧命中' if hit else '侧攻击落空')])
        title, caption = EXAMPLES[trial.key]
        entries.append(dict(title=title, caption=caption, key=trial.key, d=trial.distance,
                            hand='左' if trial.left else '右',
                            gear=[book.NAMES[trial.weapon], book.NAMES[trial.other]],
                            lengths=lengths, events=events, jumps=jumps, frames=[], values=values, peak=peak))
    require(len(entries) == len(EXAMPLES), 'Missing camera controls')
    atlas = book.Pictures()
    for tasks, name, project in zip(jobs, ('old','new'), (args.before, matrix.ROOT)):
        book.render(args, folder/name, tasks, project)
        for entry, row in zip(entries, tasks):
            frames = book.photos(folder/name, row, row['pics'])
            entry['frames'].append([atlas.add(frame) for frame in frames])
    return entries, jobs, atlas.pack()


def export(output, folder, entries, jobs, data):
    table = folder/'frames.csv'
    with table.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['案例','输入编号','帧'] + [tag+column for tag in ('原版','旧版','新版')
                                              for column in ('左角色X','右角色X','镜头X')])
        for i, entry in enumerate(entries, 1):
            for tick, coords in enumerate(zip(*entry['values'])):
                writer.writerow([i, entry['key'], tick, *coords[0], *coords[1], *coords[2]])
    template = Path(__file__).with_suffix('.html').read_text(encoding='utf-8')
    total = sum(row['lengths'][0] for row in entries)
    html = (template.replace('__TOTAL__', f'{total:,}').replace('__PIX__', matrix.compact(data))
            .replace('__CASES__', matrix.compact(entries).replace('<', r'\u003c')))
    output.parent.mkdir(parents=True, exist_ok=True)
    # Check the actual compressed pages, frame indices and coordinates before publication.
    with TemporaryDirectory(dir=output.parent) as tmp:
        target = Path(tmp)/output.name
        size = book.archive(target, html, {table:output.stem+'.csv'})
        with ZipFile(target) as archive:
            saved = archive.read(output.stem+'.html').decode()
            require(archive.read(output.stem+'.csv') == table.read_bytes(), 'CSV mismatch')
        require(literal(saved, 'entries') == entries, 'Timeline mismatch')
        atlas = literal(saved, 'pix')
        for k, name in enumerate(('old', 'new')):
            expected = {row['id']:row for row in jobs[k]}
            atlas['cases'] = {str(i):[row['pics'], entries[i-1]['frames'][k]] for i,row in expected.items()}
            pictures(folder/name, atlas, expected, False)
        target.replace(output)
    print('Verified', len(entries), 'controls,', total, 'original frames,', size, 'bytes')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sources', type=Path)
    parser.add_argument('core', type=Path)
    parser.add_argument('before', type=Path, help='earlier Godot project with camera_review.gd')
    parser.add_argument('output', type=Path, help='new ZIP with an HTML viewer and CSV')
    parser.add_argument('--godot', default='godot')
    parser.add_argument('--cache', type=Path, help='reuse camera_survey recordings')
    args = parser.parse_args()
    if args.output.suffix.lower() != '.zip' or args.output.exists():
        parser.error('Choose a new ZIP file')
    if not (args.before/'tools/battle/camera_review.gd').is_file():
        parser.error('Missing camera_review.gd in the earlier project')
    roles, _ = catalog(args.sources)
    _, rows = matrix.load_reference(matrix.ROOT/'validation/battle/camera_controls.json')
    index = {row[0]:row for row in rows}
    cases = {Shot(*index[key][1]):index[key] for key in EXAMPLES}
    with TemporaryDirectory() as temp:
        folder = Path(temp)
        if args.cache is None:
            args.cache = folder/'rom'
        playback.capture(args, folder, roles, cases)
        export(args.output, folder, *compare(args, folder, roles, cases))


if __name__ == '__main__':
    main()
