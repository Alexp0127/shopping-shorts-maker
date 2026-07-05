#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_short.py  —  이미지 + 대본 → 세로 쇼핑 쇼츠(mp4) 자동 생성기

파이프라인:
  1) 대본 각 줄을 edge-tts(무료)로 한국어 내레이션 음성 생성 + 단어 타이밍 수집
  2) 각 이미지에 Ken Burns(줌) 효과 부여, 내레이션 길이에 맞춰 표시
  3) 단어 타이밍으로 word-pop 스타일 ASS 자막 생성
  4) (선택) 배경음악 믹싱
  5) ffmpeg로 1080x1920 / 30fps mp4 출력

사용:
  python3 make_short.py project.json
  python3 make_short.py project.json --out my_short.mp4

project.json 예시는 README 참고. 오디오를 직접 넣고 싶으면
각 scene 에 "audio": "path.mp3" 를 지정하면 TTS를 건너뜁니다.
"""

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile

# ---------------------------------------------------------------------------
# 설정 기본값
# ---------------------------------------------------------------------------
W, H, FPS = 1080, 1920, 30
DEFAULT_VOICE = "ko-KR-SunHiNeural"   # 여성. 남성: ko-KR-InJoonNeural
WORDS_PER_CAPTION = 3                  # 자막 한 덩어리에 들어갈 최대 단어 수
GAP = 0.25                             # scene 사이 여유(초)


# ---------------------------------------------------------------------------
# 1) TTS + 단어 타이밍
# ---------------------------------------------------------------------------
async def _tts(text, voice, rate, mp3_path):
    """edge-tts로 음성 생성. (offset, duration, text) 단어 리스트 반환. 단위=초."""
    import edge_tts
    comm = edge_tts.Communicate(text, voice, rate=rate)
    words = []
    with open(mp3_path, "wb") as f:
        async for ch in comm.stream():
            if ch["type"] == "audio":
                f.write(ch["data"])
            elif ch["type"] == "WordBoundary":
                # edge-tts 단위는 100ns → 초 변환
                words.append((ch["offset"] / 1e7, ch["duration"] / 1e7, ch["text"]))
    return words


def synth_tts(text, voice, rate, mp3_path):
    return asyncio.run(_tts(text, voice, rate, mp3_path))


def media_duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", path],
        capture_output=True, text=True,
    ).stdout.strip()
    try:
        return float(out)
    except ValueError:
        return 0.0


# ---------------------------------------------------------------------------
# 2) 자막(ASS) 생성  — word-pop 스타일
# ---------------------------------------------------------------------------
def _ass_time(t):
    h = int(t // 3600); t -= h * 3600
    m = int(t // 60); t -= m * 60
    s = int(t)
    cs = int(round((t - s) * 100))
    if cs == 100:
        cs = 0; s += 1
    return f"{h:d}:{m:02d}:{s:02d}.{cs:02d}"


def build_ass(caption_events, font="Arial", fontsize=90):
    """caption_events: list of (start, end, text) in seconds (전체 타임라인 기준)."""
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Pop,{font},{fontsize},&H00FFFFFF,&H00000000,&H80000000,-1,1,6,3,2,80,80,360,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    for start, end, text in caption_events:
        text = text.replace("\n", " ").strip()
        if not text:
            continue
        # 살짝 튀어나오는 팝 애니메이션
        eff = "{\\fad(60,60)\\t(0,120,\\fscx115\\fscy115)\\t(120,220,\\fscx100\\fscy100)}"
        lines.append(
            f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},Pop,,0,0,0,,{eff}{text}"
        )
    return header + "\n".join(lines) + "\n"


def chunk_words(words, base_offset, seg_duration, max_words=WORDS_PER_CAPTION):
    """단어 리스트를 자막 덩어리로. 반환: (start,end,text) 전체 타임라인 기준."""
    events = []
    if not words:
        return events
    i = 0
    while i < len(words):
        group = words[i:i + max_words]
        start = base_offset + group[0][0]
        last = group[-1]
        end = base_offset + last[0] + last[1]
        text = " ".join(w[2] for w in group)
        events.append((start, end, text))
        i += max_words
    # 마지막 자막은 scene 끝까지 유지
    if events:
        s, _, t = events[-1]
        events[-1] = (s, base_offset + seg_duration, t)
    return events


# ---------------------------------------------------------------------------
# 3) 이미지 → Ken Burns 클립
# ---------------------------------------------------------------------------
def make_clip(image, duration, out_path, zoom="in"):
    """이미지를 9:16로 채우고 천천히 줌하는 클립 생성."""
    frames = max(1, int(round(duration * FPS)))
    # 살짝 오버스케일(1.4x) 후 zoompan → 떨림 최소화하면서 가볍게
    SS = 1.25
    cw, ch = int(W * SS), int(H * SS)
    if zoom == "in":
        z = "min(zoom+0.0012,1.20)"
    elif zoom == "out":
        z = "if(eq(on,0),1.20,max(zoom-0.0012,1.0))"
    else:
        z = "1.10"
    vf = (
        f"scale={cw}:{ch}:force_original_aspect_ratio=increase,"
        f"crop={cw}:{ch},"
        f"zoompan=z='{z}':d={frames}:s={W}x{H}:fps={FPS}:"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)',"
        f"setsar=1"
    )
    # 단일 이미지 → zoompan d=frames 로 길이 제어. -frames:v 로 정확히 캡.
    cmd = [
        "ffmpeg", "-y", "-loop", "1", "-i", image,
        "-vf", vf, "-frames:v", str(frames),
        "-c:v", "libx264", "-preset", "ultrafast",
        "-pix_fmt", "yuv420p", "-r", str(FPS), out_path,
    ]
    subprocess.run(cmd, check=True, capture_output=True)


# ---------------------------------------------------------------------------
# 메인 빌드
# ---------------------------------------------------------------------------
def build(project, out_path):
    voice = project.get("voice", DEFAULT_VOICE)
    rate = project.get("rate", "+0%")
    bgm = project.get("bgm")
    bgm_volume = project.get("bgm_volume", 0.18)
    scenes = project["scenes"]

    workdir = tempfile.mkdtemp(prefix="short_")
    clip_files = []
    audio_files = []
    caption_events = []
    timeline = 0.0

    for idx, sc in enumerate(scenes):
        image = sc["image"]
        if not os.path.exists(image):
            sys.exit(f"[에러] 이미지를 찾을 수 없습니다: {image}")
        text = sc.get("text", "").strip()

        seg_mp3 = os.path.join(workdir, f"a{idx}.mp3")
        words = []
        if sc.get("audio"):
            # 직접 제공한 오디오 사용
            subprocess.run(["ffmpeg", "-y", "-i", sc["audio"], seg_mp3],
                           check=True, capture_output=True)
        elif text:
            print(f"  · scene {idx+1} 내레이션 생성…")
            words = synth_tts(text, voice, rate, seg_mp3)
        else:
            # 텍스트/오디오 없으면 무음 (표시 시간 지정 필요)
            dur = float(sc.get("duration", 2.5))
            subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-t", f"{dur}",
                            "-i", "anullsrc=r=44100:cl=stereo", seg_mp3],
                           check=True, capture_output=True)

        dur = media_duration(seg_mp3)
        if dur <= 0:
            dur = float(sc.get("duration", 2.5))
        dur += GAP  # scene 끝 여유

        # 자막
        caption_events.extend(chunk_words(words, timeline, dur))

        # 이미지 클립
        clip = os.path.join(workdir, f"c{idx}.mp4")
        make_clip(image, dur, clip, zoom=sc.get("zoom", "in" if idx % 2 == 0 else "out"))
        clip_files.append(clip)
        audio_files.append(seg_mp3)
        timeline += dur

    total = timeline

    # --- 비디오 이어붙이기 ---
    concat_txt = os.path.join(workdir, "concat.txt")
    with open(concat_txt, "w") as f:
        for c in clip_files:
            f.write(f"file '{c}'\n")
    video_cat = os.path.join(workdir, "video.mp4")
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0",
                    "-i", concat_txt, "-c", "copy", video_cat],
                   check=True, capture_output=True)

    # --- 오디오 이어붙이기 ---
    a_concat = os.path.join(workdir, "aconcat.txt")
    with open(a_concat, "w") as f:
        for a in audio_files:
            f.write(f"file '{a}'\n")
    voice_cat = os.path.join(workdir, "voice.m4a")
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0",
                    "-i", a_concat, "-c:a", "aac", voice_cat],
                   check=True, capture_output=True)

    # --- 자막 파일 ---
    ass_path = os.path.join(workdir, "subs.ass")
    with open(ass_path, "w", encoding="utf-8") as f:
        f.write(build_ass(caption_events, font=project.get("font", "Arial"),
                          fontsize=project.get("fontsize", 90)))

    # --- 최종 합성 ---
    ass_esc = ass_path.replace(":", "\\:").replace("'", "\\'")
    inputs = ["-i", video_cat, "-i", voice_cat]
    if bgm and os.path.exists(bgm):
        inputs += ["-stream_loop", "-1", "-i", bgm]
        filtergraph = (
            f"[0:v]ass='{ass_esc}'[v];"
            f"[2:a]volume={bgm_volume},atrim=0:{total}[bg];"
            f"[1:a][bg]amix=inputs=2:duration=first:dropout_transition=0[a]"
        )
        maps = ["-map", "[v]", "-map", "[a]"]
    else:
        filtergraph = f"[0:v]ass='{ass_esc}'[v]"
        maps = ["-map", "[v]", "-map", "1:a"]

    cmd = ["ffmpeg", "-y"] + inputs + [
        "-filter_complex", filtergraph] + maps + [
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "192k", "-shortest", out_path,
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    print(f"\n✅ 완성: {out_path}  (총 {total:.1f}초)")


def main():
    ap = argparse.ArgumentParser(description="이미지+대본 → 세로 쇼츠 생성")
    ap.add_argument("project", help="project.json 경로")
    ap.add_argument("--out", default="short.mp4", help="출력 mp4 경로")
    args = ap.parse_args()

    with open(args.project, encoding="utf-8") as f:
        project = json.load(f)
    build(project, args.out)


if __name__ == "__main__":
    main()
