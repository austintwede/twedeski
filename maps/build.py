"""Makes one state's offline map files for TwedeSki: python maps/build.py UT

out/ut-map.pmtiles   roads, trails, water, land, places and peaks (OpenStreetMap, from Protomaps)
out/ut-dem.pmtiles   elevation (Mapterhorn)
out/ut-runs.json     ski runs and lifts (OpenStreetMap), by zoom-10 map square, and named peaks
out/ut.json          the state's name and where it is
"""
import datetime, json, math, os, subprocess, sys, urllib.request
from shapely.geometry import mapping, shape

code = sys.argv[1]
name = json.load(open('maps/states.json'))[code]
low = code.lower()
os.makedirs('out', exist_ok=True)
AGENT = {'User-Agent': 'offline-map-builder'}
BORDERS = 'https://raw.githubusercontent.com/PublicaMundi/MappingAPI/master/data/geojson/us-states.json'
MAP_ZOOM, DEM_ZOOM, CELL_ZOOM = 13, 11, 10


def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=240).read()


# The state and a little past its border.
borders = json.loads(get(BORDERS))
area = next(shape(f['geometry']) for f in borders['features'] if f['properties']['name'] == name)
area = area.buffer(0.15).simplify(0.03)
west, south, east, north = area.bounds
json.dump(mapping(area), open('out/region.geojson', 'w'))

# The newest map data there is.
for back in range(10):
    day = (datetime.date.today() - datetime.timedelta(days=back)).strftime('%Y%m%d')
    source = f'https://build.protomaps.com/{day}.pmtiles'
    try:
        urllib.request.urlopen(urllib.request.Request(source, method='HEAD', headers=AGENT), timeout=30)
        break
    except Exception:
        continue
else:
    sys.exit('No recent map data')


def cut(url, out, zoom):
    subprocess.run(['./pmtiles', 'extract', url, out, '--region=out/region.geojson', f'--maxzoom={zoom}'], check=True)


cut(source, f'out/{low}-map.pmtiles', MAP_ZOOM)
cut('https://download.mapterhorn.com/planet.pmtiles', f'out/{low}-dem.pmtiles', DEM_ZOOM)

# Ski runs and lifts, as the app's map keeps them, and named peaks: picked out of the state's OpenStreetMap data.
LIFTS = {'chair_lift', 'gondola', 'cable_car', 'mixed_lift', 'drag_lift', 't-bar', 'j-bar', 'platter', 'rope_tow', 'magic_carpet'}
STATE = f"https://download.geofabrik.de/north-america/us/{name.lower().replace(' ', '-')}-latest.osm.pbf"
subprocess.run(['curl', '-fsSL', '--retry', '4', '-o', 'state.osm.pbf', STATE], check=True)
subprocess.run(
    ['osmium', 'tags-filter', 'state.osm.pbf', 'w/piste:type=downhill', 'w/aerialway', 'n/natural=peak,volcano', '-o', 'found.osm.pbf', '-O'],
    check=True,
)
# Every way as a line, even ones that go all the way around.
json.dump({'attributes': {}, 'linear_tags': True, 'area_tags': False, 'exclude_tags': [], 'include_tags': []}, open('export.json', 'w'))
subprocess.run(
    ['osmium', 'export', 'found.osm.pbf', '-c', 'export.json', '-f', 'geojsonseq', '-x', 'print_record_separator=false', '-o', 'found.jsonl', '-O'],
    check=True,
)
ways = [json.loads(line) for line in open('found.jsonl', encoding='utf8')]


def cell(lat, lon):
    n, s = 2 ** CELL_ZOOM, math.sin(math.radians(lat))
    return f'{CELL_ZOOM}/{int((lon + 180) / 360 * n)}/{int((0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n)}'


def meters(text):
    try:
        return round(float(str(text).split()[0].replace(',', '')))
    except (ValueError, IndexError):
        return None


peaks = []
cells = {}
for way in ways:
    shape_of, tags = way['geometry'], way['properties']
    if shape_of['type'] == 'Point':
        if tags.get('natural') in ('peak', 'volcano') and tags.get('name'):
            lon, lat = shape_of['coordinates']
            peaks.append([round(lon, 5), round(lat, 5), tags.get('name:en') or tags['name'], meters(tags.get('ele'))])
        continue
    if shape_of['type'] != 'LineString' or len(shape_of['coordinates']) < 2:
        continue
    line = [[round(lon, 5), round(lat, 5)] for lon, lat in shape_of['coordinates']]
    if 'aerialway' in tags:
        if tags['aerialway'] not in LIFTS:
            continue
        item = {'k': 'lift', 'n': tags.get('name', ''), 'c': line}
    elif tags.get('piste:type') == 'downhill':
        item = {'k': 'run', 'd': tags.get('piste:difficulty', ''), 'n': tags.get('piste:name') or tags.get('name', ''), 'c': line, 'a': int(tags.get('area') == 'yes')}
    else:
        continue
    middle = line[len(line) // 2]
    cells.setdefault(cell(middle[1], middle[0]), []).append(item)
json.dump({'cells': cells, 'peaks': peaks}, open(f'out/{low}-runs.json', 'w'), separators=(',', ':'))
json.dump({'id': low, 'name': name, 'west': round(west, 3), 'south': round(south, 3), 'east': round(east, 3), 'north': round(north, 3)}, open(f'out/{low}.json', 'w'))
os.remove('out/region.geojson')
print({f: os.path.getsize('out/' + f) for f in os.listdir('out')}, 'runs and lifts:', sum(map(len, cells.values())), 'peaks:', len(peaks))
