# Garmin Year in Sport — Template

Generate your own "Year in Sport" running recap page from your Garmin data:
total distance (tap for a Jan–Dec poster of every route), monthly distances,
tappable highlights, every run on its own page with a Garmin-style
pace-gradient route map, a manual Play replay with a scrubbable progress bar,
and under Runs a Detail / One page choice — One page is a black
"THE SHAPE OF MY YEAR" poster of every GPS route shape by month colour,
with a km on/off switch for the distance label under each shape. One self-contained `index.html`, no dependencies
except Python 3.

## ⚠️ Security first

Your Garmin Personal API key is like a password — anyone who has it can read
your health data, sleep, HRV and GPS routes. **Never paste it into any
website.** This template runs entirely on your own machine: the key is read
from a local `.env` file (gitignored) and is only ever sent to Garmin.

Also note: the generated page includes route maps, whose start/finish points
can reveal where you live. Think before publishing it publicly.

## Quick start

1. Get a Garmin Personal API key from Garmin's developer program.
2. Clone or download this repo.
3. Copy `.env.example` to `.env` and fill in your key, display name and year.
   On Windows, make sure the file is really named `.env`, not `.env.txt`
   (turn on "File name extensions" in Explorer to check).
4. Run:

   ```bash
   python3 generate.py        # macOS / Linux
   py generate.py             # Windows (or: python generate.py)
   ```

5. Open the generated `index.html` in your browser.

## Publish with GitHub Pages (optional)

1. Create a public repo on your GitHub account and push `index.html` to `main`.
2. In the repo: **Settings → Pages → Build and deployment → Source:
   Deploy from a branch → main / (root) → Save**.
3. Your page goes live at `https://<your-username>.github.io/<repo-name>/`.

Never commit your `.env` — the included `.gitignore` already excludes it.

## Notes

- Includes road, track and treadmill runs for the chosen year.
- Route polylines are cached in `polylines.json` (gitignored) so re-runs are fast.
- Re-run any time to refresh with newer activities.
