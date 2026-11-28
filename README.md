# Personal video studio

Make illustrated documentaries and Shorts from a private dashboard in GitHub Codespaces. The studio turns a selected source into a script, a consistent series of illustrated scenes, a neural voiceover, captions and a finished MP4.

## Open the dashboard

Open this repository in your Codespace. The dashboard starts with the workspace. In the **Ports** tab open **Small Sky Studio** on port **8787** and keep its visibility private. To start it again, run `./open-studio` in the Codespace terminal.

1. Open **Topic desk**. Refresh or filter the board for world affairs, world history, Indian history, culture or religion. Each suggestion links to its research source. Opportunity uses source freshness, research depth, topic fit and available Wikipedia readership. Select **My RPM** to rank by your own eligible channel results once analytics are available. Revenue is in USD per thousand views for videos or engaged views for Shorts, grouped by category and format across your studio uploads over the last 28 days. [YouTube revenue metrics](https://support.google.com/youtube/answer/9314357)
2. Select **Plan this video** and choose **Short** for four illustrated scenes in portrait, or **Video** for 12, 24, 40 or 60 illustrated scenes in widescreen. Running time follows the narration. Select **Queue build**. The writer, illustrator, narrator and editor take over from there.
3. Open **Production** to follow the current stage and scene counts. A stopped build shows the issue and offers a retry. The queue, script and generated assets are saved in the workspace. **Video library** lets you watch, download and upload completed episodes.
4. Open **Models** to see local writers, configured providers, quota cooldowns, the narrator and the illustrator. The next available writer receives the same source, format and saved scenes on a handoff. A fresh Codespace needs an available writer. Configure a supported provider or install the local writing models described below.
5. Open **Channels** once to link your own accounts. For YouTube, create a Google Web application OAuth client and add the client configuration as a Codespaces secret named `YOUTUBE_CLIENT_JSON`. For a Facebook Page, add `FB_APP_ID` and `FB_APP_SECRET`. Register the exact redirect address shown in each channel card with the provider. Restart the Codespace after changing secrets, then finish the sign-in and choose your Page. Revenue analytics is an optional YouTube permission. [Google OAuth](https://developers.google.com/identity/protocols/oauth2/web-server) · [Meta Page video publishing](https://developers.facebook.com/documentation/video-api/guides/publishing)

The initial upload selection is empty. Upload one completed video from the library, select a destination for an individual build, or save upload destinations under **Channels** for automatic delivery after future builds. YouTube defaults to private and Facebook to unpublished. Facebook full videos require the Facebook Login connection with an eligible Page. Platform account permissions and app restrictions apply.

The dashboard runs while the Codespace is awake and resumes its saved queue when it restarts. Private credentials, generated media and job records stay out of Git. GitHub stores the studio code. Stopping the Codespace preserves its files, while deleting it removes those private working files. Compute and storage use your [GitHub Codespaces allowance](https://docs.github.com/en/billing/concepts/product-billing/github-codespaces).

## Make a video from the terminal

Run one command in the Codespace terminal.

| Command | Result |
| --- | --- |
| `./make-video --demo-history` | A prepared 38-second Roman bridge documentary with four historical artworks and neural narration. It requires no writing or illustration model. |
| `./make-video --history --scenes 6` | Find an unused topic from the US National Archives or Library of Congress, write the story, generate original illustrations and edit the film. |
| `./make-video --source examples/roman-aqueduct.json --scenes 4` | Write your own version from the included source notes and use the supplied historical plates. |
| `./make-video --demo-story` | Render a prepared Apollo 17 script with three original illustrations and three public-domain NASA mission images, including the actual liftoff. |
| `./make-video` | Use the feeds in your channel settings. The starter channel covers science. |

For a faster source-to-video run, add `--narrate-outline`. The writer creates a source-based outline and the studio narrates those lines directly. Choose 4–96 scenes for a new illustrated film. Actual running time follows the spoken lines. For long episodes, supply enough research for a distinct fact or event at every cut. Set `"voice": "F1"` or `"voice": "M1"` in `channel.json` for new episodes. Existing episodes retain their original narrator. For the earlier stick-figure renderer, pass `--format vertical`.

The default drawing mode composes illustrations on the CPU. The studio downloads the [Supertonic 3 narrator](https://huggingface.co/Supertone/supertonic-3) and a small English [Whisper speech checker](https://github.com/ggml-org/whisper.cpp). Choosing AI-painted panels also installs [DreamShaper 8 LCM](https://huggingface.co/Lykon/dreamshaper-8-lcm) and [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp). AI painting can take substantially longer on a two-core machine. Codespaces compute and storage count against your [GitHub allowance](https://docs.github.com/en/billing/concepts/product-billing/github-codespaces).

For historical art, a source file may include an optional `artworks` array of Wikimedia Commons file titles in scene order. The studio checks the public-domain or CC0 label on download, caches the art, and includes each source link in the credits and storyboard. An empty entry requests an original generated illustration for that scene. New images share an art direction. Recurring people and objects can still vary between independently generated shots.

The writer saves the source, outline, completed lines and picture descriptions after each stage. If a writer hits a limit, the next one receives the saved story context. If all configured writers fail during a scene, the studio can use a distinct, supported beat from the saved outline. Use `./make-video --resume EPISODE_ID` after an interruption. Episode output includes the MP4, cover, English captions, shot timeline and publishing metadata. To preview in a browser, run `python3 -m http.server 8731 --bind 127.0.0.1 --directory output` in a second Codespace terminal, open the private port, and choose the episode's `video.mp4`.

## Configure your writer

For model-written scripts in a fresh Codespace, configure a hosted writer as explained below, or install Ollama **inside the Codespace**, start `ollama serve`, and use another Codespace terminal to run `ollama pull qwen3:4b-instruct-2507-q4_K_M` and/or `ollama pull qwen2.5:1.5b`. The launcher starts Ollama again after a restart and uses whichever of these models are installed, larger first. Set `STUDIO_OLLAMA_MODELS` to a comma-separated list of installed names to choose your own order. Configured Gemini and Groq writers still run first. After a local writer succeeds, it becomes the first local choice for subsequent scenes in that episode, including after a restart. The two model downloads together use about 3.5 GB before other project storage. A stopped Codespace retains the downloads until the workspace is deleted.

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

The next writer receives the same channel settings, source, outline and completed scenes. A quota response puts that provider on cooldown. If every writer is unavailable, repeat `create` to resume the oldest unfinished script, or run `create --resume EPISODE_ID`. Edit a saved script and run `render EPISODE_ID` to regenerate the video. For the vertical format, to use Piper for narration, install `piper-tts`, download a voice and its matching configuration, and set `PIPER_MODEL` to its ONNX path. Set `VOICE_CREDIT` for attribution. [Piper voice licensing](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/COMMERCIAL_USE.md)

## Keep memory across devices

Each file in `memory/episodes/` holds an episode's source, script, channel settings, upload receipts and any collected performance metrics. The studio includes recent episode titles and metrics when planning new videos. The channel format and renderer stay consistent across providers.

Git ignores your episode memory, generated output and credentials. To continue on another machine, sync the memory folder using private storage, or set `STUDIO_MEMORY_DIR` to the path of a separate, private checkout on both devices and push/pull its episode files. Use one publishing machine at a time. Download finished videos before deleting a Codespace. An interrupted YouTube transfer resumes on the machine holding its private upload session.

## Connect your publishing accounts

**YouTube in Codespaces.** Enable the YouTube Data API v3 and YouTube Analytics API. Configure the Google consent screen and add your Google account as a test user if the app is in testing. Run `.venv/bin/python -m studio youtube-login` to see this Codespace's redirect URI. Create a Google OAuth client of type **Web application**, register that exact URI, then supply its JSON as a Codespaces secret named `YOUTUBE_CLIENT_JSON` or as the ignored file `.secrets/youtube-client.json`. After adding a Codespaces secret, restart the Codespace to load it. Run the login command again, forward port 8765 with **Private** visibility, and follow the Google link in the terminal while signed into this Codespace in the same browser. A new Codespace has a different callback address. [Google web OAuth guide](https://developers.google.com/identity/protocols/oauth2/web-server) · [GitHub private ports](https://docs.github.com/en/codespaces/developing-in-a-codespace/forwarding-ports-in-your-codespace)

**YouTube on a personal PC.** Enable the YouTube Data API v3 and YouTube Analytics API in your Google Cloud project. Configure the OAuth consent screen for your account, create a Desktop app OAuth client, and download it to `.secrets/youtube-client.json`. On your PC run `python -m studio youtube-login` and authorize your channel in the browser. Store the resulting token privately. [Google upload setup](https://developers.google.com/youtube/data/guides/uploading_a_video)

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

## Run on a personal Windows laptop

The illustrated studio runs on a CPU. On Windows, use Ubuntu 24.04 in WSL 2. In the Ubuntu terminal install the prerequisites and clone the project once.

```bash
sudo apt update && sudo apt install -y git python3-venv ffmpeg curl cmake g++ make binutils fonts-dejavu-core
git clone https://github.com/codex7667-ctrl/automation.git
cd automation
```

Run `./open-studio` and open the address it prints. Select a topic, choose Short or Video, pick **Use source notes (faster on CPU)** and **Drawn documentary panels (CPU)**, then queue the build. You can use this combination on a fresh setup. Under Production you can see the current scene and the latest worker activity. Short creates four portrait scenes. The first build downloads the voice and English speech checker. Keep Ubuntu running while rendering. For later sessions, run `cd ~/automation && ./open-studio` if you cloned into your home folder.

For AI-written scripts, install Ollama inside Ubuntu and pull a writer such as `ollama pull qwen2.5:1.5b`. Choose **Write with connected models** in the studio. [Ollama Linux setup](https://ollama.com/download/linux)

The default **Drawn documentary panels (CPU)** mode composes original scenes at the export resolution. It uses recurring artwork for topics such as lunar exploration, South Indian architecture, trade and waterworks. For unfamiliar subjects it uses evidence displays and illustrated records. **AI-painted panels (slower)** uses the episode setting and a shared palette to generate custom artwork. Supplied archival plates take precedence in both modes. The command-line equivalents are `--art drawn`, `--art ai` and `--short`. The independent English speech checker listens for missing phrases and extra repetitions. A flagged take gets one automatic retake. If both takes fail, Production reports the script and what the checker heard. In the build form, choose **Narrator** and open **Pronunciation guide** to enter a name and its spoken spelling for this episode. Set channel-wide spoken spellings in `channel.json` under `pronunciations` before creating an episode, for example `{"Vijayanagara": "Vijaya Nagara"}`. Captions use the original spelling. For a custom source file, `visual_setting` can describe the period, clothing, or location in one sentence.
