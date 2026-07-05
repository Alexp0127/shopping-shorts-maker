#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
product_to_video.py  —  제품 링크 하나 → 완성 쇼츠 mp4 (원클릭)

흐름:
  제품 URL → 페이지에서 제목·이미지·특징 추출 → 이미지 다운로드
          → 대본 자동 생성(규칙 기반 또는 OpenAI) → project.json 구성
          → make_short.build() 로 세로 쇼츠 mp4 생성

사용:
  python3 product_to_video.py "https://www.amazon.com/dp/XXXX" --out out.mp4
  python3 product_to_video.py "URL" --images 5 --voice ko-KR-InJoonNeural
  # 대본을 AI로 생성하려면 환경변수 OPENAI_API_KEY 설정 (없으면 규칙 기반)

주의:
  - 판매 페이지 이미지/영상의 재사용은 저작권·제휴 약관을 확인하세요.
  - 스크래핑이 막히면 --html sample.html 로 저장된 페이지를 넣거나,
    직접 만든 project.json 을 make_short.py 로 실행하세요.
"""

import argparse
import json
import os
import re
import sys
import urllib.parse

import requests
from bs4 import BeautifulSoup

import make_short  # 같은 폴더에 있어야 함

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/125.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8"}


# ---------------------------------------------------------------------------
# 1) 페이지 → 제품 정보 추출
# ---------------------------------------------------------------------------
def fetch_html(url):
    r = requests.get(url, headers=HEADERS, timeout=20)
    r.raise_for_status()
    return r.text


def extract_product(html, base_url=""):
    """제목, 이미지 URL 리스트, 특징 bullet 리스트 추출. 여러 사이트에 관대하게 대응."""
    soup = BeautifulSoup(html, "html.parser")
    info = {"title": "", "images": [], "features": []}

    # --- 제목 ---
    for sel in [("meta", {"property": "og:title"}),
                ("meta", {"name": "title"})]:
        tag = soup.find(*sel)
        if tag and tag.get("content"):
            info["title"] = tag["content"].strip()
            break
    if not info["title"]:
        t = soup.find(id="productTitle") or soup.find("title")
        if t:
            info["title"] = t.get_text(strip=True)

    # --- 이미지 ---
    imgs = []
    # (a) Amazon hiRes/large JS 블롭
    for m in re.finditer(r'"(hiRes|large)"\s*:\s*"(https://[^"]+?\.jpg)"', html):
        imgs.append(m.group(2))
    # (b) OpenGraph 이미지
    for og in soup.find_all("meta", property="og:image"):
        if og.get("content"):
            imgs.append(og["content"])
    # (c) 본문 img 태그 (data-old-hires 우선)
    for im in soup.find_all("img"):
        src = im.get("data-old-hires") or im.get("data-a-hires") or im.get("src")
        if src and src.startswith("http") and not src.endswith(".gif"):
            imgs.append(src)
    # 중복 제거(순서 유지) + 절대경로화
    seen, clean = set(), []
    for u in imgs:
        u = urllib.parse.urljoin(base_url, u)
        if u not in seen:
            seen.add(u)
            clean.append(u)
    info["images"] = clean

    # --- 특징 bullet ---
    fb = soup.find(id="feature-bullets")
    if fb:
        for li in fb.find_all("li"):
            txt = li.get_text(" ", strip=True)
            if txt:
                info["features"].append(txt)
    if not info["features"]:
        # og:description 폴백
        d = soup.find("meta", property="og:description") or \
            soup.find("meta", attrs={"name": "description"})
        if d and d.get("content"):
            info["features"] = [s.strip() for s in re.split(r"[.。]", d["content"])
                                if len(s.strip()) > 4][:4]
    return info


def download_images(urls, n, folder):
    os.makedirs(folder, exist_ok=True)
    paths = []
    for i, u in enumerate(urls):
        if len(paths) >= n:
            break
        try:
            r = requests.get(u, headers=HEADERS, timeout=20)
            if r.status_code == 200 and len(r.content) > 5000:  # 아이콘 등 제외
                p = os.path.join(folder, f"img{len(paths)}.jpg")
                with open(p, "wb") as f:
                    f.write(r.content)
                paths.append(p)
        except Exception:
            continue
    return paths


# ---------------------------------------------------------------------------
# 2) 대본 생성
# ---------------------------------------------------------------------------
def script_with_openai(title, features, n_scenes):
    """OPENAI_API_KEY 있으면 AI로 대본 생성. 실패 시 None."""
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        return None
    try:
        prompt = (
            "너는 쇼핑 쇼츠 카피라이터야. 아래 제품으로 한국어 세로 쇼츠 대본을 만들어.\n"
            f"장면 수: 정확히 {n_scenes}개. 각 장면은 8~14자 내외의 짧고 임팩트 있는 "
            "구어체 한 문장. 1번은 강한 후킹, 마지막은 '프로필 링크 확인' 같은 CTA.\n"
            "출력은 JSON 배열(문자열들)만.\n\n"
            f"제품명: {title}\n특징: {' / '.join(features[:5])}"
        )
        r = requests.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": "gpt-4o-mini",
                  "messages": [{"role": "user", "content": prompt}],
                  "temperature": 0.8},
            timeout=40,
        )
        r.raise_for_status()
        content = r.json()["choices"][0]["message"]["content"]
        m = re.search(r"\[.*\]", content, re.S)
        lines = json.loads(m.group(0)) if m else None
        if lines and len(lines) >= 2:
            return [str(x).strip() for x in lines]
    except Exception as e:
        print(f"  (AI 대본 실패, 규칙 기반으로 대체: {e})")
    return None


def script_rule_based(title, features, n_scenes):
    """API 없이 제목+특징으로 대본 구성."""
    short = re.sub(r"[\[\](){}].*", "", title).strip()
    short = " ".join(short.split()[:6])
    lines = [f"이거 아직 모르세요? {short}"]
    for feat in features:
        f = re.sub(r"\s+", " ", feat).strip()
        f = f.split(".")[0][:40]
        if f:
            lines.append(f)
        if len(lines) >= n_scenes - 1:
            break
    lines.append("지금 프로필 링크에서 확인하세요")
    # 장면 수 맞추기
    while len(lines) < n_scenes:
        lines.insert(-1, "후회 없는 선택입니다")
    return lines[:n_scenes]


# ---------------------------------------------------------------------------
# 3) 조립 & 빌드
# ---------------------------------------------------------------------------
def build_from_url(url, out, n_images, voice, rate, bgm, html_file=None):
    workdir = os.path.abspath("_pv_work")
    img_dir = os.path.join(workdir, "images")

    if html_file:
        print(f"· 저장된 HTML 사용: {html_file}")
        html = open(html_file, encoding="utf-8", errors="ignore").read()
    else:
        print(f"· 페이지 가져오는 중: {url}")
        html = fetch_html(url)

    info = extract_product(html, base_url=url)
    print(f"· 제목: {info['title'][:60]}")
    print(f"· 이미지 후보 {len(info['images'])}개, 특징 {len(info['features'])}개")
    if not info["images"]:
        sys.exit("[에러] 이미지를 찾지 못했습니다. --html 로 저장된 페이지를 넣거나 "
                 "이미지를 직접 준비해 make_short.py 를 사용하세요.")

    print("· 이미지 다운로드 중…")
    paths = download_images(info["images"], n_images, img_dir)
    if not paths:
        sys.exit("[에러] 이미지 다운로드 실패(차단 가능). 직접 이미지를 준비하세요.")
    print(f"  → {len(paths)}장 확보")

    n_scenes = len(paths)
    lines = script_with_openai(info["title"], info["features"], n_scenes) \
        or script_rule_based(info["title"], info["features"], n_scenes)

    scenes = []
    for i, p in enumerate(paths):
        text = lines[i] if i < len(lines) else ""
        scenes.append({"image": p, "text": text,
                       "zoom": "in" if i % 2 == 0 else "out"})

    project = {"voice": voice, "rate": rate, "scenes": scenes}
    if bgm and os.path.exists(bgm):
        project["bgm"] = bgm
        project["bgm_volume"] = 0.15

    # 참고용으로 project.json 저장
    with open("project.generated.json", "w", encoding="utf-8") as f:
        json.dump(project, f, ensure_ascii=False, indent=2)
    print("· 대본:")
    for i, s in enumerate(scenes):
        print(f"   {i+1}. {s['text']}")

    print("· 영상 합성 중…")
    make_short.build(project, out)


def main():
    ap = argparse.ArgumentParser(description="제품 링크 → 완성 쇼츠 영상")
    ap.add_argument("url", help="제품 페이지 URL")
    ap.add_argument("--out", default="short.mp4")
    ap.add_argument("--images", type=int, default=4, help="사용할 이미지 수")
    ap.add_argument("--voice", default=make_short.DEFAULT_VOICE)
    ap.add_argument("--rate", default="+6%")
    ap.add_argument("--bgm", default=None, help="배경음악 파일(선택)")
    ap.add_argument("--html", default=None, help="저장된 HTML 파일로 대체(스크래핑 우회)")
    args = ap.parse_args()
    build_from_url(args.url, args.out, args.images, args.voice,
                   args.rate, args.bgm, args.html)


if __name__ == "__main__":
    main()
