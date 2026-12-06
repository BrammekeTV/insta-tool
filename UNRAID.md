# Installing IG Studio on Unraid

This guide takes about 30 minutes the first time. You need:

- Your Unraid server, with Docker enabled (**Settings → Docker → Enable Docker: Yes**)
- A PC on the same network, with this repository on it (for example `F:\insta-tool`)
- Your Claude API key (optional, for AI captions, ideas and video text)

Afterwards IG Studio runs as a container called `ig-studio`, and you open it on your phone.

---

## 1. Install the Compose plugin

IG Studio is started with Docker Compose. Unraid doesn't include it, so add a plugin:

1. In the Unraid web UI, open **Apps**.
2. Search for **Compose Manager Plus** and install it. (The older "Docker Compose Manager" works too.)
3. A **Compose** section now appears at the bottom of the **Docker** tab.

## 2. Put the code on the server

Pick one way.

### Way A: copy it from your PC (easiest)

1. On Unraid, open **Shares**, click **appdata** and set **Export** under *SMB Security Settings* to **Yes** (choose *Private* and add your user if you want a password). Click **Apply**.
2. On your PC, open File Explorer and type `\\TOWER\appdata` in the address bar (use your server's name or IP instead of `TOWER`).
3. Make a folder `ig-studio`, and inside it a folder `src`.
4. Copy everything from `F:\insta-tool` into `\\TOWER\appdata\ig-studio\src` **except** the hidden `.git` folder (it's not needed).

You should now have `\\TOWER\appdata\ig-studio\src\docker-compose.yml`, `app.py`, `static\` and so on.

### Way B: download it from GitHub on the server

Open the Unraid terminal (the `>_` icon at the top right of the web UI) and paste:

```bash
mkdir -p /mnt/user/appdata/ig-studio
docker run --rm -v /mnt/user/appdata/ig-studio:/git alpine/git clone https://github.com/BrammekeTV/insta-tool.git src
```

This uses a small throwaway container with git in it, so you don't need to install anything.
If the repository is private, GitHub asks for a username and a *personal access token* instead of your password
(GitHub → Settings → Developer settings → Personal access tokens). Way A avoids that.

## 3. Fill in your settings

1. In `ig-studio/src`, copy `.env.example` to a new file called `.env` (on Windows: copy, paste, rename. Make sure it isn't called `.env.txt`).
   In the terminal you can do: `cp /mnt/user/appdata/ig-studio/src/.env.example /mnt/user/appdata/ig-studio/src/.env`
2. Open `.env` in a text editor (Notepad is fine) and fill in:

| Setting | What to put |
|---|---|
| `APP_PASSWORD` | A long password. You'll use it to log in on your phone. |
| `PUBLIC_BASE_URL` | Your public address from step 6, like `https://ig.yourdomain.com`. You can leave the example for now and fill it in later. |
| `ANTHROPIC_API_KEY` | Your Claude API key from console.anthropic.com. Leave it empty to switch AI off. |
| `TZ` | Already `Europe/Amsterdam`. |

Keep `.env` private. It's ignored by git, so it never ends up on GitHub.

## 4. Start the container

### With the Compose plugin

1. Go to **Docker**, scroll down to **Compose**, click **Add New Stack** and name it `ig-studio`.
2. Open the stack's settings (gear icon) and set its folder / *Project directory* to `/mnt/user/appdata/ig-studio/src`.
   (Some versions ask you to paste the compose file instead. In that case paste the contents of `docker-compose.yml`
   and put the `.env` contents in the stack's **Edit ENV** box.)
3. Click **Compose Up**. The first build takes 2 to 5 minutes, because it downloads Python and ffmpeg.

### Or in the terminal

```bash
cd /mnt/user/appdata/ig-studio/src
docker compose up -d --build
```

When it's done, `ig-studio` shows up in the Docker tab with a green "started" icon.

## 5. Open it

On your PC or phone (on your home Wi-Fi), go to `http://YOUR-UNRAID-IP:8085`.
Log in with `admin` and the password from `.env`. You'll see the **Connect Instagram** screen. Leave it for a moment
and set up the public address first.

## 6. Give it a public https address

Instagram's servers download your photos and videos from IG Studio, so it needs an address on the internet.
A Cloudflare Tunnel does this without opening ports on your router.

1. Put a domain on Cloudflare (a cheap one is fine) at dash.cloudflare.com.
2. Go to **Zero Trust → Networks → Tunnels → Create a tunnel → Cloudflared**, give it a name, and copy the **token**
   (the long text after `--token`).
3. On Unraid, open **Apps**, search **cloudflared**, install it, and paste the token in the token field.
4. Back in Cloudflare, add a **Public hostname** to the tunnel: subdomain `ig`, your domain, service type `HTTP`,
   URL `YOUR-UNRAID-IP:8085`.
5. Set `PUBLIC_BASE_URL=https://ig.yourdomain.com` in `.env`, then restart IG Studio (step 8 shows how).
6. In IG Studio go to **Settings → Connection → Test public link**. It should say *Public link works*.

Only the `/media/...` path works without a password. Everything else asks for your login.
If you already use a reverse proxy (Nginx Proxy Manager, SWAG, Traefik), you can add a host for port 8085 with SSL instead.

## 7. Connect Instagram

Follow **Step 3: Connect Instagram through a Meta app** in the [README](README.md#step-3-connect-instagram-through-a-meta-app-one-time-about-10-minutes).
It takes about 10 minutes, and you only do it once.

Then fill in **Settings** (your business, conventions and hashtag sets). Tips, AI ideas and the video maker's
"From a convention" button all use them.

Tip: on your phone, open the page and choose **Add to Home Screen**, so it opens like an app.

---

## 8. Everyday maintenance

**Restart after changing `.env`:** Compose plugin → **Compose Down**, then **Compose Up**. Or in the terminal:

```bash
cd /mnt/user/appdata/ig-studio/src && docker compose up -d
```

**Update to a newer version:**

- If you used Way A: copy the new files from your PC over the old ones (your `.env` stays as long as you don't overwrite it).
- If you used Way B:
  ```bash
  docker run --rm -v /mnt/user/appdata/ig-studio/src:/git alpine/git pull
  ```

Then rebuild: Compose plugin → **Compose Up** (with *rebuild* if it asks), or

```bash
cd /mnt/user/appdata/ig-studio/src && docker compose up -d --build
```

**Logs:** Docker tab → click the `ig-studio` icon → **Logs**.

**Backups:** everything that matters is in `/mnt/user/appdata/ig-studio/data` (your connection, settings, drafts and stats).
The *Appdata Backup* plugin from Apps backs it up automatically.

## Troubleshooting

| Problem | Fix |
|---|---|
| The page doesn't load | Check the container is started in the Docker tab, and that you used port **8085**. |
| "Set the APP_PASSWORD environment variable" in the logs | `.env` is missing or still called `.env.txt`. |
| Test public link fails | Check the tunnel shows *Healthy* in Cloudflare, and `PUBLIC_BASE_URL` has `https://` and no `/` at the end. |
| Posting fails with "couldn't fetch the file" | Same as above: Instagram can't reach your public address. |
| Video maker says it needs ffmpeg | You're running an old image. Rebuild with `docker compose up -d --build`. |
| Scheduled posts didn't go out | The server must be on at that time. Check the Plan tab for the error message. |
| Port 8085 is already used | Change `"8085:8080"` in `docker-compose.yml` to another port, like `"8095:8080"`. |
