import math
import os
import re
import struct
import wave

FILLER_WORDS = (
    "um",
    "uh",
    "erm",
    "like",
    "basically",
    "actually",
    "literally",
    "you know",
)


def _count_filler_words(transcript_text):
    text = (transcript_text or "").lower()
    if not text:
        return 0, []
    found = []
    total = 0
    for phrase in FILLER_WORDS:
        matches = re.findall(rf"\b{re.escape(phrase)}\b", text)
        if matches:
            total += len(matches)
            found.append(f"{phrase} ({len(matches)})")
    return total, found


def analyze_audio_metrics(audio_path=None, transcript_text=""):
    filler_count, filler_found = _count_filler_words(transcript_text)
    word_count = len(re.findall(r"\b\w+\b", transcript_text or ""))

    if not audio_path or not os.path.isfile(audio_path):
        return {
            "available": False,
            "audio_duration_seconds": None,
            "speech_duration_seconds": None,
            "silence_duration_seconds": None,
            "pause_count": None,
            "speaking_rate_wpm": None,
            "filler_word_count": filler_count if transcript_text else None,
            "filler_words_found": filler_found,
            "pronunciation_score": None,
            "note": "No recorded audio attached; communication scores are transcript-based estimates.",
        }

    try:
        with wave.open(audio_path, "rb") as wf:
            channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            nframes = wf.getnframes()
            raw_frames = wf.readframes(nframes)
    except (wave.Error, EOFError, OSError):
        return {
            "available": False,
            "audio_duration_seconds": None,
            "speech_duration_seconds": None,
            "silence_duration_seconds": None,
            "pause_count": None,
            "speaking_rate_wpm": None,
            "filler_word_count": filler_count if transcript_text else None,
            "filler_words_found": filler_found,
            "pronunciation_score": None,
            "note": "Uploaded audio could not be decoded as PCM WAV; communication scores are transcript-based estimates.",
        }

    if framerate <= 0 or nframes <= 0 or sampwidth != 2:
        return {
            "available": False,
            "audio_duration_seconds": None,
            "speech_duration_seconds": None,
            "silence_duration_seconds": None,
            "pause_count": None,
            "speaking_rate_wpm": None,
            "filler_word_count": filler_count if transcript_text else None,
            "filler_words_found": filler_found,
            "pronunciation_score": None,
            "note": "Audio stream was empty or unsupported format; communication scores are transcript-based estimates.",
        }

    total_samples = len(raw_frames) // 2
    samples = struct.unpack(f"<{total_samples}h", raw_frames[: total_samples * 2])
    if channels > 1:
        samples = samples[::channels]

    total_duration = len(samples) / float(framerate)
    frame_len = max(1, int(framerate * 0.1))  # 100ms analysis frames
    frame_rms = []
    for start in range(0, len(samples), frame_len):
        chunk = samples[start : start + frame_len]
        if not chunk:
            continue
        mean_sq = sum(s * s for s in chunk) / float(len(chunk))
        frame_rms.append(math.sqrt(mean_sq))

    if not frame_rms:
        speech_frames = 0
        pause_count = 0
    else:
        peak_rms = max(frame_rms)
        threshold = max(250.0, peak_rms * 0.12)
        is_speech = [rms >= threshold for rms in frame_rms]
        speech_frames = sum(1 for flag in is_speech if flag)

        # Count silent gaps >= 0.4s (4 frames) that occur between speech segments
        pause_count = 0
        seen_speech = False
        silent_run = 0
        for flag in is_speech:
            if flag:
                if seen_speech and silent_run >= 4:
                    pause_count += 1
                seen_speech = True
                silent_run = 0
            elif seen_speech:
                silent_run += 1

    speech_duration = round(speech_frames * 0.1, 2)
    silence_duration = round(max(0.0, total_duration - speech_duration), 2)
    speaking_rate_wpm = (
        round((word_count / speech_duration) * 60.0, 1)
        if speech_duration >= 0.5 and word_count > 0
        else None
    )

    return {
        "available": True,
        "audio_duration_seconds": round(total_duration, 2),
        "speech_duration_seconds": speech_duration,
        "silence_duration_seconds": silence_duration,
        "pause_count": pause_count,
        "speaking_rate_wpm": speaking_rate_wpm,
        "filler_word_count": filler_count,
        "filler_words_found": filler_found,
        "pronunciation_score": None,
        "note": "Measured from browser-recorded WAV audio (duration, pauses, speaking rate); language quality scores remain transcript-based estimates.",
    }
