This project converts the CSV files exported by Footprint to GPX files that can be imported to Fog of World.

To get the CSV files, go to files -> 一生足迹 -> backup, and copy the backUpData.csv file from the folder.

The csvtogpx.py script will convert the individual points as separate "segments" and will show as dots in Fog of World.

The csvtogpxseg.py script will connect the adjacent dots based on time stamp (within 60s with adjacent dots) and space (within 1.0 km with adjacent dots). The criteria can be adjusted based on your setting in the Footprint app.

This code is built by ChatGPT and the full conversation can be found in the following link
https://chatgpt.com/share/9327f9d6-103c-4bde-bd1b-63bf77553052 

Here is a comparison between Footprint, the point format from csvtogpx.py, and the segment format from csvtogpxseg.py.


![IMG_8574](https://github.com/user-attachments/assets/881634f1-0650-42b0-835a-211e95b7a954)

![IMG_8572](https://github.com/user-attachments/assets/d5b5e6c5-6492-439f-bc94-bfc6d15f16b3)

![IMG_8571](https://github.com/user-attachments/assets/a6e72016-e2dc-46b9-90f9-3ea63d71915e)

## 命令行使用

## 命令行使用

`csvtogpxseg.py` 支持按时间范围导出并在 GPX 中包含时间戳，且增加了常用默认参数以便直接按北京时间日期导出。

- 关键新增/默认行为：
	- 未带时区的 `--start`/`--end`（例如 `2026-01-03` 或 `2026-01-03 00:00`）将按北京时间（Asia/Shanghai）本地化后转换为 UTC，因此你可以直接以北京时间为边界。 
	- 新增 `--out-dir`（`-d`），可把所有输出文件写入指定目录（目录会自动创建）。
	- 常用参数已设为推荐默认值：`--interpolate`（开启）、`--interp-interval`=10、`--interp-interval-transit`=30、`--max-gap-seconds`=3600、`--max-gap-km`=200、`--transit-speed-threshold`=10、`--min-move-m`=2、`--simplify-epsilon-m`=5、`--smooth-window`=3、`--merge-stops`（开启）。
	- 提供显式禁用选项：`--no-interpolate`、`--no-merge-stops`。

示例：按北京时间 2026-01-03 当天导出（输出到 `outputs` 目录）：

```powershell
python csvtogpxseg.py --csv footprint_20260108_135843.csv --output out_0103_merge.gpx --out-dir outputs --start "2026-01-03" --end "2026-01-04"
```

示例：使用带时区的 ISO 时间或 epoch 秒也同样支持：

```powershell
python csvtogpxseg.py -c footprint_20260108_135843.csv -o out.gpx -s 1673173200 -e 1673176800
python csvtogpxseg.py -c footprint_20260108_135843.csv -o out.gpx -s "2026-01-08T13:00:00+08:00" -e "2026-01-08T14:00:00+08:00"
```

注意：脚本会在运行时生成一个临时过滤后的 CSV（`<input>.filtered.tmp.csv`）；输出 GPX 会被写入 `--out-dir`（若指定）或当前目录下的 `--output` 路径。
