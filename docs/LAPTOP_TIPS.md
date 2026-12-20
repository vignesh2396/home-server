# Laptop-as-Server Tips (Xubuntu on the old laptop)

Everything here is optional but makes the laptop behave like an appliance: it
comes back by itself, never sleeps, and needs no keyboard after a power cut.

## 1. Auto power-on after a power cut (BIOS)

The laptop has no battery, so a power cut switches it off instantly. Most Dells can
power back on when the charger returns:

1. Reboot and press **F2** at the Dell logo to enter the BIOS.
2. Open **Power Management** and look for one of:
   - **AC Behavior / AC Recovery** -> set **Power On** (or "Last State")
   - **Wake on AC** -> **Enabled**
   - **Auto On** -> enable a daily schedule (Every Day + time) if there is no AC option
3. Press **F10** to save and exit.

Test: unplug the charger, plug it back in - the laptop should start by itself.
(Pressing the power button manually cannot be undone remotely; this covers power failures only.)

## 2. Automatic login (so the wall + panel start unattended)

The dashboard and the offline panel are X-session apps, so they need a logged-in session:

- Xubuntu GUI: **Settings -> Users -> Unlock -> Automatic Login** (select your user), or
- edit `/etc/lightdm/lightdm.conf`:
  ```ini
  [Seat:*]
  autologin-user=<your-user>
  autologin-session=xfce
  ```

The Telegram bot, timers and Tailscale are systemd services and start without any login.

## 3. Never sleep (server must stay up)

```bash
sudo sed -i 's/^#\?HandleLidSwitch=.*/HandleLidSwitch=ignore/' /etc/systemd/logind.conf
sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target
sudo systemctl restart systemd-logind
```

Also disable screen blanking in **Settings -> Power Manager** (or `xset s off -dpms`).

## 4. Optional: clean shutdown on power loss (UPS)

A small UPS (even 10 minutes) lets the system shut down cleanly instead of dying
mid-write, and many UPSes also report "mains back". Install `nut` or `apcupsd`,
configure the driver/monitor for your model, and set the shutdown threshold.
Combined with section 1 you get: clean shutdown on outage -> automatic boot when power returns.

## 5. SSH over Tailscale (remote administration, key-based)

Lets the dev PC reach the laptop from anywhere without a password:

```bash
# on the laptop
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
tailscale ip -4                       # note the 100.x.y.z address

sudo apt install -y openssh-server
sudo systemctl enable --now ssh
mkdir -p ~/.ssh && chmod 700 ~/.ssh
echo '<public key from the dev PC>' >> ~/.ssh/authorized_keys
chmod 600 ~/.ssh/authorized_keys
```

On the dev PC (Windows) the keypair lives in `~/.ssh/vickyhome_laptop` and the
`Host vickyhome-laptop` entry in `~/.ssh/config` (HostName = the laptop's MagicDNS
name, e.g. `vignesh-inspiron-3442.tail9a4004.ts.net`). Test with:

```powershell
ssh vickyhome-laptop hostname
```

Harden later: in `/etc/ssh/sshd_config` set `PasswordAuthentication no` and
`sudo systemctl restart ssh` once key login works.

## 6. Verify the whole chain

1. Unplug the charger (system goes down).
2. Plug it back in.
3. Within a minute or two the bot should message you: **"vickyhome is back online!"**

If it does not boot by itself, revisit section 1 (BIOS option names differ between
Inspiron models) and check whether the BIOS battery is healthy.
