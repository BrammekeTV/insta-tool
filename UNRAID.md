# Installing IG Studio on Unraid

This takes about 30 minutes the first time. You need:

- Your Unraid server, with Docker enabled (**Settings → Docker → Enable Docker: Yes**)
- Your Claude API key (optional, for AI captions, ideas and video text)

GitHub builds IG Studio into a ready-made Docker image every time the code changes:

```
ghcr.io/brammeketv/insta-tool:latest
```

So you don't need to copy any code to the server. Unraid downloads the image, and you only fill in a few settings.

---

## 1. Add the container

Pick one way. **Way A** uses Unraid's own screens and needs no plugins.

### Way A: Unraid's "Add Container" screen (easiest)

1. Open the **Docker** tab and click **Add Container** at the bottom.
2. Fill in the top fields:

   | Field | Value |
   |---|---|
   | Name | `ig-studio` |
   | Repository | `ghcr.io/brammeketv/insta-tool:latest` |
   | Network Type | `Bridge` |

3. Click **Add another Path, Port, Variable, Label or Device** for each row below.
   Pick the *Config Type* in the first column, then fill in the rest.

   | Config Type | Name | Container value | Host value / Value |
   |---|---|---|---|
   | Port | Web UI | Container Port `8080` | Host Port `8085` |
   | Path | Data | Container Path `/data` | Host Path `/mnt/user/appdata/ig-studio/data` |
   | Variable | Password | Key `APP_PASSWORD` | a long password you'll log in with |
   | Variable | Public address | Key `PUBLIC_BASE_URL` | your https address from step 3 (put `https://example.com` for now) |
   | Variable | Claude key | Key `ANTHROPIC_API_KEY` | your Claude API key, or leave empty |
   | Variable | Timezone | Key `TZ` | `Europe/Amsterdam` |

   Optional: `APP_USER` (default `admin`) and `ANTHROPIC_MODEL` (default `claude-sonnet-5-5`).
   For the password and the Claude key, set *Display* to **Always - Hide** (it's under "Show more settings" in each row's edit window).
4. Optional: set **WebUI** to `http://[IP]:[PORT:8080]` so the container's menu gets a "WebUI" link.
5. Click **Apply**. Unraid downloads the image (about 300 MB) and starts it.

Unraid remembers this as a template. To change a setting later, click the `ig-studio` icon → **Edit**.

### Way B: Docker Compose

Use this if you prefer keeping the settings in a file.

1. Install **Compose Manager Plus** from **Apps**. A **Compose** section appears at the bottom of the **Docker** tab.
2. Make the folder `/mnt/user/appdata/ig-studio/src` and put two files in it, `docker-compose.yml` and `.env`.
   Copy both from this repository, and save `.env.example` as `.env`.
   You can reach the folder from your PC as `\\TOWER\appdata` once the appdata share is exported
   (**Shares → appdata → SMB Security Settings → Export: Yes**).
3. Open `.env` in Notepad and fill in `APP_PASSWORD`, `PUBLIC_BASE_URL`, `ANTHROPIC_API_KEY` and `TZ` (see the table above).
4. In **Docker → Compose**, click **Add New Stack**, name it `ig-studio`, point it at `/mnt/user/appdata/ig-studio/src`,
   and click **Compose Up**. If your version asks you to paste the file instead, paste `docker-compose.yml`
   and put the `.env` contents in **Edit ENV**.

Or in the terminal (the `>_` icon at the top right):

```bash
cd /mnt/user/appdata/ig-studio/src && docker compose up -d
```

Keep `.env` private. It's ignored by git, so it never ends up on GitHub.

### Way C: build the image yourself

If you change the code yourself: copy the whole repository to `/mnt/user/appdata/ig-studio/src`, swap the `image:` line
in `docker-compose.yml` for `build: .`, and run `docker compose up -d --build`.

## 2. Open it

On your PC or phone (on your home Wi-Fi), go to `http://YOUR-UNRAID-IP:8085`.
Log in with `admin` and your password. You'll see the **Connect Instagram** screen. Leave it for a moment
and set up the public address first.

## 3. Give it a public https address

Instagram's servers download your photos and videos from IG Studio, so it needs an **https** address on the internet.
Pick one option. Option A is the safest and needs no router changes. Option B is port forwarding.

### Option A: Cloudflare Tunnel (recommended, no port forwarding)

1. Put a domain on Cloudflare (a cheap one is fine) at dash.cloudflare.com.
2. Go to **Zero Trust → Networks → Tunnels → Create a tunnel → Cloudflared**, give it a name, and copy the **token**
   (the long text after `--token`).
3. On Unraid, open **Apps**, search **cloudflared**, install it, and paste the token in the token field.
4. Back in Cloudflare, add a **Public hostname** to the tunnel: subdomain `ig`, your domain, service type `HTTP`,
   URL `YOUR-UNRAID-IP:8085`.
5. Set `PUBLIC_BASE_URL` to `https://ig.yourdomain.com` and restart IG Studio (see step 5).

### Option B: port forwarding on your router

Use this if you'd rather not use Cloudflare. You open ports on your router to a small web server
(**Nginx Proxy Manager**) on Unraid, which adds the https certificate and passes traffic to IG Studio.

> **Don't forward port 8085 straight to IG Studio.** That would be plain http: Instagram may refuse it, and your
> login password would travel unencrypted over the internet. Always go through the proxy below.

**Before you start, check two things:**

- **You have a real public IP.** Compare the "WAN IP" on your router's status page with what
  [whatismyipaddress.com](https://whatismyipaddress.com) shows. If they differ, or the router's starts with `100.64`–`100.127`,
  your provider uses CGNAT and port forwarding won't work. Use Option A instead, or ask your provider for a public IP.
- **Your Unraid server has a fixed local IP.** Set it in **Settings → Network Settings**, or reserve it in your router's DHCP settings,
  so the forwarding rule keeps pointing at it.

**1. Get a free address that follows your home IP (DuckDNS)**

1. Go to [duckdns.org](https://www.duckdns.org), sign in, and create a subdomain, for example `myshop-ig` → `myshop-ig.duckdns.org`. Copy your **token**.
2. On Unraid, install **duckdns** from **Apps**. Fill in your subdomain (without `.duckdns.org`) and the token.
   It keeps the address pointed at your home IP, even when your provider changes it.

If you own a domain already, you can point a subdomain at your home IP instead.

**2. Install Nginx Proxy Manager**

1. On Unraid, install **Nginx Proxy Manager** from **Apps** (the "Nginx-Proxy-Manager-Official" or jlesage version both work).
2. Unraid's own web UI already uses ports 80 and 443, so the template maps the proxy to other host ports.
   Note the **HTTP** and **HTTPS** host ports on the template (for example `1880` and `18443`).
   You'll need them in the next step.
3. Open the proxy's admin page (the WebUI link on its icon) and log in. The first time, the official image uses
   `admin@example.com` / `changeme` and asks you to change it straight away.

**3. Forward the ports on your router**

In your router's settings (often under *Port forwarding*, *NAT* or *Virtual servers*), add two rules:

| Name | External port | Internal IP | Internal port | Protocol |
|---|---|---|---|---|
| web-http | `80` | your Unraid IP | the proxy's HTTP port (e.g. `1880`) | TCP |
| web-https | `443` | your Unraid IP | the proxy's HTTPS port (e.g. `18443`) | TCP |

Port 80 has to be forwarded too: Let's Encrypt uses it to check that you own the address before it gives you a certificate.

**4. Add IG Studio to the proxy**

1. In Nginx Proxy Manager, go to **Hosts → Proxy Hosts → Add Proxy Host**.
2. **Details** tab: Domain name `myshop-ig.duckdns.org`, Scheme `http`, Forward Hostname/IP your Unraid IP,
   Forward Port `8085`. Tick **Block Common Exploits**.
3. **SSL** tab: pick **Request a new SSL Certificate**, tick **Force SSL** and **HTTP/2 Support**, agree to the terms, and **Save**.
4. After a few seconds, open `https://myshop-ig.duckdns.org` from your phone **on mobile data** (not Wi-Fi). You should get the IG Studio login.
5. Set `PUBLIC_BASE_URL` to `https://myshop-ig.duckdns.org` and restart IG Studio (see step 5).

If the certificate request fails, port 80 doesn't reach the proxy yet. Check the forwarding rule and the proxy's HTTP port.
Some providers block incoming port 80. In that case use Option A.

### Check it works

In IG Studio go to **Settings → Connection → Test public link**. It should say *Public link works*.

Only the `/media/...` path works without a password. Everything else asks for your login, so use a long password.

## 4. Connect Instagram

Follow **Step 3: Connect Instagram through a Meta app** in the [README](README.md#step-3-connect-instagram-through-a-meta-app-one-time-about-10-minutes).
It takes about 10 minutes, and you only do it once.

Then fill in **Settings** (your business, conventions and hashtag sets). Tips, AI ideas and the video maker's
"From a convention" button all use them.

Tip: on your phone, open the page and choose **Add to Home Screen**, so it opens like an app.

---

## 5. Everyday maintenance

**Change a setting:** Way A: click the `ig-studio` icon → **Edit**, change it, **Apply**.
Way B: edit `.env`, then **Compose Down** and **Compose Up** (or `docker compose up -d` in the terminal).

**Update to the newest version:** GitHub builds a new image whenever the code changes.

- Way A: on the **Docker** tab click **Check for Updates**. When `ig-studio` says *update ready*, click it and **Apply update**.
- Way B: in the terminal run
  ```bash
  cd /mnt/user/appdata/ig-studio/src && docker compose pull && docker compose up -d
  ```
  (or **Update Stack** in the Compose plugin).

Your data stays: it lives in `/mnt/user/appdata/ig-studio/data`, outside the container.

**Logs:** Docker tab → click the `ig-studio` icon → **Logs**.

**Backups:** everything that matters is in `/mnt/user/appdata/ig-studio/data` (your connection, settings, drafts and stats).
The *Appdata Backup* plugin from Apps backs it up automatically.

## Troubleshooting

| Problem | Fix |
|---|---|
| The page doesn't load | Check the container is started in the Docker tab, and that you used port **8085**. |
| "Set the APP_PASSWORD environment variable" in the logs | The `APP_PASSWORD` variable is missing (Way A) or `.env` is missing or called `.env.txt` (Way B). |
| Image download says "denied" or "unauthorized" | The image isn't public yet. On GitHub open your profile → **Packages** → `insta-tool` → **Package settings** → **Change visibility → Public**. |
| Test public link fails | Cloudflare: check the tunnel shows *Healthy*. Port forwarding: open the address on mobile data, and check both router rules. In both cases `PUBLIC_BASE_URL` needs `https://` and no `/` at the end. |
| Posting fails with "couldn't fetch the file" | Same as above: Instagram can't reach your public address. |
| Video maker says it needs ffmpeg | You're running an old image. Update it (see step 5). |
| Scheduled posts didn't go out | The server must be on at that time. Check the Plan tab for the error message. |
| Port 8085 is already used | Use another host port, like `8095` (Way A: edit the port; Way B: change `"8085:8080"`). Update the proxy or tunnel to match. |
