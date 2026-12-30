"""Check a distributed camera book against the original paired still cache.

Read the ZIPs as data. Decode the lossless atlas and the compact traces as
the offline viewer does, without requiring a browser, a ROM or Godot.
"""
import argparse
import base64
from collections import defaultdict
import csv
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile
import zlib

import numpy as np
from PIL import Image

from camera_book import ROOT, photos, representatives, rgb565, shortcuts
from camera_matrix import load_reference


def require(ok, message):
    if not ok:
        raise ValueError(message)


def literal(text, name):
    start = text.index('const '+name+'=') + len(name) + 7
    return json.loads(text[start:text.index(';\n', start)])


def pictures(folder, book, leaders, overview):
    side, width = book['size'], book['width']
    require((side, width) == (8, 2048), 'Unsupported atlas layout')
    raw = zlib.decompress(base64.b64decode(book['map']))
    ids = np.frombuffer(raw, 'u1').reshape(book['count'], 14, 64, 3).astype(np.uint32)
    cells = ids[..., 0] + (ids[..., 1] << 8) + (ids[..., 2] << 16)
    require(cells.max() < book['tiles'], 'Atlas address out of range')
    pages = []
    for encoded in book['tex']:
        with Image.open(BytesIO(base64.b64decode(encoded))) as page:
            data = np.asarray(page).reshape(-1, side, width//side, side, 3)
            pages.append(data.transpose(0, 2, 1, 3, 4).reshape(-1, side, side, 3))
    tiles = np.concatenate(pages)
    count = 0
    require(set(map(int, book['cases'])) == set(leaders), 'Missing or extra photo example')
    for key, (times, indices) in book['cases'].items():
        row = leaders[int(key)]
        require(len(indices) == len(times) and (times == row['pics'] or overview and times == [0]),
                'Wrong keyframes for N'+key)
        for tick, frame, source in zip(times, indices, photos(folder, row, times)):
            pair = tiles[cells[frame]].transpose(0, 2, 1, 3, 4).reshape(112, 512, 3)
            require(np.array_equal(pair, rgb565(source)), f'Picture mismatch N{key} at {tick}')
            count += 1
    return count


def traces(text, expected, part, assigned):
    records = json.loads(zlib.decompress(base64.b64decode(literal(text, 'RAW'))))
    seen = set()
    for row in records:
        key = row['id']
        require(key not in seen and key in expected, f'Duplicate or unknown N{key}')
        seen.add(key)
        for path in row['x']:
            for n in range(2, len(path)):
                path[n] += path[n-2]
        original = expected[key]
        require(all(row.get(k) == v for k, v in original.items() if k not in ('pics', 'g')),
                f'Trace or label mismatch N{key}')
        if part>0:
            require(row['vol'] == f'{part:02d}', f'Wrong volume for N{key}')
        elif part==0:
            assigned[int(row['vol'])][key] = original
    require(seen == set(expected), 'Incomplete condition list')


def verify(folder, reference):
    report = json.loads((folder/'publication.json').read_text())
    summary, references = load_reference(reference)
    require(not summary['failed'] and report['version'] == summary['sha256'], 'Wrong matrix version')
    rows = json.loads((folder/'catalogue.json').read_text())
    shortcuts(rows)
    require(len(rows) == report['cases'] == summary['cases'] and
            len(representatives(rows)) == report['shots'] == summary['shots'] and
            len({r['v'] for r in rows}) == summary['variants'], 'Incomplete catalogue')
    for n, (r, ref) in enumerate(zip(rows, references), 1):
        require((r['id'],r['c'],r['v'],r['t'],r['n']) == (n,ref[6],ref[8],ref[1],ref[3]),
                f'Catalogue / ROM reference mismatch N{n}')
    del references
    expected = {r['id']:r for r in rows}
    assigned = defaultdict(dict)
    volumes = report['volumes']
    tables = {'shots.csv': report['shots'], 'conditions.csv': report['cases'],
              'counter.csv': report['pairs'], 'volumes.csv': len(volumes)}
    files = ['FE4-HD-Camera-00.zip', *(v['file'] for v in volumes)]
    if report['separate_tables']:
        files.append('FE4-HD-Camera-CSV.zip')
    total = 0
    covered = set()
    for part, name in enumerate(files):
        target = folder/'books'/name
        require(target.stat().st_size <= 9_880_000, name+' exceeds attachment budget')
        with ZipFile(target) as archive:
            for filename in archive.namelist():
                if filename.endswith('.csv'):
                    require(archive.read(filename) == (folder/filename).read_bytes(), filename+' changed')
                    with (folder/filename).open(encoding='utf-8-sig', newline='') as stream:
                        reader = csv.reader(stream)
                        width = len(next(reader))
                        count = 0
                        for row in reader:
                            require(len(row) == width, 'Missing CSV field in '+filename)
                            if filename == 'conditions.csv':
                                require(row[30] == '0', 'Camera difference at '+row[2])
                            if filename == 'counter.csv':
                                require(row[9] == row[10], 'Counter timing mismatch at '+row[1])
                            count += 1
                        require(count == tables.pop(filename), 'Row count for '+filename)
            if name.endswith('-CSV.zip'):
                continue
            text = archive.read(target.stem+'.html').decode()
        meta = literal(text, 'META')
        require(meta['version'] == report['version'] and meta['part'] == part, 'Wrong edition '+name)
        group = assigned[part] if part else expected
        traces(text, group, part, assigned)
        leaders = {r['id']:r for r in representatives(group.values())}
        count = pictures(folder, literal(text, 'BASE'), leaders, not part)
        if part:
            v = volumes[part-1]
            shots = {r['c'] for r in leaders.values()}
            require(not shots.intersection(covered), 'Duplicate shot across volumes')
            require((len(shots), len(group), count, target.stat().st_size) ==
                    (v['shots'], v['conditions'], v['images'], v['bytes']), 'Volume totals for '+name)
            covered.update(shots)
            total += count
        print(name, len(leaders), 'shots', count, 'paired frames', flush=True)
    require(len(covered) == report['shots'] and total == report['keyframes'] and not tables,
            'Incomplete publication')
    print('CAMERA_BOOK', len(covered), 'shots', len(expected), 'conditions', total, 'paired frames')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('catalogue', type=Path)
    parser.add_argument('--reference', type=Path, default=ROOT/'validation/battle/camera_matrix.json')
    args = parser.parse_args()
    verify(args.catalogue, args.reference)
