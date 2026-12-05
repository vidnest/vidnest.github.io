# VidNest Cloud Renderer

## Run a cloud render
1. Open the repository **Actions** tab.
2. Select **VidNest Cloud Render** and choose **Run workflow**.
3. Paste the narration script and choose 9:16, 16:9 or 1:1.
4. Wait for completion, then download the `vidnest-render` artifact. It contains the MP4 and QA JSON report.

Blank lines create scene boundaries; long paragraphs split at sentence boundaries.

## Free-first services
- GitHub Actions: standard GitHub-hosted runners are free for public repositories under current GitHub policy.
- Piper: offline English (US) Lessac medium text-to-speech; no API key or per-call charge.
- Pollinations: attempted for AI images, but third-party availability and quotas are not guaranteed. If unavailable, a gradient fallback is used and logged as a fallback, never counted as AI art.
- FFmpeg: offline H.264/AAC assembly and QA.

## Limits and honesty
- This is a batch cloud workflow, not an always-on rendering server.
- GitHub Pages cannot safely trigger authenticated Actions jobs without a server-side credential. This first version uses GitHub's authenticated Actions screen rather than exposing a token in browser JavaScript.
- GitHub artifact storage, runner time limits, provider availability and policies can change. One-day artifact retention reduces storage use but does not guarantee unlimited output.
- Three-hour exports may exceed free artifact storage or runner limits. Large long-form exports may need external storage.
- Captions use phrase-level approximate timing distributed over measured scene narration, not word-level forced alignment.
- Piper voice model currently supports English (US). Other languages require tested voice models.

## Offline smoke test
Install FFmpeg, then run:
`python vidnest_pipeline.py tests/sample_script.txt --mock --aspect 9:16 --out mock.mp4`

Mock mode uses tone audio and fallback cards. It tests the rendering and QA pipeline, not AI image or voice quality.
