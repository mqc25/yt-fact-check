"""Score how likely a video's narration is a synthetic (TTS / voice-clone) voice.

Downloads a few short audio clips spread across the video (16 kHz mono WAV, about 2 MB a minute) into
cache/<id>/audio/ and runs them through an open-weights AI-voice detector. Writes cache/<id>/voice_check.md.

  .venv/bin/python -I scripts/voice_check.py <videoId> [<videoId> …]    # 3 clips of 30 s each
  .venv/bin/python -I scripts/voice_check.py <videoId> --clips 5 --len 20
  .venv/bin/python -I scripts/voice_check.py --file some.wav            # any local audio file

Needs the optional audio dependencies (scripts/setup.sh --audio). The weights (1.3 GB) download once into .models/.

Model: tropa-voice-mini, https://huggingface.co/wasitaigeneratedcom/ai-voice-detector-small (Apache-2.0).
The model code below is re-implemented from that repo's detector.py, so no downloaded code is ever run; only
the weights and two JSON files are fetched. Its verdict thresholds are the publisher's: "ai" at a 0.5 % false-
positive rate on their held-out human speech, "human" at or below 0.2, "uncertain" in between. This script adds
"mixed": the overall score is ai but at least one clip is not (seen on a human narrator over a music bed).

READ THE RESULT AS ONE SIGNAL, NOT PROOF. The publisher's benchmarks are its own (it sells a hosted version).
Background music, heavy compression or a voice changer can move the score. Compare it with the channels whose
voice is already known (CALIBRATION.md §3, "voice_check") before letting it move ai_voice.
"""
import argparse
import json
import math
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENV_BIN = ROOT / ".venv" / "bin"
os.environ.setdefault("HF_HOME", str(ROOT / ".models"))  # keep model weights in the project, not ~/.cache
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

REPO = "wasitaigeneratedcom/ai-voice-detector-small"
REVISION = "4858b4064b1f8530def904e6340d2780ad847160"  # pinned: the weights tested on known voices
SR = 16000
# Best audio of the original-language track: yt-dlp ranks the original (language_preference 10) above
# YouTube's auto-dubbed tracks (-1); the filter also refuses any dub outright.
FORMAT = "ba[language_preference>=0]/ba[format_note!*=dubbed]"


# ---- model (re-implemented from the repo's detector.py, Apache-2.0) ------------------------------------------
def build_model(cfg: dict):
    import torch
    import torch.nn as nn
    from transformers import Wav2Vec2Config, Wav2Vec2Model

    class AttentiveStatsPool(nn.Module):
        def __init__(self, dim, bottleneck=128):
            super().__init__()
            self.att = nn.Sequential(nn.Linear(dim, bottleneck), nn.Tanh(), nn.Linear(bottleneck, 1))

        def forward(self, x):
            w = torch.softmax(self.att(x).float(), dim=1).to(x.dtype)
            mu = (w * x).sum(1)
            sd = ((w * x * x).sum(1) - mu * mu).clamp(min=1e-5).sqrt()
            return torch.cat([mu, sd], -1)

    class SLSHead(nn.Module):
        def __init__(self, dim, hidden=256):
            super().__init__()
            self.gate = nn.Linear(dim, 1)
            self.proj = nn.Sequential(nn.LayerNorm(dim), nn.Linear(dim, hidden), nn.GELU())
            self.pool = AttentiveStatsPool(hidden)
            self.cls = nn.Sequential(nn.Linear(2 * hidden, hidden), nn.GELU(), nn.Dropout(0.0), nn.Linear(hidden, 1))

        def forward(self, hs):  # hs: [layers, batch, time, dim]
            w = torch.softmax(self.gate(hs.mean(2)).float(), dim=0).to(hs.dtype)
            x = self.proj((w.unsqueeze(2) * hs).sum(0))
            return self.cls(self.pool(x)).squeeze(-1)

    class Detector(nn.Module):
        def __init__(self):
            super().__init__()
            self.ssl = Wav2Vec2Model(Wav2Vec2Config(**cfg["backbone_config"]))
            self.head = SLSHead(cfg["backbone_config"]["hidden_size"], cfg["head_hidden"])

        def forward(self, wav):  # [batch, samples] float32 at 16 kHz -> one AI logit per window
            wav = (wav - wav.mean(1, keepdim=True)) / (wav.std(1, keepdim=True) + 1e-7)
            return self.head(torch.stack(self.ssl(wav, output_hidden_states=True).hidden_states))

    return Detector()


class VoiceDetector:
    def __init__(self):
        import torch
        from huggingface_hub import hf_hub_download
        from safetensors.torch import load_file

        get = lambda name: hf_hub_download(REPO, name, revision=REVISION)
        cfg = json.loads(Path(get("config.json")).read_text())
        self.head = json.loads(Path(get("serving_head.json")).read_text())
        self.model = build_model(cfg)
        self.model.load_state_dict(load_file(get("model.safetensors")))
        self.model.eval()
        torch.set_num_threads(os.cpu_count() or 1)
        self.win = int(self.head["window_seconds"] * SR)
        self.hop = int(self.head["hop_seconds"] * SR)

    def prob(self, logit: float) -> float:
        c = self.head["calibration"]
        return 1 / (1 + math.exp(-(c["a"] * logit + c["b"])))

    def logits(self, x):
        """One logit per 6 s window (3 s hop), as the publisher scores a file."""
        import numpy as np
        import torch
        if x.size <= self.win:
            w = x[None]
        else:
            starts = list(range(0, x.size - self.win + 1, self.hop))
            if starts[-1] != x.size - self.win:
                starts.append(x.size - self.win)
            w = np.stack([x[s:s + self.win] for s in starts])
        out = []
        with torch.inference_mode():
            for i in range(0, len(w), 8):
                out.append(self.model(torch.from_numpy(w[i:i + 8])).float())
        return torch.cat(out).numpy()

    def score(self, logits) -> float:
        """Calibrated P(AI): the mean of the top 30 % window logits (the publisher's aggregation)."""
        import numpy as np
        k = max(1, math.ceil(self.head["topk_fraction"] * logits.size))
        return self.prob(float(np.sort(logits)[-k:].mean()))

    def verdict(self, p: float) -> str:
        v = self.head["verdict"]
        return "ai" if p >= v["ai"] else "human" if p <= v["human"] else "uncertain"


# ---- audio ------------------------------------------------------------------------------------------------------
def fmt(t: float) -> str:
    return f"{int(t) // 60:02d}-{int(t) % 60:02d}"


def load_audio(path: Path):
    import numpy as np
    ffmpeg = VENV_BIN / "ffmpeg"
    out = subprocess.run([str(ffmpeg if ffmpeg.exists() else "ffmpeg"), "-nostdin", "-v", "error", "-i", str(path),
                          "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(out, np.float32).copy()


def duration(vid: str, env: dict) -> float:
    info = ROOT / "cache" / vid / f"{vid}.info.json"
    if info.exists():
        d = json.loads(info.read_text(encoding="utf-8")).get("duration")
        if d:
            return float(d)
    r = subprocess.run([str(VENV_BIN / "yt-dlp"), "-q", "--no-warnings", "--print", "duration",
                        f"https://www.youtube.com/watch?v={vid}"], capture_output=True, text=True, env=env, timeout=300)
    if r.returncode != 0 or not r.stdout.strip():
        sys.exit(f"could not read the video's duration:\n{r.stderr[-500:]}")
    return float(r.stdout.strip().splitlines()[-1])


def fetch_clips(vid: str, n: int, length: float) -> list[Path]:
    env = dict(os.environ, PATH=f"{VENV_BIN}{os.pathsep}{os.environ.get('PATH', '')}")
    out_dir = ROOT / "cache" / vid / "audio"
    out_dir.mkdir(parents=True, exist_ok=True)
    dur = duration(vid, env)
    length = min(length, dur)
    # Spread clips over 15–85 % of the video: skips intros, outros and most sponsor reads.
    lo, hi = dur * 0.15, max(dur * 0.85 - length, dur * 0.15)
    starts = [lo + (hi - lo) * i / (n - 1) for i in range(n)] if n > 1 else [(dur - length) / 2]
    clips, track_file = [], out_dir / "track.txt"
    for s in starts:
        out = out_dir / f"clip-{fmt(s)}.wav"
        if not out.exists():
            # FORMAT is the original-language track. Never "worstaudio": on videos with YouTube's auto-dubs it
            # picks a synthetic dubbed track (e.g. Arabic), and the detector then rightly calls the voice AI.
            r = subprocess.run(
                [str(VENV_BIN / "yt-dlp"), "-q", "--no-warnings", "-f", FORMAT, "--no-simulate",
                 "--print", "%(format_id)s | %(language)s | %(format_note)s",
                 "--download-sections", f"*{s:.0f}-{s + length:.0f}", "-x", "--audio-format", "wav",
                 "--postprocessor-args", f"ffmpeg:-ac 1 -ar {SR}", "-o", str(out.with_suffix(".%(ext)s")),
                 f"https://www.youtube.com/watch?v={vid}"],
                capture_output=True, text=True, env=env, timeout=600)
            if r.returncode != 0 or not out.exists():
                print(f"clip at {fmt(s)} failed: {r.stderr.strip()[-300:]}", file=sys.stderr)
                continue
            track_file.write_text(r.stdout.strip().splitlines()[-1] + "\n", encoding="utf-8")
        clips.append(out)
    track = track_file.read_text(encoding="utf-8").strip() if track_file.exists() else "unknown (clips from an older run)"
    if "dubbed" in track.lower():
        sys.exit(f"{vid}: the audio track is a dub ({track}); delete cache/{vid}/audio/ and re-run")
    return clips, track


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video_ids", nargs="*", metavar="video_id")
    ap.add_argument("--file", type=Path, help="score a local audio/video file instead of a YouTube video")
    ap.add_argument("--clips", type=int, default=3, help="number of clips (default 3)")
    ap.add_argument("--len", type=float, default=30, help="seconds per clip (default 30)")
    args = ap.parse_args()
    if bool(args.video_ids) == bool(args.file):
        ap.error("give video ids or --file, not both")
    try:
        import numpy as np
        import torch  # noqa: F401
        import transformers  # noqa: F401
    except ImportError:
        sys.exit("audio dependencies missing: run scripts/setup.sh --audio")

    det = VoiceDetector()
    for vid in args.video_ids or [None]:
        check(det, vid, args)


def check(det, vid, args) -> None:
    import numpy as np
    clips, track = fetch_clips(vid, max(1, args.clips), args.len) if vid else ([args.file], "local file")
    if not clips:
        print(f"{vid}: no audio clips downloaded", file=sys.stderr)
        return
    rows, all_logits = [], []
    for clip in clips:
        lg = det.logits(load_audio(clip))
        all_logits.append(lg)
        p = det.score(lg)
        rows.append((clip.stem.removeprefix("clip-").replace("-", ":") if vid else clip.name,
                     lg.size, p, det.verdict(p)))
    overall = det.score(np.concatenate(all_logits))
    verdict = det.verdict(overall)
    # "ai" only when every clip says so. In testing, real synthetic narrators scored ai on every clip, while the one
    # human false positive (a credited narrator over a music bed) was split across clips (0.40 / 0.97 / 1.00).
    if verdict == "ai" and any(r[3] != "ai" for r in rows):
        verdict = "mixed"
    print(f"{vid or args.file.name}: P(AI voice) {overall:.2f} -> {verdict}   (per clip: {', '.join(f'{r[2]:.2f}' for r in rows)})")
    if vid:
        v = det.head["verdict"]
        lines = [f"# Voice check: {vid}", "",
                 f"Detector: [tropa-voice-mini](https://huggingface.co/{REPO}) (scripts/voice_check.py). "
                 f"Verdict bands: ai ≥ {v['ai']:.2f} (0.5 % false positives on the publisher's human speech), "
                 f"human ≤ {v['human']:.2f}, uncertain between; mixed = overall ai but not every clip. One signal, not proof.", "",
                 f"Audio track: {track}", "",
                 "| clip start | windows (6 s) | P(AI voice) | verdict |", "|---|---|---|---|"]
        lines += [f"| {c} | {n} | {p:.2f} | {vd} |" for c, n, p, vd in rows]
        lines += ["", f"**Overall (top 30 % of all windows): {overall:.2f} → {verdict}**", ""]
        out = ROOT / "cache" / vid / "voice_check.md"
        out.write_text("\n".join(lines), encoding="utf-8")
        print(f"-> {out.relative_to(ROOT)}  (clips in cache/{vid}/audio/)")


if __name__ == "__main__":
    main()
