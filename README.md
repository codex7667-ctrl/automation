# Personal video studio

Create a narrated vertical video for YouTube Shorts and Facebook Page Reels. The example is a 43-second stick-figure explainer about the Moon. [Watch the example MP4](examples/moon.mp4).

## Make your first video

On GitHub, open **Code → Codespaces → Create codespace on main**. Wait for the development container to finish installing the dependencies. In its terminal, run:

```bash
.venv/bin/python -m studio demo
```

Open `output/moon/video.mp4`. The folder also contains a cover, an SRT subtitle file and posting metadata. The demo uses an included script and an offline voice. It works without accounts or API keys.

On your PC, use Ubuntu or WSL with Python 3.11+, FFmpeg with libx264, and DejaVu fonts. The default voice uses FFmpeg's Flite filter. An installation without Flite can use eSpeak NG. From the project folder:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m studio demo
```

## Create episodes on new subjects

Edit `channel.json` to set your channel name, audience, style, scene structure and source feeds. The starter uses English science explainers and NASA's RSS feed. Configure one or more writers using Codespaces secrets or environment variables in the shell running the studio.

| Writer, in fallback order | Setting | Model |
| --- | --- | --- |
| Gemini | `GEMINI_API_KEY` | `gemini-3.1-flash-lite` by default. Override with `GEMINI_MODEL`. |
| Groq | `GROQ_API_KEY` | `openai/gpt-oss-20b` by default. Override with `GROQ_MODEL`. |
| Local Ollama | `OLLAMA_MODEL` | The name of a model installed on the machine running Ollama. `OLLAMA_URL` defaults to `http://127.0.0.1:11434`. |

For a local-only writer, install Ollama on your rendering machine, run `ollama pull qwen2.5:7b`, then set `export OLLAMA_MODEL=qwen2.5:7b` in its Linux shell. Choose a smaller instruction model if memory is limited. A Codespace has its own localhost. For hosted writers, use accounts configured for free-tier usage. Billing follows the account behind each key. [Ollama](https://docs.ollama.com/quickstart) · [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing) · [Groq limits](https://console.groq.com/docs/rate-limits)

```bash
source .venv/bin/activate
python -m studio discover
python -m studio create
python -m studio list
```

`create` saves the source notes, generates a title and scene outline, writes each scene, then renders the MP4. Each new scene must include a supporting excerpt found in the source notes. Check the narration against the source before publishing. Bring your own research with `create --source research.json`, where the file contains `title`, `url` and `notes` strings.

The next writer receives the same channel settings, source, outline and completed scenes. A quota response puts that provider on cooldown. If every writer is unavailable, repeat `create` to resume the oldest unfinished script, or run `create --resume EPISODE_ID`. Edit a saved script and run `render EPISODE_ID` to regenerate the video. To use Piper for narration, install `piper-tts`, download a voice and its matching configuration, and set `PIPER_MODEL` to its ONNX path. Set `VOICE_CREDIT` for attribution. [Piper voice licensing](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/COMMERCIAL_USE.md)

## Keep memory across devices

Each file in `memory/episodes/` holds an episode's source, script, channel settings, upload receipts and any collected performance metrics. The studio includes recent episode titles and metrics when planning new videos. The channel format and renderer stay consistent across providers.

Git ignores your episode memory, generated output and credentials. To continue on another machine, sync the memory folder using private storage, or set `STUDIO_MEMORY_DIR` to the path of a separate, private checkout on both devices and push/pull its episode files. Use one publishing machine at a time. Download finished videos before deleting a Codespace. An interrupted YouTube transfer resumes on the machine holding its private upload session.

## Connect your publishing accounts

**YouTube.** Enable the YouTube Data API v3 and YouTube Analytics API in your Google Cloud project. Configure the OAuth consent screen for your account, create a Desktop app OAuth client, and download it to `.secrets/youtube-client.json`. On your PC run `python -m studio youtube-login` and authorize your channel in the browser. Store the resulting token privately. [Google upload setup](https://developers.google.com/youtube/data/guides/uploading_a_video)

**Facebook.** Set `FB_PAGE_ID` and `FB_PAGE_TOKEN` using a Page access token for a user with the Create Content task. Publishing uses `pages_show_list`, `pages_read_engagement` and `pages_manage_posts`. Insights also require the Analyze task, `read_insights` and `pages_manage_engagement`. The adapter defaults to Graph v27.0. [Page Reels publishing](https://developers.facebook.com/documentation/video-api/guides/reels-publishing) · [Reels insights](https://developers.facebook.com/docs/graph-api/reference/video/video_insights/)

```bash
python -m studio publish EPISODE_ID youtube
python -m studio publish EPISODE_ID facebook
python -m studio insights EPISODE_ID youtube
python -m studio insights EPISODE_ID facebook
```

The first two commands submit a **private YouTube upload** and a **Facebook Page draft**. To publish publicly on the initial submission, add `--public`. Add `--made-for-kids` on YouTube when applicable. After a submission, manage visibility on the platform. Repeating the command uses the original receipt. If a YouTube session expires, check your channel for the upload before clearing that episode's YouTube receipt and retrying.

Once the accounts are connected, `python -m studio create --upload-to youtube facebook` runs discovery, writing, rendering and both submissions in one command. Add `--public` if you want both published immediately. You can run this same command from a scheduler on your PC while it is awake. Reuse the same options on a retry so the studio can continue pending uploads.

The insights commands store observed watch-time and view metrics for future scripts. Adjust the channel guide as you learn which topics and openings work for your audience. Run `python -m unittest discover -s tests -v` to test a mid-script quota handoff, restart recovery and the upload adapters with simulated responses.
