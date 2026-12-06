# IG Studio: your self-hosted Instagram helper

A small web app for your Unraid server that you use from your phone. It has six tabs:

| Tab | What it does |
|---|---|
| **Swap** | Replace a post, such as your convention schedule: upload a new image, tag people, keep or edit the caption. The new post goes live first, **then** the old one is deleted. |
| **Create** | Make a photo, carousel (2–10 items) or Reel post. Post it now, schedule it, or save it as a draft. Insert saved hashtag sets and caption templates, or let Claude write caption options (it looks at your photo too). A scheduled post can also delete an older post once it's live, so a schedule swap can go out at a set time. |
| **Create → Video maker** | Turn photos and clips into a vertical Reel (1080 × 1920) with text on screen. Four styles: **Showcase**, **Announcement**, **Countdown** (to your next convention) and **Process** (step labels, sped-up clips). Fill the text from a convention in one tap, or let Claude write it. Add your own music if you like. The finished video is saved as a Reel draft, ready to schedule. |
| **Plan** | A calendar of your scheduled and recent posts, plus your upcoming conventions. Edit a draft's caption or time, watch a video draft, post it now, or delete it. |
| **Stats** | Followers, reach, views and interactions per post. It also shows what works best for you: which format, which day you post, which time of day. |
| **Ideas** | Free tips from your own numbers and calendar, and post ideas and advice from Claude. Tap **Use this idea** to start a post from one. |
| **Settings** | Your business profile (Claude uses it to sound like you), conventions, hashtag sets, caption templates, connection. |

**No face, no video of you:** *"Never suggest showing my face or me on video"* is on by default.
Claude then only suggests faceless content: hands-only process clips, product shots, flat lays,
booth-setup timelapses, and text-on-screen Reels.

It uses Instagram's official API, so there's no risk of your account being flagged for scraping or unofficial automation.

---

## Setup

### Step 1: Put the files on Unraid and start the container

**[UNRAID.md](UNRAID.md) walks through this step by step**, including updating, backups, port forwarding and troubleshooting.

GitHub builds a ready-made image on every change: `ghcr.io/brammeketv/insta-tool:latest`. In short:

1. On Unraid: **Docker → Add Container**, Repository `ghcr.io/brammeketv/insta-tool:latest`, port `8085` → `8080`,
   path `/mnt/user/appdata/ig-studio/data` → `/data`.
2. Add the variables:
   - `APP_PASSWORD`: the password for logging in to the tool
   - `PUBLIC_BASE_URL`: your public address from step 2 (you can fill this in afterwards)
   - `ANTHROPIC_API_KEY`: your Claude API key (from console.anthropic.com)
   - `TZ`: `Europe/Amsterdam`
3. Open `http://YOUR-UNRAID-IP:8085` and log in with `admin` and your password.

Prefer Docker Compose? Use `docker-compose.yml` with a `.env` file made from `.env.example`.
Your data (connection, drafts, stats) is kept in `/mnt/user/appdata/ig-studio/data`.

### Step 2: Give it a public https address

Instagram's servers download your images and videos from your server, so they need a public address.

**A. Cloudflare Tunnel (recommended, no port forwarding)**
1. Add a domain to Cloudflare (a cheap one is fine).
2. In the Cloudflare dashboard go to **Zero Trust → Networks → Tunnels → Create tunnel**, then copy the token.
3. On Unraid, install the **cloudflared** container from Apps and paste the token in.
4. Add a *Public hostname*, for example `ig.yourdomain.com`, pointing to `http://YOUR-UNRAID-IP:8085`.
5. Set `PUBLIC_BASE_URL: "https://ig.yourdomain.com"` and restart the container.

**B. Port forwarding on your router** with Nginx Proxy Manager and a free DuckDNS address. See [UNRAID.md, option B](UNRAID.md#option-b-port-forwarding-on-your-router) for the steps. Never forward port 8085 directly: always put an https proxy in front.

Only `/media/...` is open without a password. Files there are removed automatically after 3 days.
To check it works: **Settings → Connection → Test public link**.

### Step 3: Connect Instagram through a Meta app (one time, about 10 minutes)

Meta sometimes renames its menus, but the steps stay roughly the same.

1. Go to <https://developers.facebook.com> with the Facebook account that manages your Page.
2. **My Apps → Create app.** Choose the Business / "manage your Page and Instagram" option (the one that uses *Facebook Login*).
3. Add the **Instagram** product (Instagram API with *Facebook Login*).
4. Under **App settings → Basic**, copy the **App ID** and the **App secret**.
5. Open the **Graph API Explorer** (<https://developers.facebook.com/tools/explorer>):
   - Choose your app, then **Get User Access Token**
   - Tick: `instagram_basic`, `instagram_content_publish`, `instagram_manage_contents`,
     `instagram_manage_insights`, `pages_show_list`, `pages_read_engagement`, `business_management`
   - Press **Generate Access Token**, and make sure your Page and Instagram account are ticked in the popup
   - Copy the token
6. In the tool, paste the App ID, App secret and token, and press **Connect**.

The tool turns that token into one that doesn't expire. You can leave the app in **Development mode**.
Since you're its admin, it works for your own account without Meta reviewing it.

### Step 4: Fill in Settings

Add what you make, who it's for and how you talk, plus your upcoming conventions and a few hashtag sets.
The tips and Claude's ideas get much better with this information.

---

## Good to know

- **Stats under 100 followers:** Instagram doesn't share follower demographics or "when your followers
  are online" until you reach 100 followers. The tool instead works out your best day and time from how
  your own posts performed, and saves your follower count every day so you can see growth.
- **History:** Instagram only keeps account stats for about 90 days. The tool saves a copy every 6 hours,
  so your history keeps growing past that.
- **Scheduling:** the server checks every 30 seconds and publishes posts that are due. It has to be running at that time.
- **Reels:** must be MP4 or MOV. Instagram can take a few minutes to process them.
- **Video maker:** renders on your server with ffmpeg, one video at a time (about 10 seconds for a 15-second Reel
  on a normal PC; slower CPUs take longer). Videos can be 3 to 90 seconds. Emoji aren't drawn in the video text.
  Reels posted through the API can't use Instagram's music library, so use your own or royalty-free audio,
  or leave it silent and add a sound in the Instagram app.
- **Image shapes:** feed images must be between 4:5 and 1.91:1. Images outside that get borders or are cropped (your choice).
- **Tags:** up to 20 per photo. Tagging works on single photos, not carousels or Reels.
- **Deleting** a post also removes its likes and comments.
- **Claude costs:** each caption or ideas request is one short call to the API. For one account
  that's usually cents per day at most.

## Files

| File | What it is |
|---|---|
| `app.py` | Web server, routes, background scheduler |
| `insta.py` | Talking to Instagram, image preparation, publishing |
| `stats.py` | Collecting stats, summaries, free tips |
| `ai.py` | Claude captions, ideas and video text |
| `video.py` | The video maker (ffmpeg + text overlays) |
| `.env.example` | Template for your private `.env` settings |
| `UNRAID.md` | Step-by-step install guide for Unraid |
| `test/mock_graph.py` | Fake Instagram and Claude APIs for testing without a real account |
| `store.py` | Settings and database |
| `static/index.html` | The phone-friendly app |
| `data/config.json`, `data/app.db` | Your connection, settings, drafts and stats. Keep these private. |
