# Security

Please report a vulnerability **privately**: open the repository's **Security** tab and choose **Report a
vulnerability**. Don't open a public issue for it. Include the version, what an attacker could do, and the steps to
show it.

Only the latest release gets fixes.

## What Spyglass is built to protect

- The API keys for Jellyfin, Radarr, Sonarr and Seerr. They stay in `/data/settings.json` or your environment.
- Your main library. Guests can never delete from it.
- One guest's account from another.

Spyglass is meant for people you know. Serve it over HTTPS, and prefer a private network such as Tailscale to the
open internet. Run setup before you share the address.
