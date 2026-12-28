# Installing Spyglass

The short version is in the [README](../README.md#install). This page covers HTTPS, updates, backups and settings.

## Folders

Spyglass tells guest titles from your main library by **folder**, so Radarr and Sonarr each need two root folders,
and neither may sit inside the other:

| | Main library | Guests |
|---|---|---|
| Radarr | `/data/media/movies` | `/data/guest/movies` |
| Sonarr | `/data/media/tv` | `/data/guest/tv` |

Add the two guest folders to Jellyfin as their own libraries. **Jellyfin must see them under the same paths** as
Radarr and Sonarr do, because that is how Spyglass finds the libraries to turn on for each guest.

Spyglass needs no access to the folders itself. It asks Radarr and Sonarr whether the guest folders are accessible, and
pauses new requests while one is not.

## HTTPS

Phones only install web apps and allow notifications over HTTPS. Set it up first, then run the wizard at the
`https://` address.

**Tailscale**, for a private server:

```bash
tailscale serve --bg 8000
```

**Caddy**, for a domain name:

```
spyglass.example.com {
    reverse_proxy spyglass:8000
}
```

Once HTTPS works, change the port line to `"127.0.0.1:8000:8000"` so nobody uses the plain address by mistake. (Drop
it completely if your proxy runs in the same Docker network.)

## Addresses

The addresses you type in the wizard are used by the Spyglass *container*. There, `localhost` means Spyglass itself.
Use the server's network address (`http://192.168.1.10:7878`) or, in the same Docker network, the container's name
(`http://radarr:7878`).

## Update

```bash
docker compose pull && docker compose up -d
```

The database upgrades itself. Make a backup first.

## Back up

Everything is in the `spyglass-data` volume: `spyglass.sqlite3` (people, budgets, requests) and `settings.json`
(your setup, **including API keys**).

```bash
docker compose stop
docker run --rm -v spyglass-data:/data -v "$PWD":/backup alpine tar czf /backup/spyglass-backup.tgz -C /data .
docker compose start
```

Compose adds your folder's name in front of the volume's. `docker volume ls` shows the exact one.

## Change the setup later

Run the wizard again by removing the saved answers. People, budgets and requests are kept.

```bash
docker compose exec spyglass rm /data/settings.json
docker compose restart
docker logs spyglass      # shows the new setup code
```

You can then delete the old "Spyglass" key in Jellyfin (Dashboard, API Keys).

## Settings as environment variables

Every setting can also be a `GL_*` environment variable, which always wins over the wizard. The full list, with
notes, is in [`.env.example`](../.env.example). A few are only available there:

| Variable | What it does |
|---|---|
| `GL_AUTO_ADD_USERS=true` | New Jellyfin accounts appear on the Bridge by themselves, with 0 GB |
| `GL_NEW_USER_TEMPLATE_ID` | New people get the same Jellyfin settings as this account |
| `GL_QBITTORRENT_*` | Promoting a title also cleans up its torrent |
| `GL_SEERR_SECRET` | Requests an admin makes in Seerr promote a guest's title |

## Something's wrong

| You see | Try |
|---|---|
| "No Radarr answered at that address" | Don't use `localhost`. See [Addresses](#addresses). |
| "Harbour is fogged in", requests paused | Radarr or Sonarr can't open its guest folder. Check it there under Settings, Media Management. If you set `GL_GUEST_DRIVE_PATH`, that folder must exist in the Spyglass container too. |
| Sign-in works, then you are signed out | Setup was finished over HTTPS, but you opened the `http://` address. |
| No "Add to Home Screen" on a phone | Open the `https://` address in Safari (iPhone) or Chrome (Android). |
