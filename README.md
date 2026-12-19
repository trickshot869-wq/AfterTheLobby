# After the Lobby — $0 Esports Automation Pipeline

Automated content pipeline for **After the Lobby** (`@afterthelobbygg` on X and Instagram) covering **League of Legends**, **Counter-Strike 2**, and **Fortnite** on a **$0/month** stack.

## v4.3 rollout

See [v4.3 coverage and weekly feedback](V42.md) and [delivery controls](V4.md) before enabling live runs. The settings in
config.yaml and V4.md supersede the original setup notes below. Instagram submissions are paused. Set publishing.instagram_enabled to true
only to resume draft creation. Automated X submissions normally share two daily slots, including at most one S/A-tier result. A confirmed breaking roster announcement can earn one additional slot. There is no posting minimum. A second review checks the final edit and copy before upload.

## Why This Stack Costs $0/Month (2026)

| Layer | Tool | Free Tier / Notes |
|---|---|---|
| **Offline Compute** | [GitHub Actions](https://docs.github.com/billing/managing-billing-for-github-actions/about-billing-for-github-actions) | Free on public repos (and included monthly compute on private repos). Runs on a cron schedule while you are offline. |
| **Publishing (X + IG)** | [Buffer Free Plan + GraphQL API](https://buffer.com/api) | 3 channels, 10 rolling queued posts per channel, and 1 free API key (up to 1,000 req/channel/30 days). Solves X discontinuing its free API tier in Feb 2026. |
| **Clip Discovery** | [Twitch Helix Clips API](https://dev.twitch.tv/docs/api/clips/) + Reddit JSON + `yt-dlp` | Free OAuth app token for top tournament clips; public subreddit feeds for trending plays and memes. |
| **Fact-Checking Data** | [PandaScore Free](https://www.pandascore.co/pricing) + [Liquipedia MediaWiki API](https://liquipedia.net/api-terms-of-use) | PandaScore gives 1,000 req/hr for LoL & CS2 schedules/rosters; Liquipedia covers CS2, LoL, and Fortnite (requires attribution & rate limiting). |
| **AI Verification & Copy** | [Google AI Studio (Gemini API Free Tier)](https://aistudio.google.com/docs/pricing) | Free input/output tokens on Flash / Flash-Lite models (no credit card required). |
| **Media Editing** | `ffmpeg` + `Pillow` | Open-source 16:9 -> 9:16 vertical Reels formatter, watermarker, and 1080x1080 meme/stat card builder. |
| **Public Media Hosting** | [Cloudinary](https://developers.buffer.com/guides/hosting-media.html) or Cloudflare R2 | Required because Buffer's GraphQL API fetches images/videos from a stable, public HTTPS URL. |

## Quick Setup (15 Minutes)

1. **Verify Buffer Channels**:
   - Open your [Buffer dashboard](https://publish.buffer.com/home) and confirm that both `@afterthelobbygg` (X) and `@afterthelobbygg` (Instagram — must be an **Instagram Business** account for auto-publishing Reels) are connected.
   - Generate a free personal API key in Buffer API settings.
2. **Create Free API Keys**:
   - **Twitch**: Register an app at `dev.twitch.tv` to get `TWITCH_CLIENT_ID` and `TWITCH_CLIENT_SECRET`.
   - **Gemini**: Create an API key at [Google AI Studio](https://aistudio.google.com/) (do not attach a billing account to stay on the Free tier) -> `GEMINI_API_KEY`.
   - **PandaScore**: Sign up for the Free plan at [PandaScore](https://www.pandascore.co/pricing) -> `PANDASCORE_API_KEY`.
   - **Media Host**: Create a free Cloudinary account (`CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_UPLOAD_PRESET`) or Cloudflare R2 bucket (`R2_*` vars).
3. **Discover Your Buffer Channel IDs**:
   ```bash
   pip install -r requirements.txt
   export BUFFER_API_KEY="your_key"
   python -m src.main --list-channels
   ```
   Copy the returned X and Instagram channel IDs into GitHub Secrets (`BUFFER_X_CHANNEL_ID`, `BUFFER_IG_CHANNEL_ID`).
4. **Push to GitHub & Add Secrets**:
   - Push this folder to a **public** GitHub repository (keep all keys strictly in **Settings -> Secrets and variables -> Actions**, never committed to code).
   - Run the workflow manually once with `dry_run: true` to inspect generated copy and rendered media before enabling live Buffer pushes.

## Safety Defaults

- `save_to_draft: true` is enabled by default in `config.yaml` so every generated post lands in your **Buffer Drafts** for a quick 10-second mobile approval.
- Once you trust the output for match results/highlights, you can switch `save_to_draft: false` for X while keeping Instagram Reels/memes in Drafts.
- Always keep broadcast credit enabled (`include_credit: true`) and frame clips transformatively (context banner + commentary + watermark) to reduce copyright friction.
