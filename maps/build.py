"""Makes one state's offline map files for TwedeSki: python maps/build.py UT

out/ut-map.pmtiles   roads, trails, water, land, places and peaks (OpenStreetMap, from Protomaps)
out/ut-dem.pmtiles   elevation (Mapterhorn)
out/ut-runs.json     ski runs and lifts (OpenStreetMap), by zoom-10 map square, and named peaks
out/ut.json          the state's name and where it is
"""
import datetime, json, math, os, subprocess, sys, time, urllib.parse, urllib.request
from shapely.geometry import mapping, shape

code = sys.argv[1]
name = json.load(open('maps/states.json'))[code]
low = code.lower()
os.makedirs('out', exist_ok=True)
AGENT = {'User-Agent': 'offline-map-builder'}
BORDERS = 'https://raw.githubusercontent.com/PublicaMundi/MappingAPI/master/data/geojson/us-states.json'
MAP_ZOOM, DEM_ZOOM, CELL_ZOOM = 13, 11, 10


def get(url, data=None, timeout=240):
    return urllib.request.urlopen(urllib.request.Request(url, data=data, headers=AGENT), timeout=timeout).read()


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

# Ski runs and lifts, as the app's map keeps them.
LIFTS = {'chair_lift', 'gondola', 'cable_car', 'mixed_lift', 'drag_lift', 't-bar', 'j-bar', 'platter', 'rope_tow', 'magic_carpet'}
SERVERS = ['https://overpass-api.de/api/interpreter', 'https://overpass.private.coffee/api/interpreter', 'https://overpass.kumi.systems/api/interpreter']
box = f'{south:.4f},{west:.4f},{north:.4f},{east:.4f}'
query = (
    f'[out:json][timeout:180];(way["piste:type"="downhill"]({box});way["aerialway"]({box}););out tags geom;'
    f'node["natural"~"^(peak|volcano)$"]["name"]({box});out;'
)
ways = None
for attempt in range(9):
    try:
        answer = json.loads(get(SERVERS[attempt % 3], urllib.parse.urlencode({'data': query}).encode()))
        if 'remark' in answer:
            raise RuntimeError(answer['remark'])
        ways = answer['elements']
        break
    except Exception as error:
        print('Runs:', error)
        time.sleep(20 + 20 * attempt)
if ways is None:
    sys.exit('Could not get the ski runs')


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
    if way['type'] == 'node':
        tags = way['tags']
        peaks.append([round(way['lon'], 5), round(way['lat'], 5), tags.get('name:en') or tags['name'], meters(tags.get('ele'))])
        continue
    points, tags = way.get('geometry') or [], way.get('tags') or {}
    if len(points) < 2:
        continue
    line = [[round(p['lon'], 5), round(p['lat'], 5)] for p in points]
    if 'aerialway' in tags:
        if tags['aerialway'] not in LIFTS:
            continue
        item = {'k': 'lift', 'n': tags.get('name', ''), 'c': line}
    else:
        item = {'k': 'run', 'd': tags.get('piste:difficulty', ''), 'n': tags.get('piste:name') or tags.get('name', ''), 'c': line, 'a': int(tags.get('area') == 'yes')}
    middle = line[len(line) // 2]
    cells.setdefault(cell(middle[1], middle[0]), []).append(item)
json.dump({'cells': cells, 'peaks': peaks}, open(f'out/{low}-runs.json', 'w'), separators=(',', ':'))
json.dump({'id': low, 'name': name, 'west': round(west, 3), 'south': round(south, 3), 'east': round(east, 3), 'north': round(north, 3)}, open(f'out/{low}.json', 'w'))
os.remove('out/region.geojson')
print({f: os.path.getsize('out/' + f) for f in os.listdir('out')}, 'runs and lifts:', sum(map(len, cells.values())), 'peaks:', len(peaks))
