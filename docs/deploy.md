# Deploying Sentinel (free tiers only)

| Part | Host | Plan | What it runs |
|---|---|---|---|
| Backend | [Render](https://render.com) | Free web service (Docker) | FastAPI + audit pipeline + local NLI and embedding models |
| Frontend | [Vercel](https://vercel.com) | Hobby (free) | the Next.js app in `web/` |
| Database | [Supabase](https://supabase.com) | Free (already set up) | knowledge-base chunks (pgvector) and the audit log |
| LLMs | Groq | Free API tier | the two answering models, repair and router fallback |

No step below needs a credit card. Free-tier facts were checked on the official pages on 2026-12-10:
- **Render free:** 512 MB RAM, 0.1 CPU. The service sleeps after 15 minutes without traffic and needs about a minute
  to wake up. 750 free hours per month.
- **Vercel Hobby:** free; 100 GB transfer per month.

> **Memory warning, read first.** Sentinel loads two local models (NLI and bge-small).
> - Measured on Windows with `ONNX_THREADS=1` and `ONNX_LOW_MEMORY=true`: **460 MB at startup**, and about 500 MB
>   while answering. That is just under Render's 512 MB.
> - Linux may differ. If Render's logs show the service being restarted for running out of memory, stop and report it.
>   The fixes need a code decision.
> - The first question after the service wakes up is slow: model loading on 0.1 CPU can take a minute or two.

> **Daily question limit: about 60.** Groq's free tier allows `openai/gpt-oss-120b` 200,000 tokens per day (rolling),
> and one question uses about 3,000 tokens of it. So the app stops after `ASK_DAILY_LIMIT=60` questions a day, for all
> visitors together, plus 6 per minute per visitor (`ASK_PER_MINUTE`). After that, `/api/ask` returns HTTP 429 until
> midnight UTC. Lower `ASK_DAILY_LIMIT` in Render if you also run the eval on the same key, because they share the quota.

---

## 0. Before you start (once)

1. **Put the repo on GitHub.** Render and Vercel deploy from GitHub.
   - Create an empty repository on github.com. Private is fine: both hosts can read private repos.
   - Then, from `sentinel/`:
     ```
     git remote add origin https://github.com/<you>/sentinel.git
     git push -u origin master
     ```
   - Secrets stay out of the repo: `.env` is git-ignored and has never been committed (checked 2026-12-10).
     The private notes (`BUILD_JOURNAL.md`, `SESSION_HANDOFF.md`, ...) are git-ignored too.
   - Pushing also starts the CI workflow (`.github/workflows/ci.yml`): backend tests, the Docker build and the web
     checks. See the **Actions** tab. CI needs no secrets.
2. **Get the Supabase IPv4 connection string.** Render can't reach IPv6-only addresses, and Supabase's *direct*
   connection is IPv6. In Supabase: open the project, click **Connect**, choose **Session pooler**, and copy the URI.
   - It looks like `postgresql://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres`.
   - Put your database password in it. This is the `SUPABASE_DB_URL` for Render. Keep it secret.

## 1. Backend on Render

1. render.com → sign up with GitHub (free) → **New** → **Web Service** → pick the `sentinel` repository.
2. Settings:
   - **Language / Runtime:** Docker. Render finds the `Dockerfile` in the repo root.
   - **Branch:** `master`. **Region:** the one closest to your Supabase region.
   - **Instance type:** **Free**.
   - **Health check path** (under Advanced): `/api/health`.
3. **Environment variables.** Paste the values yourself; never commit them:

   | Key | Value |
   |---|---|
   | `GROQ_API_KEY` | your Groq key |
   | `SUPABASE_DB_URL` | the session-pooler URI from step 0.2 |
   | `ALLOWED_ORIGINS` | your Vercel URL from step 2, e.g. `https://sentinel-xyz.vercel.app` (add it after step 2) |
   | `ONNX_THREADS` | `1` (already set in the image) |
   | `ONNX_LOW_MEMORY` | `true` (already set in the image) |
   | `LLM_CACHE_MODE` | `off` (already set in the image) |
   | `GEMINI_API_KEY` | optional: only if you switch `SECOND_PROVIDER=gemini` |

   Render sets `PORT` itself; the container listens on it.
4. **Create Web Service.** The first build takes several minutes: it installs the dependencies, builds the int8 NLI
   model and downloads bge-small. Watch the logs until the service is **Live**.
5. Smoke test from your laptop:
   ```
   .venv/Scripts/python deploy/smoke_test.py https://<your-service>.onrender.com --health-only
   .venv/Scripts/python deploy/smoke_test.py https://<your-service>.onrender.com
   ```
   - The first command needs no LLM calls. The second asks one question, which uses a few free Groq requests.
   - Both print `PASS` and exit 0 when everything works.

## 2. Frontend on Vercel

1. vercel.com → sign up with GitHub (Hobby, free) → **Add New… → Project** → import the `sentinel` repository.
2. **Root Directory:** `web`. Vercel detects Next.js.
3. **Environment variable:** `NEXT_PUBLIC_API_URL` = `https://<your-service>.onrender.com`, with no trailing slash.
   Without it, the UI runs in demo mode on recorded data.
4. **Deploy.** Copy the URL Vercel gives you.
5. Back in Render, set `ALLOWED_ORIGINS` to that URL. Render redeploys. Without it, the browser blocks the API calls
   (a CORS error).
6. Open the Vercel URL and ask a question. The first one after a quiet period waits for Render to wake up.

## 3. Updating

- `git push` redeploys both: Render rebuilds the image, and Vercel rebuilds `web/`.
- A change to `NEXT_PUBLIC_API_URL` needs a Vercel redeploy, because it is baked in at build time.

## Troubleshooting

| Symptom | Likely cause | What to do |
|---|---|---|
| Render log: "Out of memory" / instance restarts | over 512 MB | check `ONNX_THREADS=1`, `ONNX_LOW_MEMORY=true`; otherwise report the numbers, since the fix needs a code decision |
| Health shows `"db": false` | wrong DB URL, or the direct (IPv6) URL | use the **Session pooler** URI; check the password |
| Health shows `"nli": false` | model files missing in the image | check the build log for the `export_nli.py` step |
| Browser console: CORS error | `ALLOWED_ORIGINS` doesn't match the Vercel URL exactly | set it to `https://...vercel.app`, with no trailing slash |
| HTTP 429 from `/api/ask` | the app's own limits: 6 per minute per visitor, 60 per day in total | wait (the daily count resets at midnight UTC); `ASK_PER_MINUTE` / `ASK_DAILY_LIMIT` |
| Answers fail with a quota error | Groq's free daily token limit used up (e.g. by an eval run on the same key) | wait; Groq's limit is a rolling 24 hours |
| First request takes over 1 minute | free service was asleep | expected on the free plan |

## Running the image locally (optional, needs Docker Desktop)

```
docker build -t sentinel .
docker run --rm -p 7860:7860 --env-file .env sentinel
python deploy/smoke_test.py http://127.0.0.1:7860
```
`--memory=512m` on `docker run` simulates Render's limit.
