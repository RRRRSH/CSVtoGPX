import argparse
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
                       transit_speed_threshold: float = 30.0):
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

    # Iterate through the DataFrame
    for i in range(len(df)):
        current_row = df.iloc[i]
        if i > 0:
            previous_row = df.iloc[i - 1]
            time_diff_prev = (current_row['dataTime'] - previous_row['dataTime']).total_seconds()  # in seconds
            distance_prev = haversine(current_row['latitude'], current_row['longitude'], previous_row['latitude'],
                                      previous_row['longitude'])
        else:
            time_diff_prev = None
            distance_prev = None

        if i < len(df) - 1:
            next_row = df.iloc[i + 1]
            time_diff_next = (next_row['dataTime'] - current_row['dataTime']).total_seconds()  # in seconds
            distance_next = haversine(current_row['latitude'], current_row['longitude'], next_row['latitude'],
                                      next_row['longitude'])
        else:
            time_diff_next = None
            distance_next = None

        # Determine whether to create a dedicated segment or link points
        if (time_diff_prev is not None and time_diff_prev <= 60 and distance_prev <= 3):
            # Link to previous point if criteria are met
            trkseg = SubElement(trk, 'trkseg')
            trkpt_start = SubElement(trkseg, 'trkpt', lat=f"{previous_row['latitude']:.6f}",
                                     lon=f"{previous_row['longitude']:.6f}")
            trkpt_end = SubElement(trkseg, 'trkpt', lat=f"{current_row['latitude']:.6f}",
                                   lon=f"{current_row['longitude']:.6f}")
            # add time tags
            t = SubElement(trkpt_start, 'time')
            t.text = previous_row['dataTime'].strftime('%Y-%m-%dT%H:%M:%SZ')
            t2 = SubElement(trkpt_end, 'time')
            t2.text = current_row['dataTime'].strftime('%Y-%m-%dT%H:%M:%SZ')

        if (time_diff_next is not None and time_diff_next <= 60 and distance_next <= 3):
            # Link to next point if criteria are met
            trkseg = SubElement(trk, 'trkseg')
            trkpt_start = SubElement(trkseg, 'trkpt', lat=f"{current_row['latitude']:.6f}",
                                     lon=f"{current_row['longitude']:.6f}")
            trkpt_end = SubElement(trkseg, 'trkpt', lat=f"{next_row['latitude']:.6f}",
                                   lon=f"{next_row['longitude']:.6f}")
            # add time tags
            t = SubElement(trkpt_start, 'time')
            t.text = current_row['dataTime'].strftime('%Y-%m-%dT%H:%M:%SZ')
            t2 = SubElement(trkpt_end, 'time')
            t2.text = next_row['dataTime'].strftime('%Y-%m-%dT%H:%M:%SZ')

        # If interpolation is enabled, handle larger gaps up to max_gap_seconds/max_gap_km
        if interpolate and time_diff_next is not None and time_diff_next <= max_gap_seconds and distance_next <= max_gap_km:
            # determine speed (km/h)
            speed_kmh = distance_next / (time_diff_next / 3600.0) if time_diff_next > 0 else 0.0
            use_interval = interp_interval_transit if speed_kmh >= transit_speed_threshold else interp_interval

            # create a track segment with interpolated points between current_row and next_row
            trkseg = SubElement(trk, 'trkseg')
            def generate_interp(lat1, lon1, t1, lat2, lon2, t2, interval_s):
                dt = (t2 - t1).total_seconds()
                if dt <= 0:
                    return []
                steps = int(dt // interval_s)
                points = []
                for s in range(0, steps + 1):
                    frac = (s * interval_s) / dt
                    if frac > 1:
                        frac = 1.0
                    lat = lat1 + (lat2 - lat1) * frac
                    lon = lon1 + (lon2 - lon1) * frac
                    time_point = t1 + pd.to_timedelta(frac * dt, unit='s')
                    points.append((lat, lon, time_point))
                    if frac >= 1.0:
                        break
                return points

            pts = generate_interp(current_row['latitude'], current_row['longitude'], current_row['dataTime'],
                                  next_row['latitude'], next_row['longitude'], next_row['dataTime'], use_interval)
            # write points to segment
            for lat, lon, ts in pts:
                trkpt = SubElement(trkseg, 'trkpt', lat=f"{lat:.6f}", lon=f"{lon:.6f}")
                tt = SubElement(trkpt, 'time')
                tt.text = ts.strftime('%Y-%m-%dT%H:%M:%SZ')

        if ((time_diff_prev is None or time_diff_prev > 60 or distance_prev > 3) and
                (time_diff_next is None or time_diff_next > 60 or distance_next > 3)):
            # Create a dedicated segment for the current point
            trkseg = SubElement(trk, 'trkseg')
            trkpt = SubElement(trkseg, 'trkpt', lat=f"{current_row['latitude']:.6f}",
                               lon=f"{current_row['longitude']:.6f}")
            t = SubElement(trkpt, 'time')
            t.text = current_row['dataTime'].strftime('%Y-%m-%dT%H:%M:%SZ')
            trkpt = SubElement(trkseg, 'trkpt', lat=f"{current_row['latitude']:.6f}",
                               lon=f"{current_row['longitude']:.6f}")
            t2 = SubElement(trkpt, 'time')
            t2.text = current_row['dataTime'].strftime('%Y-%m-%dT%H:%M:%SZ')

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
    # Otherwise try pandas parser
    try:
        return pd.to_datetime(value, utc=True)
    except Exception:
        raise argparse.ArgumentTypeError(f"Invalid time: {value}")


def main():
    parser = argparse.ArgumentParser(description='Convert Footprint CSV to GPX with time filtering')
    parser.add_argument('--csv', '-c', required=True, help='Input CSV file path')
    parser.add_argument('--output', '-o', required=False, default='output.gpx', help='Output GPX file path')
    parser.add_argument('--start', '-s', type=parse_time_input, required=False,
                        help='Start time (ISO format or epoch seconds)')
    parser.add_argument('--end', '-e', type=parse_time_input, required=False,
                        help='End time (ISO format or epoch seconds)')
    parser.add_argument('--interpolate', action='store_true', help='Enable interpolation for gaps')
    parser.add_argument('--interp-interval', type=int, default=10, help='Interpolation interval in seconds for normal gaps')
    parser.add_argument('--interp-interval-transit', type=int, default=60, help='Interpolation interval in seconds for transit gaps')
    parser.add_argument('--max-gap-seconds', type=int, default=300, help='Maximum gap (seconds) to allow interpolation')
    parser.add_argument('--max-gap-km', type=float, default=50.0, help='Maximum gap (km) to allow interpolation')
    parser.add_argument('--transit-speed-threshold', type=float, default=30.0, help='Speed (km/h) threshold to consider a gap as transit')

    args = parser.parse_args()

    # load and filter
    df = pd.read_csv(args.csv)
    df['dataTime'] = pd.to_datetime(df['dataTime'], unit='s', utc=True)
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
    convert_csv_to_gpx(temp_csv, args.output,
                       interpolate=args.interpolate,
                       interp_interval=args.interp_interval,
                       interp_interval_transit=args.interp_interval_transit,
                       max_gap_seconds=args.max_gap_seconds,
                       max_gap_km=args.max_gap_km,
                       transit_speed_threshold=args.transit_speed_threshold)


if __name__ == '__main__':
    main()
