import csv
import json
import os
import re
import matplotlib.pyplot as plt
import numpy as np
import subprocess
import time
import shutil
from pathlib import Path

# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

# FFmpeg encoder name and output file type for each codec.
CODECS = {
    "H.264": {"encoder": "libx264",    "ext": "mp4",
              "extra": ["-preset", "slow"]},
    "H.265": {"encoder": "libx265",    "ext": "mp4",
              "extra": ["-preset", "slow"]},
    "VP9":   {"encoder": "libvpx-vp9", "ext": "webm",
              "extra": ["-b:v", "0", "-deadline", "good", "-cpu-used", "2", "-row-mt", "1"]},
    "AV1":   {"encoder": "libsvtav1",  "ext": "mp4",
              "extra": ["-preset", "6"]},
}
STYLES = {
    "H.264": {"color": "#257de0", "marker": "o"},   # blue, circle
    "H.265": {"color": "#f47230", "marker": "s"},   # orange, square
    "VP9":   {"color": "#00b894", "marker": "^"},   # green, triangle
    "AV1":   {"color": "#f2a600", "marker": "D"},   # yellow, diamond
}
PLOTS_DIR = Path("plots")

# Quality levels to test. Each codec uses its own CRF scale.
# Start with these; you may adjust them once you see real VMAF scores.
CRFS = {
    "H.264": [19, 23, 27, 31, 35],
    "H.265": [21, 25, 29, 33, 37],
    "VP9":   [27, 33, 39, 45, 51, 57, 63],
    "AV1":   [25, 32, 39, 46, 53, 59, 63],
}

OUTPUT_DIR = Path("encodes")
RESULTS_CSV = Path("results.csv")

UVG = "https://ultravideo.fi/video/"

CLIPS = [
    {"name": "Beauty",   "category": "low_motion",  "source": "sources/Beauty_3840x2160.yuv",   "fps": 120,
     "url": UVG + "Beauty_3840x2160_120fps_420_8bit_YUV_RAW.7z"},
    {"name": "Jockey",   "category": "high_motion", "source": "sources/Jockey_3840x2160.yuv",   "fps": 120,
     "url": UVG + "Jockey_3840x2160_120fps_420_8bit_YUV_RAW.7z"},
    {"name": "HoneyBee", "category": "high_detail", "source": "sources/HoneyBee_3840x2160.yuv", "fps": 120,
     "url": UVG + "HoneyBee_3840x2160_120fps_420_8bit_YUV_RAW.7z"},
]
RESOLUTIONS = ["1080p", "4K"]
VMAF_MODELS = {"1080p": "vmaf_v0.6.1", "4K": "vmaf_4k_v0.6.1"}



REFERENCES_DIR = Path("references")
CLIP_SECONDS = 3
SIZES = {"1080p": "1920:1080", "4K": "3840:2160"}

SOURCES_DIR = Path("sources")
DOWNLOADS_DIR = Path("downloads")
FRAME_BYTES = 3840 * 2160 * 3 // 2      # one 8-bit 4:2:0 4K frame


def download_sources():
    """Download each clip's .7z from UVG, unzip it, and move the .yuv into sources/."""
    SOURCES_DIR.mkdir(exist_ok=True)
    DOWNLOADS_DIR.mkdir(exist_ok=True)

    seven_zip = shutil.which("7zz") or shutil.which("7z")
    if seven_zip is None:
        raise SystemExit("No 7-Zip tool found. Install it with:  brew install sevenzip")

    for clip in CLIPS:
        target = Path(clip["source"])
        if target.exists():
            print(f"[skip] {target} already exists")
            continue

        # Step 1: download the .7z (skipped if a previous run already downloaded it)
        archive = DOWNLOADS_DIR / clip["url"].split("/")[-1]
        if not archive.exists():
            print(f"Downloading {archive.name} (about 4 GB, this takes a while)...")
            partial = archive.with_suffix(".part")
            subprocess.run(["curl", "-L", "--fail", "-o", str(partial), clip["url"]], check=True)
            partial.rename(archive)     # only named .7z once the download finished

        # Step 2: unzip into a temporary folder
        unzip_dir = DOWNLOADS_DIR / clip["name"]
        print(f"Unzipping {archive.name}...")
        subprocess.run([seven_zip, "x", str(archive), f"-o{unzip_dir}", "-y"],
                       check=True, stdout=subprocess.DEVNULL)

        # Step 3: find the .yuv file and move it into sources/ with the expected name
        yuv_files = list(unzip_dir.rglob("*.yuv"))
        if len(yuv_files) != 1:
            raise SystemExit(f"Expected one .yuv file in {unzip_dir}, found {len(yuv_files)}")
        shutil.move(str(yuv_files[0]), str(target))

        # Step 4: check the file is complete (size must be a whole number of frames)
        size = target.stat().st_size
        if size % FRAME_BYTES != 0:
            raise SystemExit(f"{target} is {size} bytes, not a whole number of 4K frames")
        print(f"Saved {target} ({size // FRAME_BYTES} frames)")

        # Step 5: clean up to save disk space
        shutil.rmtree(unzip_dir)
        archive.unlink()
def prepare_clip(name, source_path, width=3840, height=2160, fps=50):
    """Cut a raw 4K .yuv source to CLIP_SECONDS and save a reference
    clip at each resolution in RESOLUTIONS. Returns {resolution: path}."""
    REFERENCES_DIR.mkdir(exist_ok=True)
    paths = {}

    for resolution in RESOLUTIONS:
        out = REFERENCES_DIR / f"{name}_{resolution}.y4m"
        paths[resolution] = str(out)
        if out.exists():
            continue    # already made, skip

        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
               "-f", "rawvideo", "-pix_fmt", "yuv420p",
               "-s", f"{width}x{height}", "-r", str(fps),
               "-i", source_path,
               "-t", str(CLIP_SECONDS),
               "-vf", f"scale={SIZES[resolution]}:flags=lanczos",
               str(out)]
        subprocess.run(cmd, check=True)
        print(f"Made {out}")

    return paths
# ---------------------------------------------------------------------------
# Step 1: encode
# ---------------------------------------------------------------------------

def encode(input_path, output_path, codec, crf):
    """Compress input_path with the given codec and CRF, save to output_path.

    Returns: how many seconds the encode took (float).
    """
    encoder = CODECS[codec]["encoder"]

    # TODO: build the FFmpeg command as a list of strings.
    #   Base command:  ffmpeg -y -i <input> -c:v <encoder> -crf <crf> <output>
    #   Remember str() for the crf number.
    #   VP9 also needs "-b:v", "0" added (only for VP9; use an if statement).
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
           "-i", input_path, "-c:v", encoder, "-crf", str(crf), "-g", "250"]
    cmd += CODECS[codec]["extra"]
    cmd.append(output_path)

    # TODO: record the start time, run the command with subprocess.run(...,
    #   check=True), then return how long it took.
    start = time.time()
    subprocess.run(cmd, check=True, env={**os.environ, "SVT_LOG": "1"})
    end = time.time()
    
    return end -start


# ---------------------------------------------------------------------------
# Step 2: bitrate and file size
# ---------------------------------------------------------------------------

def get_bitrate_and_size(path):
    """Return (bitrate_kbps, file_size_bytes) for an encoded video."""
    cmd = ["ffprobe", "-v", "error",
           "-show_entries", "format=bit_rate,size",
           "-of", "json", path]

    result = subprocess.run(cmd, capture_output=True, text=True, check=True)

    data = json.loads(result.stdout)
    bitrate_bps = int(data["format"]["bit_rate"])
    size_bytes = int(data["format"]["size"])

    bitrate_kbps = bitrate_bps / 1000
    return bitrate_kbps, size_bytes


# ---------------------------------------------------------------------------
# Step 3: VMAF and PSNR
# ---------------------------------------------------------------------------

def measure_quality(encoded_path, original_path, log_path, model="vmaf_v0.6.1"):
    """Compare encoded_path against original_path. Returns (vmaf, psnr_y)."""
    vmaf_filter = (
        "[0:v]settb=AVTB,setpts=N/FRAME_RATE/TB[dist];"
        "[1:v]settb=AVTB,setpts=N/FRAME_RATE/TB[ref];"
        f"[dist][ref]libvmaf=model=version={model}"
        f":feature=name=psnr"
        f":log_path={log_path}:log_fmt=json"
        f":n_threads={os.cpu_count()}"
    )

    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error",
           "-i", encoded_path, "-i", original_path,
           "-lavfi", vmaf_filter,
           "-f", "null", "-"]
    subprocess.run(cmd, check=True)

    with open(log_path) as f:
        data = json.load(f)

    vmaf = data["pooled_metrics"]["vmaf"]["mean"]
    psnr_y = data["pooled_metrics"]["psnr_y"]["mean"]
    return vmaf, psnr_y


# ---------------------------------------------------------------------------
# Step 4: save one result
# ---------------------------------------------------------------------------

FIELDS = ["clip", "category", "resolution", "codec", "crf", "bitrate_kbps",
          "file_size_bytes", "vmaf", "psnr_y", "encode_seconds"]

def save_result(row):
    """Append one result (a dict) to RESULTS_CSV."""
    file_exists = RESULTS_CSV.exists()

    with open(RESULTS_CSV, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        if not file_exists:
            writer.writeheader()
        writer.writerow(row)


# ---------------------------------------------------------------------------
# Step 5: run everything
# ---------------------------------------------------------------------------

def run_experiment(clip_name,category, resolution, original_path, model="vmaf_v0.6.1"):  # ← 1
    """Encode and measure one clip with every codec at every CRF."""
    OUTPUT_DIR.mkdir(exist_ok=True)

    for codec in CODECS:                       # ← 2: loop over every codec...
        for crf in CRFS[codec]:                #       ...and every CRF for that codec
            ext = CODECS[codec]["ext"]
            name = codec.replace(".", "")
            base = f"encodes/{clip_name}_{resolution}_{name}_crf{crf}"   # ← 3
            output_path = f"{base}.{ext}"
            log_path = f"{base}.json"

            seconds = encode(original_path, output_path, codec, crf)
            bitrate_kbps, size_bytes = get_bitrate_and_size(output_path)
            vmaf, psnr_y = measure_quality(output_path, original_path,
                                           log_path, model)                # ← 4

            save_result({
                "clip": clip_name,"category": category, "resolution": resolution,           # ← 5
                "codec": codec, "crf": crf,
                "bitrate_kbps": round(bitrate_kbps, 1), "file_size_bytes": size_bytes,
                "vmaf": round(vmaf, 3), "psnr_y": round(psnr_y, 3),
                "encode_seconds": round(seconds, 1),
            })

            print(f"{clip_name} {resolution} {codec} CRF {crf}: "
                  f"{bitrate_kbps:,.0f} kbps, VMAF {vmaf:.2f}, "
                  f"PSNR {psnr_y:.2f} dB, {seconds:.1f}s")


# ---------------------------------------------------------------------------
# Step 6: BD-rate (do this last, once results.csv has data)
# ---------------------------------------------------------------------------

def bd_rate(ref_bitrates, ref_vmaf, test_bitrates, test_vmaf):
    """Percent bitrate difference of the test codec vs the reference codec
    at equal VMAF. Negative = the test codec saves bitrate."""
    # Step 1: log of bitrates
    log_ref = np.log10(ref_bitrates)
    log_test = np.log10(test_bitrates)

    # Step 2: fit a cubic curve: log bitrate as a function of VMAF
    fit_ref = np.polyfit(ref_vmaf, log_ref, 3)
    fit_test = np.polyfit(test_vmaf, log_test, 3)

    # Step 3: the VMAF range both codecs cover
    low = max(min(ref_vmaf), min(test_vmaf))
    high = min(max(ref_vmaf), max(test_vmaf))

    # Step 4: area under each curve over that range, then the average gap
    int_ref = np.polyint(fit_ref)
    int_test = np.polyint(fit_test)
    area_ref = np.polyval(int_ref, high) - np.polyval(int_ref, low)
    area_test = np.polyval(int_test, high) - np.polyval(int_test, low)
    avg_log_diff = (area_test - area_ref) / (high - low)

    # Convert back from log to a percentage
    return (10 ** avg_log_diff - 1) * 100

def load_results():
    """Read results.csv and group rows by (clip, resolution, codec)."""
    groups = {}
    with open(RESULTS_CSV, newline="") as f:
        for row in csv.DictReader(f):
            key = (row["clip"], row["resolution"], row["codec"])
            if key not in groups:
                groups[key] = {"bitrate": [], "vmaf": [], "psnr": []}
            groups[key]["bitrate"].append(float(row["bitrate_kbps"]))
            groups[key]["vmaf"].append(float(row["vmaf"]))
            groups[key]["psnr"].append(float(row["psnr_y"]))
    return groups

def analyze_results():
    """Read results.csv and print BD-rate vs H.264 for each clip and resolution."""
    # Step 1: read every row and group by (clip, resolution, codec)
    groups = load_results()
    # Step 2: list each clip/resolution combination once
    clips = sorted({(clip, res) for clip, res, codec in groups})

    # Step 3: compare each codec to H.264
    for clip, res in clips:
        ref = groups[(clip, res, "H.264")]
        print(f"\n{clip} {res}: BD-rate vs H.264 (negative = saves bitrate)")
        for codec in ["H.265", "VP9", "AV1"]:
            test = groups[(clip, res, codec)]
            result = bd_rate(ref["bitrate"], ref["vmaf"], test["bitrate"], test["vmaf"])
            print(f"  {codec}: {result:.1f}%")


def measure_siti(path):
    """Return (si_avg, ti_avg) for a video, using FFmpeg's siti filter."""
    cmd = ["ffmpeg", "-hide_banner", "-i", path,
           "-vf", "siti=print_summary=1", "-f", "null", "-"]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    text = result.stderr
    si = float(re.search(r"Spatial Information:\s*Average:\s*([\d.]+)", text).group(1))
    ti = float(re.search(r"Temporal Information:\s*Average:\s*([\d.]+)", text).group(1))
    return si, ti
def plot_bd_bars():
    """Bar chart of bitrate savings vs H.264, one panel per resolution.
    Also saves the numbers to bd_rate_results.csv."""
    PLOTS_DIR.mkdir(exist_ok=True)
    groups = load_results()
    test_codecs = ["H.265", "VP9", "AV1"]
    resolutions = ["1080p", "4K"]

    # Step 1: calculate every BD-rate and save them to a CSV
    savings = {}
    with open("bd_rate_results.csv", "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["clip", "category", "resolution", "codec", "bd_rate_vmaf"])
        for clip in CLIPS:
            for res in resolutions:
                ref = groups[(clip["name"], res, "H.264")]
                for codec in test_codecs:
                    test = groups[(clip["name"], res, codec)]
                    bd = bd_rate(ref["bitrate"], ref["vmaf"], test["bitrate"], test["vmaf"])
                    savings[(clip["name"], res, codec)] = -bd   # positive = % saved
                    writer.writerow([clip["name"], clip["category"], res, codec, round(bd, 1)])

    # Step 2: one panel per resolution, a group of bars per clip
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.5), sharey=True)
    x = np.arange(len(CLIPS))          # one position per clip: 0, 1, 2
    width = 0.26                       # width of each bar

    for ax, res in zip(axes, resolutions):
        for i, codec in enumerate(test_codecs):
            values = [savings[(clip["name"], res, codec)] for clip in CLIPS]
            positions = x + (i - 1) * width      # shift each codec left/centre/right
            bars = ax.bar(positions, values, width, label=codec,
                          color=STYLES[codec]["color"])
            ax.bar_label(bars, fmt="%.0f%%", fontsize=8)

        labels = [f'{clip["name"]}\n({clip["category"].replace("_", " ")})' for clip in CLIPS]
        ax.set_xticks(x, labels)
        ax.set_title(res)
        ax.set_ylim(0, 100)
        ax.grid(True, axis="y", alpha=0.3)

    axes[0].set_ylabel("Bitrate saved vs. H.264 (%)")
    fig.legend(*axes[0].get_legend_handles_labels(), loc="upper right", ncol=3,
               frameon=False)
    fig.suptitle("Bitrate savings at equal VMAF (BD-rate vs. H.264)", x=0.02, ha="left")
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    fig.savefig(PLOTS_DIR / "bd_rate_bars.png", dpi=150)
    plt.close(fig)
    print("Saved plots/bd_rate_bars.png and bd_rate_results.csv")

def plot_rd_curves():
    """Save one bitrate-vs-VMAF graph per clip and resolution."""
    PLOTS_DIR.mkdir(exist_ok=True)
    groups = load_results()
    clips = sorted({(clip, res) for clip, res, codec in groups})

    for clip, res in clips:
        fig, ax = plt.subplots(figsize=(7, 4.5))

        for codec in CODECS:
            data = groups[(clip, res, codec)]
            # Sort the points by bitrate so the line connects them in order
            points = sorted(zip(data["bitrate"], data["vmaf"]))
            bitrates = [p[0] / 1000 for p in points]   # kbps -> Mbps
            vmafs = [p[1] for p in points]
            ax.plot(bitrates, vmafs, label=codec, linewidth=2, **STYLES[codec])

        ax.set_xscale("log")
        ax.set_xlabel("Bitrate (Mbps, log scale)")
        ax.set_ylabel("VMAF")
        ax.set_title(f"{clip}, {res}: bitrate vs. quality")
        ax.grid(True, alpha=0.3)
        ax.legend()

        fig.tight_layout()
        fig.savefig(PLOTS_DIR / f"rd_{clip}_{res}.png", dpi=150)
        plt.close(fig)
        print(f"Saved plots/rd_{clip}_{res}.png")
# ---------------------------------------------------------------------------
# Try things out here
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    download_sources()
    # Start fresh: delete old results so rows don't get duplicated
    if RESULTS_CSV.exists():
        RESULTS_CSV.unlink()

    # Step 1: encode and measure every clip at every resolution
    for clip in CLIPS:
        references = prepare_clip(clip["name"], clip["source"], fps=clip["fps"])
        for resolution in RESOLUTIONS:
            run_experiment(clip["name"], clip["category"], resolution,
                           references[resolution], model=VMAF_MODELS[resolution])

    # Step 2: calculate BD-rate vs H.264
    analyze_results()

    # Step 3: graphs
    plot_rd_curves()
    
    plot_bd_bars()
    for clip in CLIPS:
        si, ti = measure_siti(f"references/{clip['name']}_1080p.y4m")
        print(f"{clip['name']}: SI {si:.1f}, TI {ti:.1f}")