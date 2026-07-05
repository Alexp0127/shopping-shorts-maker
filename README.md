# 🛍️ Shopping Shorts Maker

제품 링크 하나 또는 이미지 몇 장으로 **세로(1080×1920) 쇼핑 쇼츠 mp4**를 자동 생성합니다.
내레이션 음성(TTS)·자막·Ken Burns 줌·배경음악까지 한 번에 합성됩니다.

- `product_to_video.py` — **제품 URL → 완성 영상** (원클릭)
- `make_short.py` — **이미지 + 대본(JSON) → 완성 영상** (수동 제어)

---

## 설치 (최초 1회)

필요한 것: **ffmpeg**, **Python 3.9+**

```bash
# ffmpeg
#  Mac:      brew install ffmpeg
#  Windows:  winget install ffmpeg   (또는 https://ffmpeg.org/download.html)

# 파이썬 패키지
pip install -r requirements.txt
```

한글 자막이 깨지면 시스템 한글 폰트를 `project.json`의 `"font"`에 지정하세요
(예: `"Apple SD Gothic Neo"`, `"Malgun Gothic"`, `"NanumGothic"`).

---

## 사용법 A — 제품 링크 → 영상 (원클릭)

```bash
python product_to_video.py "제품페이지_URL" --out out.mp4 --images 4
```

동작: 페이지에서 제목·이미지·특징을 추출 → 이미지 다운로드 → 대본 자동 생성 →
음성·자막·영상 합성. 사용한 대본과 설정은 `project.generated.json`으로 저장됩니다.

옵션:

| 옵션 | 설명 | 기본값 |
|------|------|--------|
| `--images N` | 사용할 이미지 수(=장면 수) | 4 |
| `--voice` | 목소리 | `ko-KR-SunHiNeural` |
| `--rate` | 말 속도 (`"+10%"` 등) | `+6%` |
| `--bgm` | 배경음악 파일 | 없음 |
| `--html file` | 저장한 페이지 HTML로 대체(스크래핑 우회) | 없음 |

**대본 품질 올리기(선택):** 환경변수 `OPENAI_API_KEY`를 설정하면 AI가 후킹·CTA가 있는
쇼츠 대본을 생성합니다. 없으면 제목·특징 기반 규칙형 대본을 씁니다.

```bash
export OPENAI_API_KEY=sk-...     # Windows: set OPENAI_API_KEY=sk-...
python product_to_video.py "URL" --out out.mp4
```

> 스크래핑이 막히는 사이트(강한 봇 차단)에서는 브라우저로 페이지를 저장한 뒤
> `--html saved.html` 로 넘기거나, 이미지를 직접 받아 **사용법 B**를 쓰세요.

---

## 사용법 B — 이미지 + 대본 → 영상 (수동)

`project.json` 작성 (`project.example.json` 참고) 후:

```bash
python make_short.py project.json --out out.mp4
```

```json
{
  "voice": "ko-KR-SunHiNeural",
  "bgm": "bgm.mp3",
  "scenes": [
    {"image": "images/1.jpg", "text": "이거 3초만 보세요", "zoom": "in"},
    {"image": "images/2.jpg", "text": "지금 프로필 링크 확인", "zoom": "out"}
  ]
}
```

scene 옵션: `image`(필수), `text`(내레이션), `zoom`(`in`/`out`/`none`),
`audio`(직접 만든 음성으로 TTS 대체), `duration`(text·audio 없을 때 표시 시간).

목소리 목록: `edge-tts --list-voices | grep ko-KR`
(여성 `ko-KR-SunHiNeural`, 남성 `ko-KR-InJoonNeural`)

---

## 대량 생산 팁

여러 제품을 반복 실행하면 하루에 수십 개도 만들 수 있습니다:

```bash
while read url; do
  python product_to_video.py "$url" --out "out_$(date +%s).mp4"
done < urls.txt
```

완성된 mp4는 그대로 업로드하거나 CapCut에서 트랜지션·스티커만 얹어 마무리하세요.

---

## ⚠️ 저작권 · 제휴 약관 주의

Amazon 등 판매 페이지의 **이미지, 특히 판매자 업로드 영상을 그대로 다운받아 재사용**하는 것은
저작권 및 어필리에이트(제휴) 약관 위반 소지가 큽니다. 공식 API로 승인된 소재를 쓰거나,
직접 촬영/AI 생성 소재를 사용하는 방향을 권장합니다. 본 도구는 개인 학습·테스트 용도로
제공되며, 사용에 따른 책임은 사용자에게 있습니다.

## 라이선스

MIT
