"""Score how likely a video's narration is a synthetic (TTS / voice-clone) voice.

Downloads the audio track, cuts a few short clips spread across the video (16 kHz mono WAV, 1 MB each) into
cache/<id>/audio/ and runs them through an open-weights AI-voice detector. Writes cache/<id>/voice_check.md.

  .venv/bin/python -I scripts/voice_check.py <videoId> [<videoId> …]    # 3 clips of 30 s each
  .venv/bin/python -I scripts/voice_check.py <videoId> --clips 5 --len 20
  .venv/bin/python -I scripts/voice_check.py --file some.wav            # any local audio file

Needs the optional audio dependencies (scripts/setup.sh --audio, or --audio-gpu for an NVIDIA GPU). The weights
(1.3 GB) download once into .models/. It uses the GPU when PyTorch finds one, and goes on with the processor if the
GPU fails (for example, out of memory). YTR_DEVICE=cpu or YTR_DEVICE=cuda forces one.

Model: tropa-voice-mini, https://huggingface.co/wasitaigeneratedcom/ai-voice-detector-small (Apache-2.0).
The model code below is re-implemented from that repo's detector.py, so no downloaded code is ever run; only
the weights and two JSON files are fetched. Its verdict thresholds are the publisher's: "ai" at a 0.5 % false-
positive rate on their held-out human speech, "human" at or below 0.2, "uncertain" in between.

Two passes. Pass 1 scores the clips as they are. Only if that score is above 0.5, pass 2 scores them again with
everything below 500 Hz removed. "ai" needs both passes at the ai threshold. Why: human narration that has been
heavily cleaned up (noise removal; most TED-Ed lessons since 2025) can score up to 1.00 on pass 1, but drops on
pass 2, while synthetic voices stay near 1.00. A failed pass 2 means "uncertain", never "human": a real AI voice
under loud music can fail it too. Extreme noise removal can still push a human voice through both passes.

READ THE RESULT AS ONE SIGNAL, NOT PROOF. The publisher's benchmarks are its own (it sells a hosted version).
Background music, heavy compression or a voice changer can move the score. Compare it with the channels whose
voice is already known (data/CALIBRATION.md §3, "voice_check") before letting it move ai_voice.
"""
import argparse
import json
import math
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # "python -I" leaves the script's folder out
from slots import score_threads, slot, ytdlp  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
VENV_BIN = ROOT / ".venv" / "bin"
FFMPEG = str(VENV_BIN / "ffmpeg") if (VENV_BIN / "ffmpeg").exists() else "ffmpeg"
os.environ.setdefault("HF_HOME", str(ROOT / ".models"))  # keep model weights in the project, not ~/.cache
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

REPO = "wasitaigeneratedcom/ai-voice-detector-small"
REVISION = "4858b4064b1f8530def904e6340d2780ad847160"  # pinned: the weights tested on known voices
SR = 16000
RECHECK_ABOVE = 0.5  # pass 1 score that triggers pass 2
RECHECK_FILTER = "highpass=f=500,highpass=f=500"  # pass 2: cut the low frequencies, 24 dB per octave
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


def pick_device() -> str:
    import torch
    wanted = os.environ.get("YTR_DEVICE", "")
    if wanted not in ("", "cpu", "cuda"):
        sys.exit(f"YTR_DEVICE must be cpu or cuda, not {wanted!r}")
    if wanted == "cuda" and not torch.cuda.is_available():
        sys.exit("YTR_DEVICE=cuda, but PyTorch finds no GPU: see README.md, \"Voice check on an NVIDIA GPU\"")
    return wanted or ("cuda" if torch.cuda.is_available() else "cpu")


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
        torch.set_num_threads(score_threads())
        self.device = "cpu"
        if pick_device() == "cuda":
            try:
                self.model.to("cuda")
                self.device = "cuda"
            except RuntimeError as e:
                self.leave_gpu(e)
        self.win = int(self.head["window_seconds"] * SR)
        self.hop = int(self.head["hop_seconds"] * SR)

    def leave_gpu(self, why: Exception) -> None:
        import torch
        print(f"GPU failed ({str(why).splitlines()[0][:150]}); using the processor instead", file=sys.stderr)
        self.model.to("cpu")
        self.device = "cpu"
        torch.cuda.empty_cache()

    def device_name(self) -> str:
        import torch
        return torch.cuda.get_device_name() if self.device == "cuda" else "processor"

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
        def run():
            with torch.inference_mode():
                return torch.cat([self.model(torch.from_numpy(w[i:i + 8]).to(self.device)).float().cpu()
                                  for i in range(0, len(w), 8)]).numpy()

        try:
            return run()
        except RuntimeError as e:  # includes running out of GPU memory
            if self.device == "cpu":
                raise
            self.leave_gpu(e)
        return run()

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


def load_audio(path: Path, audio_filter: str = "anull"):
    import numpy as np
    out = subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-i", str(path),
                          "-af", audio_filter, "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(out, np.float32).copy()


def duration(path: Path) -> float:
    r = subprocess.run([FFMPEG, "-i", str(path)], capture_output=True, text=True)
    h, m, s = r.stderr.split("Duration:")[1].split(",")[0].strip().split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def fetch_clips(vid: str, n: int, length: float) -> tuple[list[Path], str]:
    """Download the whole original-language audio track once, cut the clips from it, then delete it.

    (YouTube serves a whole 20-minute track in seconds, but a 30 s section takes 20 s or more.)
    """
    out_dir = ROOT / "cache" / vid / "audio"
    out_dir.mkdir(parents=True, exist_ok=True)
    track_file = out_dir / "track.txt"
    clips = sorted(out_dir.glob("clip-*.wav"))
    if len(clips) < n:
        # FORMAT is the original-language track. Never "worstaudio": on videos with YouTube's auto-dubs it
        # picks a synthetic dubbed track (e.g. Arabic), and the detector then rightly calls the voice AI.
        r = ytdlp(vid, "-f", FORMAT, "--no-simulate", "--force-overwrites",
                  "--print", "%(format_id)s | %(language)s | %(format_note)s", "--print", "after_move:filepath",
                  "-o", str(out_dir / "track.%(ext)s"))
        if r.returncode != 0:
            sys.exit(f"{vid}: audio download failed:\n{r.stderr.strip()[-500:]}")
        info, path = r.stdout.strip().splitlines()[-2:]
        track_file.write_text(info + "\n", encoding="utf-8")
        track = Path(path)
        dur = duration(track)
        length = min(length, dur)
        # Spread clips over 15–85 % of the video: skips intros, outros and most sponsor reads.
        lo, hi = dur * 0.15, max(dur * 0.85 - length, dur * 0.15)
        clips = []
        for s in [lo + (hi - lo) * i / (n - 1) for i in range(n)] if n > 1 else [(dur - length) / 2]:
            out = out_dir / f"clip-{fmt(s)}.wav"
            part = out_dir / "part.wav"  # renamed when complete, so a killed run never leaves half a clip
            subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-ss", f"{s:.2f}", "-t", f"{length:.2f}",
                            "-i", str(track), "-ac", "1", "-ar", str(SR), str(part)], check=True)
            part.replace(out)
            clips.append(out)
        track.unlink()
    source = track_file.read_text(encoding="utf-8").strip() if track_file.exists() else "unknown (clips from an older run)"
    if "dubbed" in source.lower():
        sys.exit(f"{vid}: the audio track is a dub ({source}); delete cache/{vid}/audio/ and re-run")
    return clips, source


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
        sys.exit("audio dependencies missing: run scripts/setup.sh --audio (or --audio-gpu)")

    det = None
    for vid in args.video_ids or [None]:
        clips, track = fetch_clips(vid, max(1, args.clips), args.len) if vid else ([args.file], "local file")
        with slot("score", f"voice {vid or args.file.name}"):  # heavy: takes turns with other workers' scoring
            det = det or VoiceDetector()
            check(det, vid, args, clips, track)


def check(det, vid, args, clips, track) -> None:
    import numpy as np
    first = [det.logits(load_audio(clip)) for clip in clips]
    overall = det.score(np.concatenate(first))
    verdict, second, recheck = det.verdict(overall), None, None
    if overall > RECHECK_ABOVE:
        second = [det.logits(load_audio(clip, RECHECK_FILTER)) for clip in clips]
        recheck = det.score(np.concatenate(second))
        if verdict == "ai" and det.verdict(recheck) != "ai":
            verdict = "uncertain"
    rows = [(clip.stem.removeprefix("clip-").replace("-", ":") if vid else clip.name, lg.size, f"{det.score(lg):.2f}",
             f"{det.score(second[i]):.2f}" if second else "not run") for i, (clip, lg) in enumerate(zip(clips, first))]
    pass2 = "not run" if recheck is None else f"{recheck:.2f}"
    print(f"{vid or args.file.name}: P(AI voice) {overall:.2f}, pass 2 {pass2} -> {verdict}   "
          f"(per clip: {', '.join(r[2] for r in rows)})")
    if vid:
        v = det.head["verdict"]
        lines = [f"# Voice check: {vid}", "",
                 f"Detector: [tropa-voice-mini](https://huggingface.co/{REPO}) (scripts/voice_check.py). "
                 f"Verdict bands: ai ≥ {v['ai']:.2f} (0.5 % false positives on the publisher's human speech), "
                 f"human ≤ {v['human']:.2f}, uncertain between. Pass 2 (lows below 500 Hz removed) runs only when pass 1 is above "
                 f"{RECHECK_ABOVE}; ai needs both. A failed pass 2 means uncertain, not human. One signal, not proof.", "",
                 f"Audio track: {track}", "", f"Scored on: {det.device_name()}", "",
                 "| clip start | windows (6 s) | pass 1: P(AI voice) | pass 2: lows removed |", "|---|---|---|---|"]
        lines += [f"| {c} | {n} | {p1} | {p2} |" for c, n, p1, p2 in rows]
        lines += ["", f"**Overall (top 30 % of all windows): pass 1 {overall:.2f}, pass 2 {pass2} → {verdict}**", ""]
        out = ROOT / "cache" / vid / "voice_check.md"
        out.write_text("\n".join(lines), encoding="utf-8")
        print(f"-> {out.relative_to(ROOT)}  (clips in cache/{vid}/audio/)")


if __name__ == "__main__":
    main()
