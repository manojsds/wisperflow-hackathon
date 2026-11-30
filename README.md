# wisperflow-hackathon

## NAVI-VICA — Visually-Intelligent Cognitive Assistant

A voice-first care companion for elderly and disabled users. One repository, two clients, one optional AI backend:

| Part | Folder | What it is |
|------|--------|------------|
| **Web app (PWA)** | [`web/`](web/) | The production app deployed on Vercel — works fully offline, on-device AI |
| **Mobile app** | [`frontend/`](frontend/) | Expo / React Native app (iOS, Android, web) |
| **AI backend** | [`backend/`](backend/) | FastAPI server: server-side YOLOv9 + Gemini scene analysis & chat |

## Web app (`web/`) — the primary version

Deployed at **https://navi-vica-v10.vercel.app**. Plain HTML/CSS/JS PWA, no build step.

Features:
- **Detect** — on-device YOLOv9 object detection (ONNX Runtime Web, model sizes 9–102 MB), profile-aware guidance (mobility / vision / cognitive / health)
- **Navigate** — Leaflet + OpenStreetMap walking routes, place search (Overpass), "take me home"
- **Voice** — wake-word ("VICA"), voice commands, live captions, AAC strip
- **Read** — camera OCR read-aloud (Tesseract.js)
- **Care** — medication alarms & appointments, symptom/vitals log, health card, doctor summary export
- **Safety** — SOS calls, location sharing, fall detection, scheduled check-ins, scam checker, panic button
- **Accounts** — local-first accounts with optional Supabase cloud sync (see [`web/SETUP.md`](web/SETUP.md)); everything works offline and syncs when signal returns
- **18 full languages** — every language has complete UI text, chat replies, and native spoken command phrases (packs in [`web/lang/`](web/lang/), loaded on demand and cached for offline)
- **Voice-first, always attentive** — wake-word listening resumes automatically after every command and across visits; say "VICA" any time. Natural system voices are chosen automatically, with a voice picker in Settings
- **One-screen home** — mic, status, and the four main actions all visible without scrolling

Configuration lives in [`web/config.js`](web/config.js):
- `SUPABASE_URL` / `SUPABASE_ANON_KEY` — optional cloud accounts & sync
- `SITE_URL` — used in password-reset links
- `BACKEND_URL` — optional: point at the FastAPI backend below and chat questions the on-device rules can't answer are answered by Gemini AI (graceful fallback when offline/unset)
- `VOICEGUARD_API_URL` — local voice-protection demo API, default `http://localhost:8000`; no API key is needed for the perturbation endpoint

### Voice protection demo (local CPU)

The home screen and All Features now include **Protect voice**. It accepts a
short WAV/MP3 upload or a prerecorded Commons sample in English, Hindi,
Kannada, Tamil, or Telugu. The web client converts the selected clip to PCM
WAV and submits it to the local FastAPI backend. The backend invokes the separately installed Good Noise
`pgd_embedding` attack, validates the returned WAV, and displays the actual
ECAPA-TDNN speaker-similarity and SNR values printed by that run. Original and
intermediate audio are temporary and deleted after the request.

The sample voices are test material, not voices cloned by this app. Their
source, speaker credits, and licenses are listed in the demo UI. Hindi,
Kannada, and Tamil clips are CC BY-SA 4.0; the Telugu clip is CC0.
The Indian-language WAVs are 8.9-second crops converted to mono PCM; the
English MP3 is unchanged. Share-alike clips are provided under CC BY-SA 4.0.

- English: Craig Newmark, [source](https://commons.wikimedia.org/wiki/File:Craig_Newmark_-_spoken_voice.mp3), CC BY-SA 4.0.
- Hindi: Suyash Dwivedi, [source](https://commons.wikimedia.org/wiki/File:Atal_Bihari_Vajpai_Hindi_University_Mentioned_Hindi_Wikipedia_in_Radio_Talk.ogg), CC BY-SA 4.0.
- Kannada: Subhashish Panigrahi, [source](https://commons.wikimedia.org/wiki/File:A_street_scrap_paper_vendor_calling_%22paper%22_in_a_Bengaluru_street.mp3), CC BY-SA 4.0.
- Tamil: Sriveenkat, [source](https://commons.wikimedia.org/wiki/File:Ta-%E0%AE%87%E0%AE%A8%E0%AF%8D%E0%AE%A4%E0%AE%BF%E0%AE%AF%E0%AE%BE-spoken_wikipedia.ogg), CC BY-SA 4.0.
- Telugu: AshLin, [source](https://commons.wikimedia.org/wiki/File:Public_announcement_Vizag_on_Dengue_05_Jun_19.opus), CC0.

The protection backend does not need `GEMINI_API_KEY`. Gemini is still an
optional dependency for NAVI-VICA free-form chat. Good Noise's source folder
does not contain a license in this workspace; obtain permission before
redistributing or publishing it.

For a local demo, install the Good Noise dependencies in the Python environment
used by the backend, then create `backend/.env` with:

```env
GOOD_NOISE_ROOT=C:\path\to\authorized-good-noise
VOICEGUARD_PGD_ITERATIONS=12
```

In separate terminals, start the FastAPI backend from `backend/` and serve the
PWA from `web/`:

```powershell
python -m uvicorn server:app --host 127.0.0.1 --port 8000
python -m http.server 8080
```

Open `http://localhost:8080`, select **Protect voice**, then choose the included
sample. The first run downloads SpeechBrain's ECAPA speaker model (about 80 MB)
if it is not cached. The endpoint processes on CPU, may take several minutes,
and times out after five minutes. It measures similarity for this one speaker
encoder only; a lower score is not proof of protection against every voice
cloning model. If the engine errors or is not configured, the page shows
failure and does not provide an output file. Run
`python -m unittest test_voice_protection.py` from `backend/` for the focused
input/fail-closed tests.

## Backend (`backend/`)

FastAPI + MongoDB. Endpoints under `/api`:
- `POST /api/analyze-scene` — server-side YOLOv9 detection + Gemini scene description (accepts `confidence` threshold, `user_profile`)
- `POST /api/process-voice` — Gemini-powered chat/voice replies (replies in the user's language)
- `POST/GET/DELETE /api/reminders`, `PUT /api/reminders/{id}/toggle` — medication reminders
- `GET/PUT /api/settings` — user settings
- `GET /api/health` — health check

Run:
```bash
cd backend
cp .env.example .env        # fill in GEMINI_API_KEY (and MONGO_URL if not local)
pip install -r requirements.txt
uvicorn server:app --reload
```
YOLOv9 weights (`yolov9c.pt`) download automatically on first scene analysis.

## Mobile app (`frontend/`)

Expo app with the same five core screens (home, camera scene analysis, voice chat, medication reminders, settings), talking to the backend via `EXPO_PUBLIC_BACKEND_URL`.

Run: `cd frontend && yarn && yarn start`.

## Deploying the web app to Vercel

The repo root has a `vercel.json` that serves `web/` as a static site — import the repo into Vercel and it deploys as-is, or run `vercel deploy` from the root.
