# Sample outputs

A real run from 12 December 2026, saved so you can see results without installing anything, and so the app can be demoed even with no API quota.

| Folder | What's inside |
|---|---|
| `reels/` | Two finished AI reels (1080×1920 MP4). `c04_v9.mp4` "Party Squad Assemble" passed self-review after one automatic fix; `c06_v2.mp4` passed after its wine-glass scene was replaced. |
| `scripts/` | Three call-sheet PDFs for concepts routed to the office team. |
| `screenshots/` | One screenshot of each main screen of the app. |
| `thumbs/` | Storyboard thumbnails used by the AI Reel Studio. |
| `run.json` | The run's trends, concepts, judge scores, routes, reviews and live-feed log. |

**Load it into the app:** click **📦 Load the sample run** on the Trend Radar screen (shown when there are no runs yet), or run:

```bash
python -m scripts.sample_data load
```

It adds the sample as a new run; running it twice does nothing the second time (`--force` adds it again). To replace the sample with one of your own runs: `python -m scripts.sample_data export --run N`.

Concept demo · Not affiliated with Zepto. Product cards in the reels are placeholders, and stock media comes from Pixabay.
