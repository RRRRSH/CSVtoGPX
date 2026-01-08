import argparse
import os
import pandas as pd
from pandas.api.types import is_numeric_dtype
from xml.etree.ElementTree import Element, SubElement, ElementTree
from math import radians, sin, cos, sqrt, atan2
from typing import Optional


def haversine(lat1, lon1, lat2, lon2):
    # Radius of the Earth in meters
    R = 6371000
    # Convert latitude and longitude from degrees to radians
    lat1, lon1, lat2, lon2 = map(radians, [lat1, lon1, lat2, lon2])
    # Haversine formula
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    c = 2 * atan2(sqrt(a), sqrt(1 - a))
    distance = R * c
    return distance / 1000  # Return distance in kilometers


def convert_csv_to_gpx(csv_file_path, output_gpx_path,
                       interpolate: bool = False,
                       interp_interval: int = 10,
                       interp_interval_transit: int = 60,
                       max_gap_seconds: int = 300,
                       max_gap_km: float = 50.0,
                       transit_speed_threshold: float = 30.0,
                       min_move_m: float = 1.0,
                       simplify_epsilon_m: float = 2.0,
                       smooth_window: int = 0,
                       merge_stops: bool = False,
                       stop_radius_m: float = 5.0):
    # Load the CSV file and sort by time
    df = pd.read_csv(csv_file_path)
    # Convert dataTime: if numeric (epoch seconds) use unit='s', otherwise try parsing ISO strings
    if is_numeric_dtype(df['dataTime']):
        df['dataTime'] = pd.to_datetime(df['dataTime'], unit='s', utc=True)
    else:
        df['dataTime'] = pd.to_datetime(df['dataTime'], utc=True, errors='coerce')
    df = df.sort_values(by='dataTime').reset_index(drop=True)

    # Create the root GPX element with the correct namespace
    gpx = Element('gpx', version="1.1", creator="Michael", xmlns="http://www.topografix.com/GPX/1/1")

    # Create a track element
    trk = SubElement(gpx, 'trk')
    name = SubElement(trk, 'name')
    name.text = "Or2k"

    # Helper: project lat/lon to local XY (meters) using equirectangular approximation
    def project_xy(lat, lon, ref_lat):
        R = 6371000.0
        x = radians(lon) * R * cos(radians(ref_lat))
        y = radians(lat) * R
        return x, y

    def point_line_distance_m(px, py, x1, y1, x2, y2):
        # perpendicular distance from P to line segment AB in meters
        dx = x2 - x1
        dy = y2 - y1
        if dx == 0 and dy == 0:
            return sqrt((px - x1) ** 2 + (py - y1) ** 2)
        t = ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy)
        t = max(0.0, min(1.0, t))
        proj_x = x1 + t * dx
        proj_y = y1 + t * dy
        return sqrt((px - proj_x) ** 2 + (py - proj_y) ** 2)

    def rdp_simplify(points, epsilon_m, ref_lat):
        # points: list of (lat, lon, ts)
        if len(points) < 3:
            return points
        xs, ys = [], []
        for lat, lon, _ in points:
            x, y = project_xy(lat, lon, ref_lat)
            xs.append(x); ys.append(y)

        def rdp_idx(pts_idx):
            if len(pts_idx) <= 2:
                return pts_idx
            a = pts_idx[0]
            b = pts_idx[-1]
            max_dist = -1.0
            max_idx = None
            x1, y1 = xs[a], ys[a]
            x2, y2 = xs[b], ys[b]
            for idx in pts_idx[1:-1]:
                d = point_line_distance_m(xs[idx], ys[idx], x1, y1, x2, y2)
                if d > max_dist:
                    max_dist = d
                    max_idx = idx
            if max_dist is not None and max_dist > epsilon_m:
                left = rdp_idx(pts_idx[:pts_idx.index(max_idx)+1])
                right = rdp_idx(pts_idx[pts_idx.index(max_idx):])
                return left[:-1] + right
            else:
                return [a, b]

        idxs = list(range(len(points)))
        kept = rdp_idx(idxs)
        return [points[i] for i in kept]

    def moving_average(points, window):
        if window <= 1 or len(points) < window:
            return points
        lat_list = [p[0] for p in points]
        lon_list = [p[1] for p in points]
        ts_list = [p[2] for p in points]
        smoothed = []
        half = window // 2
        n = len(points)
        for i in range(n):
            lo = max(0, i - half)
            hi = min(n, i + half + 1)
            lat_avg = sum(lat_list[lo:hi]) / (hi - lo)
            lon_avg = sum(lon_list[lo:hi]) / (hi - lo)
            smoothed.append((lat_avg, lon_avg, ts_list[i]))
        return smoothed

    def collapse_stops(points, stop_radius_m=5):
        """Merge consecutive points that stay within stop_radius_m into a single centroid point.
        Points is a list of dicts with 'lat','lon','time'. Returns new list.
        """
        if not points:
            return points
        merged = []
        cluster = [points[0]]

        def cluster_centroid(cluster):
            lat = sum(p['lat'] for p in cluster) / len(cluster)
            lon = sum(p['lon'] for p in cluster) / len(cluster)
            # choose median time
            times = sorted(p['time'] for p in cluster)
            t = times[len(times) // 2]
            return {'lat': lat, 'lon': lon, 'time': t}

        for p in points[1:]:
            d = haversine(cluster[-1]['lat'], cluster[-1]['lon'], p['lat'], p['lon']) * 1000
            if d <= stop_radius_m:
                cluster.append(p)
            else:
                if len(cluster) == 1:
                    merged.append(cluster[0])
                else:
                    merged.append(cluster_centroid(cluster))
                cluster = [p]

        # flush
        if cluster:
            if len(cluster) == 1:
                merged.append(cluster[0])
            else:
                merged.append(cluster_centroid(cluster))

        return merged
    def dedup_min_move(points, min_move_m, ref_lat):
        if not points:
            return points
        out = [points[0]]
        x_prev, y_prev = project_xy(points[0][0], points[0][1], ref_lat)
        for lat, lon, ts in points[1:]:
            x, y = project_xy(lat, lon, ref_lat)
            if sqrt((x - x_prev) ** 2 + (y - y_prev) ** 2) >= min_move_m:
                out.append((lat, lon, ts))
                x_prev, y_prev = x, y
        return out

    # collect segments first
    segments = []
    current_seg = []
    for i in range(len(df)):
        cur = df.iloc[i]
        if i == 0:
            current_seg = [(cur['latitude'], cur['longitude'], cur['dataTime'])]
            continue
        prev = df.iloc[i - 1]
        dt = (cur['dataTime'] - prev['dataTime']).total_seconds()
        dist = haversine(prev['latitude'], prev['longitude'], cur['latitude'], cur['longitude'])
        connected = (dt <= 60 and dist <= 3)
        interp_allowed = False
        if interpolate and dt <= max_gap_seconds and dist <= max_gap_km:
            interp_allowed = True

        if connected or interp_allowed:
            # if interp, add intermediate points
            if interp_allowed and dt > 0:
                speed_kmh = dist / (dt / 3600.0) if dt > 0 else 0.0
                use_interval = interp_interval_transit if speed_kmh >= transit_speed_threshold else interp_interval
                steps = int(dt // use_interval)
                for s in range(1, steps + 1):
                    frac = (s * use_interval) / dt
                    if frac > 1:
                        frac = 1.0
                    lat = prev['latitude'] + (cur['latitude'] - prev['latitude']) * frac
                    lon = prev['longitude'] + (cur['longitude'] - prev['longitude']) * frac
                    ts = prev['dataTime'] + pd.to_timedelta(frac * dt, unit='s')
                    current_seg.append((lat, lon, ts))
            current_seg.append((cur['latitude'], cur['longitude'], cur['dataTime']))
        else:
            # finalize current and start new
            if current_seg:
                segments.append(current_seg)
            current_seg = [(cur['latitude'], cur['longitude'], cur['dataTime'])]
    if current_seg:
        segments.append(current_seg)

    # now process each segment (dedup, smooth, simplify) and write to XML
    def add_point_to_seg_xml(trkseg, lat, lon, ts):
        trkpt = SubElement(trkseg, 'trkpt', lat=f"{lat:.6f}", lon=f"{lon:.6f}")
        t = SubElement(trkpt, 'time')
        t.text = ts.strftime('%Y-%m-%dT%H:%M:%SZ')

    for seg in segments:
        if not seg:
            continue
        # optional: collapse stop clusters to reduce jitter when device is stationary
        if merge_stops:
            dict_pts = [{'lat': lat, 'lon': lon, 'time': ts} for lat, lon, ts in seg]
            collapsed = collapse_stops(dict_pts, stop_radius_m=stop_radius_m)
            seg = [(p['lat'], p['lon'], p['time']) for p in collapsed]
        ref_lat = seg[0][0]
        # dedup
        seg2 = dedup_min_move(seg, min_move_m, ref_lat)
        # smooth
        if smooth_window and smooth_window > 1:
            seg2 = moving_average(seg2, smooth_window)
        # simplify
        seg3 = rdp_simplify(seg2, simplify_epsilon_m, ref_lat)
        trkseg = SubElement(trk, 'trkseg')
        for lat, lon, ts in seg3:
            add_point_to_seg_xml(trkseg, lat, lon, ts)

    # Save the GPX content to a file
    ElementTree(gpx).write(output_gpx_path, encoding='utf-8', xml_declaration=True)
    print(f"GPX file saved to {output_gpx_path}")


def parse_time_input(value: Optional[str]):
    if value is None:
        return None
    value = str(value).strip()
    # If it's purely digits, assume epoch seconds
    if value.isdigit():
        return pd.to_datetime(int(value), unit='s', utc=True)
    # Otherwise try pandas parser; interpret naive times as Asia/Shanghai (北京时间)
    dt = pd.to_datetime(value, errors='coerce')
    if pd.isna(dt):
        raise argparse.ArgumentTypeError(f"Invalid time: {value}")
    try:
        if dt.tzinfo is None:
            dt = dt.tz_localize('Asia/Shanghai').tz_convert('UTC')
        else:
            dt = dt.tz_convert('UTC')
    except Exception:
        dt = pd.to_datetime(value, utc=True, errors='coerce')
        if pd.isna(dt):
            raise argparse.ArgumentTypeError(f"Invalid time: {value}")
    return dt


def main():
    parser = argparse.ArgumentParser(description='Convert Footprint CSV to GPX with time filtering')
    parser.add_argument('--csv', '-c', required=True, help='Input CSV file path')
    parser.add_argument('--output', '-o', required=False, default='output.gpx', help='Output GPX file path')
    parser.add_argument('--start', '-s', type=parse_time_input, required=False,
                        help='Start time (ISO format or epoch seconds)')
    parser.add_argument('--end', '-e', type=parse_time_input, required=False,
                        help='End time (ISO format or epoch seconds)')
    parser.add_argument('--interpolate', action='store_true', help='Enable interpolation for gaps')
    parser.add_argument('--no-interpolate', dest='interpolate', action='store_false', help='Disable interpolation')
    parser.add_argument('--interp-interval', type=int, default=10, help='Interpolation interval in seconds for normal gaps')
    parser.add_argument('--interp-interval-transit', type=int, default=30, help='Interpolation interval in seconds for transit gaps')
    parser.add_argument('--max-gap-seconds', type=int, default=3600, help='Maximum gap (seconds) to allow interpolation')
    parser.add_argument('--max-gap-km', type=float, default=200.0, help='Maximum gap (km) to allow interpolation')
    parser.add_argument('--transit-speed-threshold', type=float, default=10.0, help='Speed (km/h) threshold to consider a gap as transit')
    parser.add_argument('--min-move-m', type=float, default=2.0, help='Minimum movement (meters) to keep a point (dedup)')
    parser.add_argument('--simplify-epsilon-m', type=float, default=5.0, help='Douglas-Peucker epsilon in meters')
    parser.add_argument('--smooth-window', type=int, default=3, help='Moving-average window size (odd integer), 0 = disabled')
    parser.add_argument('--merge-stops', action='store_true', help='Merge consecutive points within small radius into one')
    parser.add_argument('--no-merge-stops', dest='merge_stops', action='store_false', help='Disable merge stops')
    parser.add_argument('--stop-radius-m', type=float, default=5.0, help='Radius in meters to consider points part of a stop')
    parser.add_argument('--out-dir', '-d', required=False, default=None, help='Optional output directory to place GPX files')

    parser.set_defaults(interpolate=True, merge_stops=True)
    args = parser.parse_args()

    # load and filter
    df = pd.read_csv(args.csv)
    # preserve numeric epoch or ISO strings
    if is_numeric_dtype(df['dataTime']):
        df['dataTime'] = pd.to_datetime(df['dataTime'], unit='s', utc=True)
    else:
        df['dataTime'] = pd.to_datetime(df['dataTime'], utc=True, errors='coerce')
    df = df.sort_values(by='dataTime').reset_index(drop=True)

    if args.start is not None:
        df = df[df['dataTime'] >= args.start]
    if args.end is not None:
        df = df[df['dataTime'] <= args.end]

    if df.empty:
        print('No data in the specified time range.')
        return

    # write temp CSV to pass to existing function logic
    temp_csv = args.csv + '.filtered.tmp.csv'
    df.to_csv(temp_csv, index=False)

    # determine final output path, optionally using --out-dir
    if args.out_dir:
        try:
            os.makedirs(args.out_dir, exist_ok=True)
        except Exception as e:
            print(f"Failed to create output directory {args.out_dir}: {e}")
            return
        output_path = os.path.join(args.out_dir, os.path.basename(args.output))
    else:
        output_path = args.output

    convert_csv_to_gpx(temp_csv, output_path,
                       interpolate=args.interpolate,
                       interp_interval=args.interp_interval,
                       interp_interval_transit=args.interp_interval_transit,
                       max_gap_seconds=args.max_gap_seconds,
                       max_gap_km=args.max_gap_km,
                       transit_speed_threshold=args.transit_speed_threshold,
                       min_move_m=args.min_move_m,
                       simplify_epsilon_m=args.simplify_epsilon_m,
                       smooth_window=args.smooth_window,
                       merge_stops=args.merge_stops,
                       stop_radius_m=args.stop_radius_m)
                       


if __name__ == '__main__':
    main()
