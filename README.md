# Codec Comparison: H.264 vs. H.265 vs. VP9 vs. AV1

**Research question:** How much bitrate do H.265, VP9, and AV1 save compared to
H.264 while maintaining the same VMAF score at 1080p and 4K?

`experiment.py` encodes test videos with each codec at several quality levels,
measures the size and quality of every encode, and calculates how much bitrate
each codec saves compared to H.264 (BD-rate).

---

## Codecs

| Codec | FFmpeg encoder | Settings | CRF values tested |
|---|---|---|---|
| H.264 (baseline) | `libx264` | `-preset slow` | 19, 23, 27, 31, 35 |
| H.265 | `libx265` | `-preset slow` | 21, 25, 29, 33, 37 |
| VP9 | `libvpx-vp9` | `-b:v 0 -deadline good -cpu-used 2 -row-mt 1` | 27, 33, 39, 45, 51, 57, 63 |
| AV1 | `libsvtav1` | `-preset 6` | 25, 32, 39, 46, 53, 59, 63 |

All codecs use a keyframe every 250 frames (`-g 250`).
Each codec has its own CRF scale, so the values differ; they were chosen so
every codec covers a similar range of VMAF scores.

Versions used: FFmpeg 9.1, x264 (core 165), x265 4.3, libvpx 1.17.0, SVT-AV1 4.3.0.

---

## Metrics

| Metric | How it's measured | Where it comes from |
|---|---|---|
| **File size** | Size of the encoded file, in bytes | `ffprobe` |
| **Bitrate** | Average bits per second of the encoded file (kbps) | `ffprobe` |
| **VMAF** | Perceived quality, 0–100, compared to the original | FFmpeg `libvmaf` filter (log saved as JSON) |
| **PSNR-Y** | Pixel-level quality of the brightness channel, in dB | Same `libvmaf` command, with `feature=name=psnr` |
| **Encode time** | Seconds per encode | Timed in Python |
| **BD-rate** | Average % bitrate saved vs. H.264 at equal VMAF | Calculated in Python from bitrate and VMAF |
| **SI / TI** | Spatial detail and motion of each clip (ITU-T P.910) | FFmpeg `siti` filter |

---

## FFmpeg commands the script runs

For each clip, resolution, codec, and CRF:

**1. Encode** (example: H.264 at CRF 23)
```bash
ffmpeg -hide_banner -loglevel error -y -i references/Jockey_4K.y4m \
       -c:v libx264 -crf 23 -g 250 -preset slow encodes/Jockey_4K_H264_crf23.mp4
```

**2. Bitrate and file size**
```bash
ffprobe -v error -show_entries format=bit_rate,size -of json encodes/Jockey_4K_H264_crf23.mp4
```

**3. VMAF and PSNR** (encoded video first, original second)
```bash
ffmpeg -hide_banner -loglevel error \
  -i encodes/Jockey_4K_H264_crf23.mp4 -i references/Jockey_4K.y4m \
  -lavfi "[0:v]settb=AVTB,setpts=N/FRAME_RATE/TB[dist];[1:v]settb=AVTB,setpts=N/FRAME_RATE/TB[ref];[dist][ref]libvmaf=model=version=vmaf_4k_v0.6.1:feature=name=psnr:log_path=encodes/Jockey_4K_H264_crf23.json:log_fmt=json" \
  -f null -
```
- The `setpts=N/FRAME_RATE/TB` part lines up the two videos frame by frame.
  Without it, WebM (VP9) files compare the wrong frames and give falsely low scores.
- The 4K clips use the `vmaf_4k_v0.6.1` model; 1080p clips use `vmaf_v0.6.1`.

**4. SI / TI** (once per clip)
```bash
ffmpeg -hide_banner -i references/Jockey_1080p.y4m -vf siti=print_summary=1 -f null -
```

---

## Requirements

- macOS with [Homebrew](https://brew.sh)
- FFmpeg with all four encoders and libvmaf:
  ```bash
  brew install ffmpeg
  ffmpeg -hide_banner -encoders | grep -E "libx264|libx265|libvpx-vp9|libsvtav1"   # should list 4 encoders
  ffmpeg -hide_banner -filters | grep libvmaf                                         # should list libvmaf
  ```
- 7-Zip, to unzip the downloaded clips:
  ```bash
  brew install sevenzip
  ```
- `curl` for downloading (built into macOS)
- Python 3 with numpy and matplotlib:
  ```bash
  python3 -m pip install numpy matplotlib
  ```
- About 50 GB of free disk space: 22 GB for the three sources, 17 GB for the
  reference clips, and up to 12 GB extra while a clip is being downloaded and unzipped

---

## Dataset

Three uncompressed clips from the [UVG dataset](https://ultravideo.fi/dataset.html),
each 3840×2160, 8-bit, 120 fps, 5 seconds (600 frames).

**The script downloads them automatically.** `download_sources()` fetches each
clip's **3840x2160 8bit YUV RAW** `.7z` file, unzips it, checks the file is complete,
and saves it in `sources/`. Clips already in `sources/` are skipped. Each download
is about 4 GB.

| Clip | Download link |
|---|---|
| Beauty | https://ultravideo.fi/video/Beauty_3840x2160_120fps_420_8bit_YUV_RAW.7z |
| Jockey | https://ultravideo.fi/video/Jockey_3840x2160_120fps_420_8bit_YUV_RAW.7z |
| HoneyBee | https://ultravideo.fi/video/HoneyBee_3840x2160_120fps_420_8bit_YUV_RAW.7z |

To download by hand instead, use these links (not the HEVC versions, which are
already compressed), unzip each with `7zz x <file>.7z`, and rename the `.yuv` file
to match the `"source"` path in `CLIPS` (for example `sources/Beauty_3840x2160.yuv`).

| Clip | Category | SI | TI |
|---|---|---|---|
| Beauty | Low motion | 16.2 | 8.7 |
| Jockey | High motion | 33.7 | 25.9 |
| HoneyBee | High detail | 27.6 | 3.0 |

The script uses the first 3 seconds (360 frames) of each clip. The 1080p versions
are downscaled from the same 4K frames, so resolution is the only difference.

---

## Folder layout

```
project/
├── experiment.py
├── downloads/        ← temporary .7z downloads (cleaned up automatically)
├── sources/          ← uncompressed .yuv clips (made by the script)
├── references/       ← 3-second reference clips (made by the script)
├── encodes/          ← encoded videos and VMAF logs
├── plots/            ← graphs
├── results.csv       ← one row per encode
└── bd_rate_results.csv
```

---

## How to run

### 1. Check the settings at the top of `experiment.py`
- `CLIPS`: each clip's name, category, source file, `"fps": 120`, and download `"url"`
- `RESOLUTIONS`: must be `["1080p", "4K"]`; the bar chart and SI/TI steps need both
- `CRFS`: quality levels per codec

### 2. Run the experiment
Open Terminal in the project folder. In the `if __name__ == "__main__":` section,
make sure `download_sources()` and the experiment loop are **not** commented out, then:
```bash
caffeinate -i python3 experiment.py
```
`caffeinate` keeps the Mac awake. In order, the script:
1. downloads and unzips any missing clips (curl shows a progress bar)
2. makes the 3-second 4K and 1080p reference clips
3. runs all encodes (3 clips × 2 resolutions × 24 encodes = 144), printing one line each
4. prints the BD-rates, saves the graphs, and prints SI/TI for each clip

The full run takes several hours, mostly the 4K encodes. Keep the Mac plugged in.

> **Warning:** the main section deletes `results.csv` at the start of each run.
> Copy it somewhere safe before running again.

### 3. Analyze only
To redo the analysis without re-encoding, comment out the delete and experiment
lines in main, leaving:
```python
analyze_results()
plot_rd_curves()
plot_bd_bars()
```

---

## Output

- **`results.csv`**: clip, category, resolution, codec, CRF, bitrate, file size,
  VMAF, PSNR, and encode time for every encode
- **`bd_rate_results.csv`**: BD-rate of each codec vs. H.264, per clip and resolution
- **`plots/rd_<clip>_<resolution>.png`**: bitrate vs. VMAF curves
- **`plots/bd_rate_bars.png`**: bar chart of bitrate savings

A negative BD-rate means the codec saves bitrate: **−60%** means it needs 60% less
bitrate than H.264 for the same VMAF.

---

## Functions in `experiment.py`

| Function | What it does |
|---|---|
| `download_sources()` | Downloads each clip from UVG with curl, unzips it with 7-Zip, checks it, and saves it in `sources/` |
| `prepare_clip()` | Cuts a raw 4K source to 3 seconds and makes the 4K and 1080p reference clips |
| `encode()` | Runs the FFmpeg encode command and returns how long it took |
| `get_bitrate_and_size()` | Reads bitrate and file size with ffprobe |
| `measure_quality()` | Runs libvmaf and returns VMAF and PSNR |
| `save_result()` | Adds one row to `results.csv` |
| `run_experiment()` | Loops over every codec and CRF for one clip and resolution |
| `bd_rate()` | Calculates BD-rate from two rate-quality curves |
| `load_results()` | Reads `results.csv` and groups rows by clip, resolution, and codec |
| `analyze_results()` | Prints the BD-rate of each codec vs. H.264 |
| `plot_rd_curves()` | Saves a bitrate-vs-VMAF graph per clip and resolution |
| `plot_bd_bars()` | Saves the bar chart and `bd_rate_results.csv` |
| `measure_siti()` | Returns a clip's average SI and TI |

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `No 7-Zip tool found` | Run `brew install sevenzip` |
| `CERTIFICATE_VERIFY_FAILED` when downloading | The script downloads with `curl`, which avoids this. If you use Python's `urllib` instead, run `open "/Applications/Python 3.14/Install Certificates.command"` once |
| `... not a whole number of 4K frames` | The download or unzip was incomplete. Delete that clip's file in `sources/` and the `downloads/` folder, then run again |
| `KeyError` in `plot_bd_bars()` | `results.csv` is missing one resolution. Set `RESOLUTIONS = ["1080p", "4K"]` and rerun |
| VMAF unexpectedly low for VP9 only | Check that `measure_quality()` still has the `setpts=N/FRAME_RATE/TB` frame alignment |
| Mac went to sleep and the run stopped | Start it with `caffeinate -i python3 experiment.py` |
