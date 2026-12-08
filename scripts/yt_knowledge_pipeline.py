"""Catalog public YouTube videos and produce resumable local transcripts."""

import argparse
import contextlib
import ctypes
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import time
import wave
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit, urlunsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "docs/knowledge/traders/catalog.json"
RUNTIME = ROOT / "runtime/youtube-transcripts"
TOOLS = ROOT / ".tools/yt-asr-venv"
WATCH_URL = "https://www.youtube.com/watch?v="
YT_TABS = ("videos", "shorts", "streams")
PRIORITIES = ("core_teaching", "market_recap", "short_clip")
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
CHANNEL_PATH = re.compile(r"/(?:@[^/]+|(?:channel|c|user)/[^/]+)/videos/?")
NONPUBLIC = {"private", "unlisted", "premium_only", "subscriber_only", "needs_auth"}
BLOCKED = re.compile(
    r"\b(?:HTTP(?: Error)?\s+(?:401|403|429)|too many requests|rate.limit(?:ed|ing)?|captcha|"
    r"sign in to confirm|login required|log in to|members.only|join this channel|access denied|"
    r"not a bot|blocked by youtube|verify your age|not available in your country|geo.restricted|"
    r"po token.{0,80}required|required.{0,80}po token)\b",
    re.IGNORECASE,
)
CORE_TITLE = re.compile(
    r"\bvcp\b|\bpivot\b|\bsepa\b|stage\s*[1-4]|trend\s*template|episodic|\bep\b|\beps\b|"
    r"breakout|pullback|swing\s*trad|stop\s*loss|position\s*siz|risk\s*manag|risk\s*reward|"
    r"moving\s*average|\bema\b|\bsma\b|\brsi\b|dual\s*momentum|mean\s*reversion|"
    r"high\s*tight\s*flag|chart\s*pattern|setup|strategy|strategies|rules|school|masterclass|"
    r"how\s+to|leader|topping|correction|breadth|backtest|expectancy|drawdown|unseen\s+market|"
    r"consistent|profit\s*factor|"
    r"教學|策略|選股|買點|賣點|進場|出場|緊縮|量縮|止損|停損|風控|倉位|心法|紀律|突破|交易系統|出入市|止蝕|盈虧比",
    re.IGNORECASE,
)
RECAP_TITLE = re.compile(
    r"盤後|大盤|週報|周報|每[周週日]|市況|盤勢|美股.{0,8}回顧|直播|"
    r"market (?:recap|update|outlook)|weekend report|live client q&a|private client q&a|"
    r"speedway|porsche|drumming|music video",
    re.IGNORECASE,
)
FINANCE_PROMPT = (
    "美股交易教學：VCP 波動收縮形態、Mark Minervini Stage 2 趨勢樣板、"
    "Pivot 樞軸點突破、RS 相對強度、EMA10、EMA21、SMA50、SMA150、SMA200、"
    "Stop Loss 停損、盈虧比、量能枯竭。"
)
EN_FINANCE_PROMPT = (
    "US stock swing trading: VCP Volatility Contraction Pattern, Mark Minervini SEPA "
    "Stage 2 Trend Template, Qullamaggie Episodic Pivot EP, High Tight Flag, ADR, "
    "EMA10, EMA21, SMA50, SMA150, SMA200, RSI(2), Dual Momentum, Relative Strength RS, "
    "Stop Loss, R-Multiple, Progressive Exposure."
)
ASR_SOURCE = "local_faster_whisper_large_v3"


class PipelineError(RuntimeError):
    pass


class YouTubeBlocked(PipelineError):
    pass


def report(message):
    print(message, file=sys.stderr, flush=True)


def configure_workspace():
    temp = TOOLS / "tmp"
    temp.mkdir(parents=True, exist_ok=True)
    os.environ.update(
        TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp),
        HF_HOME=str(TOOLS / "huggingface"),
        HF_HUB_CACHE=str(TOOLS / "huggingface/hub"),
        HF_XET_CACHE=str(TOOLS / "huggingface/xet"),
        HF_HUB_DISABLE_IMPLICIT_TOKEN="1",
        PYTHONDONTWRITEBYTECODE="1",
    )
    tempfile.tempdir = str(temp)
    sys.dont_write_bytecode = True


@contextlib.contextmanager
def catalog_lock():
    """Serialize commands so catalog refresh and transcription cannot overwrite each other."""
    RUNTIME.mkdir(parents=True, exist_ok=True)
    with (RUNTIME / ".catalog.lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise PipelineError("Another pipeline command holds the catalog lock") from exc
        yield


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=tempfile.gettempdir(), encoding="utf-8", newline="\n", delete=False, mode="w"
    ) as temporary:
        temp_path = Path(temporary.name)
        try:
            temporary.write(text)
            temporary.close()
            temp_path.replace(path)
        finally:
            temporary.close()
            temp_path.unlink(missing_ok=True)


def write_json(path, value):
    write_text(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def yt_dlp(*args):
    cmd = [
        sys.executable, "-B", "-m", "yt_dlp",
        "--ignore-config", "--no-plugin-dirs", "--no-cache-dir",
        "--no-cookies", "--no-cookies-from-browser",
        "--retries", "0", "--fragment-retries", "0", "--extractor-retries", "0",
        "--socket-timeout", "35", "--no-progress",
    ]
    if shutil.which("node"):
        cmd.extend(("--js-runtimes", "node"))
    result = subprocess.run(
        [*cmd, *args], capture_output=True, encoding="utf-8", errors="replace",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    diagnostics = result.stderr.strip()
    block = next((line for line in diagnostics.splitlines() if BLOCKED.search(line)), None)
    if block:
        raise YouTubeBlocked(block)
    if result.returncode:
        raise PipelineError(diagnostics or f"yt-dlp exited with code {result.returncode}")
    if diagnostics:
        report(diagnostics)
    return result.stdout


def classify(title, duration, tab):
    if tab == "shorts" or (duration is not None and 0 < duration <= 90):
        return "short_clip"
    headline = re.split(r"[｜|]", title, maxsplit=1)[0]
    if RECAP_TITLE.search(headline) and not CORE_TITLE.search(headline):
        return "market_recap"
    return "core_teaching" if CORE_TITLE.search(title) else "market_recap"


def merge_entries(videos, entries, tab):
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        video_id = entry.get("id") or ""
        title = entry.get("title") or ""
        if (
            not VIDEO_ID.fullmatch(video_id)
            or entry.get("availability") in NONPUBLIC
            or not title.strip()
            or title in {"[Private video]", "[Deleted video]", "Private video", "Deleted video"}
        ):
            continue
        row = videos.setdefault(video_id, {"video_id": video_id, "status": "pending"})
        row.update(title=title, url=WATCH_URL + video_id)
        for key in ("duration", "upload_date", "view_count", "live_status"):
            value = entry.get(key)
            if value is not None or key not in row:
                row[key] = value
        if row.get("channel_tab") != "shorts" or tab == "shorts":
            row.update(channel_tab=tab, priority=classify(title, row["duration"], tab))


def update_catalog(args, catalog):
    url = urlsplit(args.channel)
    if (
        url.scheme != "https" or url.netloc.lower() not in {"www.youtube.com", "youtube.com"}
        or not CHANNEL_PATH.fullmatch(url.path) or url.query or url.fragment
    ):
        raise PipelineError("--channel must be an https://www.youtube.com channel /videos URL")
    base_path = url.path.rstrip("/").removesuffix("/videos")
    channel = catalog["channels"].setdefault(args.youtuber, {"videos": {}})
    channel_url = urlunsplit(("https", "www.youtube.com", base_path + "/videos", "", ""))
    if channel.get("channel_url", channel_url).casefold() != channel_url.casefold():
        raise PipelineError(f"{args.youtuber} already tracks {channel['channel_url']}")
    channel.update(channel_url=channel_url, language=args.language or channel.get("language") or "yue")
    channel["catalog_complete"] = False
    current_ids = set()
    optional_tab_absent = re.compile(r"(?:does not have|has no).*(?:shorts|streams).*tab", re.I)
    for tab in YT_TABS:
        if tab != "videos":
            time.sleep(random.uniform(2, 4))
        tab_url = urlunsplit(("https", "www.youtube.com", f"{base_path}/{tab}", "", ""))
        try:
            page = json.loads(
                yt_dlp("--flat-playlist", "--dump-single-json", "--sleep-requests", "2", "--", tab_url)
            )
        except YouTubeBlocked:
            raise
        except PipelineError as exc:
            if tab == "videos" or not optional_tab_absent.search(str(exc)):
                raise
            report(str(exc))
            continue
        entries = page.get("entries")
        if not isinstance(entries, list):
            raise PipelineError(f"yt-dlp did not return a playlist for {tab_url}")
        current = {}
        merge_entries(current, entries, tab)
        current_ids.update(current)
        merge_entries(channel["videos"], entries, tab)
        write_json(CATALOG, catalog)
        report(f"{tab}: {len(current)} public listings")
    for video_id, row in channel["videos"].items():
        row["currently_listed"] = video_id in current_ids
    channel.update(catalog_complete=True, checked_at=datetime.now(timezone.utc).isoformat())
    write_json(CATALOG, catalog)
    counts = Counter(channel["videos"][video_id]["priority"] for video_id in current_ids)
    print(json.dumps({"total": len(current_ids), **{p: counts[p] for p in PRIORITIES}}, ensure_ascii=False))


def manual_caption_urls(metadata, language):
    ranked = []
    for code, tracks in (metadata.get("subtitles") or {}).items():
        canonical = code.lower().replace("_", "-")
        base = canonical.split("-")[0]
        for track in tracks:
            named_cantonese = "cantonese" in (track.get("name") or "").casefold()
            if language == "yue":
                if base == "yue" or named_cantonese:
                    rank = 0
                elif canonical in {"zh-hk", "zh-hant", "zh-tw"}:
                    rank = 1
                elif base == "zh":
                    rank = 2
                else:
                    continue
            elif base == language:
                rank = 0 if canonical == language else 1
            else:
                continue
            url = urlsplit(track.get("url") or "")
            params = parse_qs(url.query, keep_blank_values=True)
            if (
                track.get("ext") == "json3" and url.scheme == "https"
                and url.netloc.lower() in {"www.youtube.com", "youtube.com"}
                and url.path == "/api/timedtext" and "tlang" not in params
                and "asr" not in [kind.casefold() for kind in params.get("kind", [])]
            ):
                ranked.append((rank, canonical, url.geturl()))
    for _, _, url in sorted(ranked, key=lambda item: item[:2]):
        yield url


def parse_caption_events(document):
    segments = []
    for event in document.get("events", ()):
        text = "".join(bit.get("utf8", "") for bit in event.get("segs", ())).strip()
        start = event.get("tStartMs")
        duration = event.get("dDurationMs")
        if text and isinstance(start, (int, float)) and isinstance(duration, (int, float)):
            if start >= 0 and duration > 0:
                segments.append({"start": start / 1000, "end": (start + duration) / 1000, "text": text})
    return sorted(segments, key=lambda segment: segment["start"])


def caption_usable(segments, duration, language):
    if not duration or len(segments) < 3:
        return False
    text = " ".join(segment["text"] for segment in segments)
    characters = sum(char.isalnum() for char in text)
    minimum = 0.8 if language == "yue" else 1.5
    if not minimum <= characters / duration <= 28:
        return False
    if language == "yue" and len(re.findall(r"[\u3400-\u9fff]", text)) < characters * 0.25:
        return False
    if language == "en" and len(re.findall(r"[A-Za-z]", text)) < characters * 0.65:
        return False
    if len({segment["text"].strip() for segment in segments}) < len(segments) / 2:
        return False
    coverage = end = 0
    for segment in segments:
        start = max(end, segment["start"])
        end = max(end, min(duration, segment["end"]))
        coverage += max(0, end - start)
    return end >= duration * 0.75 and coverage >= duration * 0.45


def fetch_manual_captions(metadata, language):
    for url in manual_caption_urls(metadata, language):
        try:
            request = Request(url, headers={"User-Agent": metadata.get("http_headers", {}).get(
                "User-Agent", "Mozilla/5.0"
            )})
            with urlopen(request, timeout=35) as response:
                segments = parse_caption_events(json.load(response))
        except HTTPError as exc:
            if exc.code in {401, 403, 429}:
                raise YouTubeBlocked(f"YouTube captions: {exc}") from exc
            report(f"YouTube manual captions unavailable: {exc}")
            continue
        except (URLError, ValueError) as exc:
            report(f"YouTube manual captions unavailable: {exc}")
            continue
        if caption_usable(segments, metadata.get("duration"), language):
            return segments
    return None


def find_ffmpeg(explicit):
    reach_root = Path(os.environ.get("AGENT_REACH_HOME") or Path.home() / ".agent-reach")
    reach = reach_root / "tools/ffmpeg/bin"
    candidates = [explicit] if explicit else [reach / "ffmpeg.exe", reach / "ffmpeg", shutil.which("ffmpeg")]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return Path(candidate).resolve()
    raise PipelineError("ffmpeg executable not found. Set --ffmpeg or install it on PATH.")


def download_audio(video_url, directory, ffmpeg):
    yt_dlp(
        "--no-playlist", "--match-filters", "availability = public",
        "-f", "bestaudio", "--ffmpeg-location", str(ffmpeg),
        "--sleep-interval", "2", "--max-sleep-interval", "4",
        "-o", str(directory / "source.%(ext)s"), "--", video_url,
    )
    audio = list(directory.glob("source.*"))
    if len(audio) != 1:
        raise PipelineError("yt-dlp did not produce one audio file")
    wav = directory / "audio.wav"
    result = subprocess.run(
        [str(ffmpeg), "-nostdin", "-hide_banner", "-loglevel", "error", "-i", str(audio[0]),
         "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)],
        capture_output=True, encoding="utf-8", errors="replace",
    )
    if result.returncode:
        raise PipelineError(f"ffmpeg: {result.stderr.strip()}")
    return wav


@contextlib.contextmanager
def cuda_dll_directories():
    """Keep Win32 search handles and loaded NVIDIA dependencies alive during inference."""
    if os.name != "nt":
        yield
        return
    site_packages = Path(sysconfig.get_path("purelib"))
    nvidia = site_packages / "nvidia"
    dlls = {
        name: next(iter(sorted(nvidia.rglob(name))), None)
        for name in ("cublasLt64_12.dll", "cublas64_12.dll", "cudnn64_9.dll")
    }
    directories = sorted({path.parent for path in dlls.values() if path is not None})
    old_path = os.environ.get("PATH", "")
    with contextlib.ExitStack() as stack:
        for directory in directories:
            stack.enter_context(os.add_dll_directory(str(directory)))
        if directories:
            # CTranslate2 and cuDNN also load dependencies through the legacy Win32 search path.
            os.environ["PATH"] = os.pathsep.join([*(str(path) for path in directories), old_path])
        try:
            libraries = [ctypes.WinDLL(str(path)) for path in dlls.values() if path is not None]
            yield
        finally:
            os.environ["PATH"] = old_path
            libraries = []


class LocalASR:
    def __init__(self, device, compute_type, stack):
        self.requested_device = device
        self.cuda_compute_type = compute_type
        self.stack = stack
        self.device = None
        self.model = None
        self.batched = None

    def decode(self, wav, language, device):
        if self.model is None or self.device != device:
            if device == "cuda":
                self.stack.enter_context(cuda_dll_directories())
                import ctranslate2

                if not ctranslate2.get_cuda_device_count():
                    raise PipelineError("CTranslate2 did not detect a CUDA device")
            from faster_whisper import BatchedInferencePipeline, WhisperModel

            compute_type = self.cuda_compute_type if device == "cuda" else "int8"
            report(f"Loading large-v3 on {device} ({compute_type})")
            self.model = WhisperModel(
                "large-v3", device=device, compute_type=compute_type,
                download_root=str(TOOLS / "huggingface/hub"),
            )
            self.batched = BatchedInferencePipeline(model=self.model)
            self.device = device
        import numpy as np

        started = time.perf_counter()
        # ffmpeg already converts the input to mono 16 kHz signed 16-bit PCM.
        with wave.open(str(wav), "rb") as audio:
            if (audio.getnchannels(), audio.getframerate(), audio.getsampwidth()) != (1, 16000, 2):
                raise PipelineError("Expected mono 16 kHz signed 16-bit PCM from ffmpeg")
            samples = np.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2").astype(np.float32)
        samples /= 32768.0
        prompt = FINANCE_PROMPT if language == "yue" else None
        batch_size = 8 if device == "cuda" else 4
        segments, info = self.batched.transcribe(
            samples, language=language, vad_filter=True, condition_on_previous_text=False,
            initial_prompt=prompt, without_timestamps=False, word_timestamps=False,
            batch_size=batch_size,
        )
        result = [
            {"start": segment.start, "end": segment.end, "text": segment.text.strip()}
            for segment in segments if segment.end > segment.start and segment.text.strip()
        ]
        if not result:
            raise PipelineError("large-v3 returned no text")
        return result, info.duration, time.perf_counter() - started

    def transcribe(self, wav, language):
        device = self.device or ("cuda" if self.requested_device == "auto" else self.requested_device)
        try:
            return self.decode(wav, language, device)
        except (RuntimeError, OSError) as exc:
            if self.requested_device != "auto" or device != "cuda":
                raise
            report(f"CUDA failed ({exc}). Falling back to CPU.")
            self.model = None
            self.batched = None
            return self.decode(wav, language, "cpu")


def transcript_text(segments, normalize):
    return "\n".join(normalize(" ".join(segment["text"].split())) for segment in segments).strip() + "\n"


def complete_transcript(clean, result, normalize):
    text = transcript_text(result["segments"], normalize)
    result["char_count"] = sum(not char.isspace() for char in text)
    if not result["char_count"]:
        raise PipelineError("Transcript is empty")
    if not clean.exists() or clean.read_text(encoding="utf-8") != text:
        write_text(clean, text)
    return {
        key: result.get(key)
        for key in ("transcript_source", "device", "compute_type", "elapsed_sec",
                    "asr_elapsed_sec", "audio_duration_sec", "char_count", "language")
    } | {"status": "transcribed"}


def recover_transcript(raw, clean, video, language, normalize):
    if not raw.exists():
        return None
    try:
        result = read_json(raw)
        segments = result["segments"]
        if (
            result["video_id"] == video["video_id"] and result["language"] == language
            and result["transcript_source"] in {ASR_SOURCE, "yt_manual_cc"}
            and segments and all(
                math.isfinite(s["start"]) and math.isfinite(s["end"])
                and 0 <= s["start"] < s["end"] and isinstance(s["text"], str)
                for s in segments
            )
        ):
            return complete_transcript(clean, result, normalize)
    except (ValueError, KeyError, TypeError, PipelineError) as exc:
        report(f"{video['video_id']}: cannot resume from raw transcript ({exc})")
    return None


def process_video(args, video, language, asr, scratch):
    started = time.perf_counter()
    video_url = WATCH_URL + video["video_id"]
    metadata_options = ["--no-playlist", "--skip-download", "--ignore-no-formats-error", "--dump-single-json"]
    if args.force_local or args.ffmpeg:
        metadata_options.extend(("--ffmpeg-location", str(find_ffmpeg(args.ffmpeg))))
    metadata = json.loads(yt_dlp(*metadata_options, "--", video_url))
    if metadata.get("id") != video["video_id"] or metadata.get("availability") != "public":
        raise PipelineError(
            f"Public availability could not be confirmed ({metadata.get('availability')!r})"
        )
    if metadata.get("live_status") in {"is_live", "is_upcoming", "post_live"}:
        raise PipelineError(f"Video is not a completed upload ({metadata['live_status']})")
    for key in ("duration", "upload_date", "view_count"):
        if metadata.get(key) is not None:
            video[key] = metadata[key]
    segments = None if args.force_local else fetch_manual_captions(metadata, language)
    device = compute_type = asr_seconds = None
    duration = metadata.get("duration")
    source = "yt_manual_cc"
    if segments is None:
        source = ASR_SOURCE
        with tempfile.TemporaryDirectory(dir=scratch, prefix=f"{video['video_id']}-") as temp:
            wav = download_audio(video_url, Path(temp), find_ffmpeg(args.ffmpeg))
            try:
                segments, duration, asr_seconds = asr.transcribe(wav, language)
            except (RuntimeError, OSError, ValueError, ImportError) as exc:
                raise PipelineError(f"Local ASR failed. Tier 3 requires cloud configuration. {exc}") from exc
        device = asr.device
        compute_type = args.compute_type if device == "cuda" else "int8"
    return {
        "video_id": video["video_id"], "title": video["title"], "url": video_url,
        "language": language, "transcript_source": source, "device": device,
        "compute_type": compute_type, "elapsed_sec": round(time.perf_counter() - started, 3),
        "asr_elapsed_sec": round(asr_seconds, 3) if asr_seconds is not None else None,
        "audio_duration_sec": duration, "segments": segments,
    }


def transcribe(args, catalog):
    channel = catalog["channels"].get(args.youtuber)
    if not channel:
        raise PipelineError(f"{args.youtuber} has no catalog. Run catalog first.")
    language = args.language or channel.get("language", "yue")
    if language == "yue":
        from opencc import OpenCC

        normalize = OpenCC("s2hk").convert
    else:
        normalize = str
    videos = channel["videos"]
    if args.video_ids:
        ids = list(dict.fromkeys(args.video_ids))
        missing = [video_id for video_id in ids if video_id not in videos]
        if missing:
            raise PipelineError("IDs absent from this channel catalog: " + ", ".join(missing))
    else:
        ids = [
            video_id for video_id, row in videos.items()
            if row.get("currently_listed", True) and row.get("priority") == args.priority
            and row.get("live_status") not in {"is_live", "is_upcoming", "post_live"}
        ]

    folder = RUNTIME / args.youtuber
    scratch = folder / "tmp"
    scratch.mkdir(parents=True, exist_ok=True)
    attempts = failures = 0
    with contextlib.ExitStack() as stack:
        asr = LocalASR(args.device, args.compute_type, stack)
        for video_id in ids:
            if not VIDEO_ID.fullmatch(video_id):
                raise PipelineError(f"Invalid video ID in catalog: {video_id!r}")
            video = videos[video_id]
            raw, clean = folder / "raw" / f"{video_id}.json", folder / "clean" / f"{video_id}.txt"
            recovered = recover_transcript(raw, clean, video, language, normalize)
            if recovered:
                if any(video.get(key) != value for key, value in recovered.items()) or "last_error" in video:
                    video.update(recovered)
                    video.pop("last_error", None)
                    write_json(CATALOG, catalog)
                report(f"{video_id}: already transcribed")
                continue
            if args.limit is not None and attempts >= args.limit:
                break
            if attempts:
                time.sleep(random.uniform(2, 4))
            attempts += 1
            report(f"{video_id}: {video['title']}")
            try:
                result = process_video(args, video, language, asr, scratch)
                write_json(raw, result)
                video.update(complete_transcript(clean, result, normalize))
                video.pop("last_error", None)
                report(f"{video_id}: {video['transcript_source']}, {video['device']}, "
                       f"{video['elapsed_sec']} s, {video['char_count']} chars")
            except PipelineError as exc:
                video.update(status="pending", last_error=str(exc))
                if isinstance(exc, YouTubeBlocked):
                    write_json(CATALOG, catalog)
                    raise
                failures += 1
                report(f"{video_id}: {exc}")
            write_json(CATALOG, catalog)
        asr.model = None
        asr.batched = None
    return 1 if failures else 0


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    catalog = commands.add_parser("catalog", help="Refresh public YouTube channel listings")
    catalog.add_argument("--channel", required=True, help="YouTube channel /videos URL")
    transcribe = commands.add_parser("transcribe", help="Transcribe catalog entries")
    selection = transcribe.add_mutually_exclusive_group(required=True)
    selection.add_argument(
        "--video-ids", nargs="+", action="extend",
        help="Catalog video IDs. For a leading dash, use --video-ids=-VIDEOID.",
    )
    selection.add_argument("--limit", type=int, help="Maximum new attempts")
    transcribe.add_argument("--priority", choices=PRIORITIES, default="core_teaching")
    transcribe.add_argument("--device", choices=("cuda", "cpu", "auto"), default="cuda")
    transcribe.add_argument("--compute-type", choices=("int8_float16", "float16"), default="int8_float16")
    transcribe.add_argument("--force-local", action="store_true", help="Skip manual captions for new attempts")
    transcribe.add_argument("--ffmpeg", type=Path, help="Path to ffmpeg executable")
    for command in (catalog, transcribe):
        command.add_argument("--youtuber", required=True, help="Local catalog slug")
        command.add_argument("--language", choices=("yue", "en"), help="Override channel language")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", args.youtuber):
        parser.error("--youtuber must be a lowercase alphanumeric slug")
    if getattr(args, "limit", None) is not None and args.limit <= 0:
        parser.error("--limit must be positive")
    if any(not VIDEO_ID.fullmatch(video_id) for video_id in (getattr(args, "video_ids", None) or ())):
        parser.error("--video-ids must be YouTube video IDs")
    return args


def main():
    args = parse_args()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    configure_workspace()
    try:
        with catalog_lock():
            catalog = read_json(CATALOG) if CATALOG.exists() else {"version": 1, "channels": {}}
            if args.command == "catalog":
                update_catalog(args, catalog)
                return 0
            return transcribe(args, catalog)
    except (PipelineError, OSError, ValueError, ImportError) as exc:
        report(str(exc))
        return 2


if __name__ == "__main__":
    sys.exit(main())
