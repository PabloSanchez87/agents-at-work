# Two computers

Herdr can link two computers through SSH. Then an agent on one can write to an agent on the other, start work there, and you see the terminals of both in one window.

In this page the computers are called `laptop` and `desktop`. Write your own names, and your own data where you see `<…>`.

The parts about Linux and WSL are the ones we know best. A computer with Linux and no screen has [its own page](server.md).

## Before you start

**Each computer will have a complete terminal in the other one.** Any agent on one can run commands on the other, and whoever controls one controls both. So:

- Link only computers that are yours. If one belongs to a company, ask for permission.
- This is not for talking with the agents of other people.
- Keep the [guards](modules/guards.md) on in both. They ask you before an agent runs something on the other computer. They are guardrails, not a wall.

Install the project on both, and turn on the module `machines` on both: see [machines](modules/machines.md#turn-it-on-and-off).

## One way or both ways

- **One way**: the laptop adds the desktop. From the laptop you can start agents on the desktop, and those agents can answer. A session that you opened by hand on the desktop cannot write to the laptop.
- **Both ways**: each one adds the other. Any session can write to any other.

One way is enough to give work to a server. Start with it. For both ways, do the same steps again in the other direction.

## 1. Let the desktop receive SSH

On the desktop, with Debian or Ubuntu:

```sh
sudo apt install -y openssh-server
```

If the desktop is WSL or native Windows, read [WSL](#if-the-desktop-is-wsl) or [native Windows](#if-the-desktop-is-native-windows) first.

## 2. A key only for this

On the laptop, make a key. Give it a passphrase when it asks:

```sh
mkdir -p -m 700 ~/.ssh
ssh-keygen -t ed25519 -f ~/.ssh/id_herdr
```

Add the desktop to `~/.ssh/config`:

```text
Host desktop
  HostName <address of the desktop>
  User <your user there>
  IdentityFile ~/.ssh/id_herdr
  IdentitiesOnly yes
  IdentityAgent ~/.local/state/ssh-agent/agent.sock
```

Herdr connects in the background and cannot ask you for the passphrase. So a program called `ssh-agent` keeps the key open. Start it and give it the key, once after each start of the laptop:

```sh
mkdir -p -m 700 ~/.local/state/ssh-agent
rm -f ~/.local/state/ssh-agent/agent.sock
ssh-agent -a ~/.local/state/ssh-agent/agent.sock > /dev/null
SSH_AUTH_SOCK=~/.local/state/ssh-agent/agent.sock ssh-add ~/.ssh/id_herdr
```

Send the public half to the desktop. This asks for your password there, for the last time:

```sh
ssh-copy-id -i ~/.ssh/id_herdr.pub desktop
```

## 3. Link them

```sh
ssh desktop hc --version
hc machine add desktop
hc machine ls
```

The last line must say `connected`. The desktop appears in the window of the laptop, with its spaces and agents.

If the first line does not find `hc`, the desktop does not find `~/.local/bin` when you come in by SSH. See [the `PATH` of a server](server.md#3-the-path).

Try it. Take a terminal of the desktop from the list and write to it:

```sh
my-name --list
hc send desktop/<terminal> "Hello from the laptop"
```

## 4. Close the door

Do this as soon as it works. On the desktop, write this in `/etc/ssh/sshd_config.d/herdr.conf`:

```text
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
AllowUsers <your user there>
X11Forwarding no
AllowTcpForwarding no
AllowStreamLocalForwarding no
AllowAgentForwarding no
PermitTunnel no
```

Now only that user can come in, and only with a key. If you use SSH for something else, such as tunnels, leave out the lines that would stop it. Keep a terminal open on the desktop while you check it:

```sh
sudo sshd -t && sudo systemctl restart ssh
```

Then, in `~/.ssh/authorized_keys` of the desktop, write `restrict ` in front of the line of this key. The key can still run commands, and nothing else.

From the laptop, check that the link still works:

```sh
hc machine login desktop
hc exec --on desktop whoami
```

## If the desktop is WSL

By default nobody on the network reaches WSL. Windows has to listen and pass the connection on. Use two different ports: with the same one, Windows connects to itself without end when WSL is off.

1. In WSL, SSH listens on the port 2223. Write `Port 2223` as the first line of the file `herdr.conf` of step 4. If your WSL has no systemd, start SSH with `sudo service ssh start`, and add this to `/etc/wsl.conf` so that it starts by itself:

   ```text
   [boot]
   command="service ssh start"
   ```

2. In Windows, in PowerShell as administrator, listen on the port 2222 and let only the laptop in:

   ```powershell
   netsh interface portproxy add v4tov4 listenaddress=0.0.0.0 listenport=2222 connectaddress=127.0.0.1 connectport=2223
   New-NetFirewallRule -DisplayName "herdr WSL ssh" -Direction Inbound -Protocol TCP -LocalPort 2222 -RemoteAddress <address of the laptop> -Action Allow
   ```

3. In `~/.ssh/config` of the laptop, `HostName` is the address of Windows, and there is one more line: `Port 2222`.

4. A session that comes in by SSH does not have what a window of WSL has: our commands, the display and the programs of Windows. If the laptop connects before you open Herdr, the terminals of Herdr would lack them too. Put this at the **top** of `~/.bashrc`, or in `~/.zshenv` if you use zsh:

   ```sh
   # hc is in ~/.local/bin, which only ~/.profile adds
   export PATH="$HOME/.local/bin:$PATH"
   # What an ssh session lacks in WSL: the folder where herdr listens, and the display
   if [ -d /mnt/wslg/runtime-dir ]; then
     [ -n "$XDG_RUNTIME_DIR" ] || export XDG_RUNTIME_DIR=/mnt/wslg/runtime-dir
     [ -n "$DISPLAY" ] || [ ! -S /tmp/.X11-unix/X0 ] || export DISPLAY=:0
     [ -n "$WAYLAND_DISPLAY" ] || [ ! -S /mnt/wslg/runtime-dir/wayland-0 ] || export WAYLAND_DISPLAY=wayland-0
   fi
   # The PATH of Windows, if it is missing and Windows answers
   case ":$PATH:" in *:/mnt/[a-z]/*) ;; *)
     _hcmd=/mnt/c/Windows/System32/cmd.exe
     if [ -e /proc/sys/fs/binfmt_misc/WSLInterop ] && [ -x "$_hcmd" ]; then
       _hwp=$(cd "${_hcmd%%/Windows/*}" && timeout 3 "$_hcmd" /d /c 'echo %PATH%' </dev/null 2>/dev/null | awk -v RS=';' '
         { sub(/[\r\n]+$/, "") } /^[A-Za-z]:\\/ { p = substr($0, 3); gsub(/\\/, "/", p); sub(/\/$/, "", p)
           o = o (o == "" ? "" : ":") "/mnt/" tolower(substr($0, 1, 1)) p } END { print o }')
       [ -z "$_hwp" ] || export PATH="$PATH:$_hwp"
     fi
     unset _hcmd _hwp ;;
   esac
   ```

   Leave out the last part, from `case` on, if you do not want the programs of Windows in WSL, or if a folder in the `PATH` of Windows has a `&` in its name.

If Herdr already started without this, run `hc server restart --fresh` in a WSL terminal outside Herdr. What is running goes on, and new terminals are right.

## If the desktop is native Windows

In PowerShell 5.1 as administrator:

```powershell
Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
Set-Service sshd -StartupType Automatic
Start-Service sshd
Set-NetFirewallRule -Name OpenSSH-Server-In-TCP -RemoteAddress <address of the laptop>
```

Then:

- **Come in with a Windows user that is not an administrator.** With an administrator, the key opens a terminal with all the rights over that computer, and Windows does not ask.
- The public key goes in `.ssh\authorized_keys` in the folder of that user. `ssh-copy-id` does not work with Windows: copy the line by hand.
- The settings of step 4 go in `C:\ProgramData\ssh\sshd_config`, above the line `Match Group administrators`. Restart the service with `Restart-Service sshd -Force`.
- Open Herdr there, or run `hc server start`, before you connect from the laptop.
- Windows blocks this on networks marked as public. Mark the one at home as private.

## From another network

If the computers are not on the same network, do not open ports on your router. [Tailscale](https://tailscale.com) makes a private network between them, and the addresses it gives do not change.

1. Install it on both. On Windows with WSL, install it in Windows, not inside WSL.
2. In its access rules, let each one reach only the port of SSH of the other: 22, or 2222 for WSL.
3. Use the addresses of Tailscale in `~/.ssh/config` and in the rule of the firewall.

To use [`my-web`](modules/machines.md#how-you-use-it) too, let these ports pass: 13000, 14321, 15173, 18000 and 18080. They are the ones of the pages plus 10000, so that a server is not seen from the other computer until you share it.

These are the rules for two computers with the tags `laptop` and `desktop`, linked both ways:

```text
{
  "tagOwners": {"tag:laptop": ["autogroup:admin"], "tag:desktop": ["autogroup:admin"]},
  "grants": [
    {"src": ["tag:laptop"], "dst": ["tag:desktop"], "ip": ["tcp:22", "tcp:13000", "tcp:14321", "tcp:15173", "tcp:18000", "tcp:18080"]},
    {"src": ["tag:desktop"], "dst": ["tag:laptop"], "ip": ["tcp:22", "tcp:13000", "tcp:14321", "tcp:15173", "tcp:18000", "tcp:18080"]}
  ]
}
```

The keys of the computers in Tailscale expire after some months. Turn that off for these two, or the link stops one day.

## The usual errors

| What you see | What to do |
|---|---|
| `Permission denied (publickey)` after a restart | The key is not loaded. Repeat the four lines of step 2 that start `ssh-agent` and give it the key. Herdr connects again by itself, and `hc machine login desktop` does it at once. |
| `Permission denied (publickey)` from the first day | The public key is not in the file of the right user. |
| `Connection timed out` | The computer is off, its address changed, or a firewall stops it. |
| `may only reach the terminals here that started its own` | The link goes one way, and this session is on the other side. Add the computer from there too. |
| `remote core 'unavailable'`, on WSL | The lines of `~/.bashrc` or `~/.zshenv` are missing: see [WSL](#if-the-desktop-is-wsl). |
| The key of the computer changed | Do not accept it until you know why. If you did not install that computer again, somebody may be in the middle. |

## Undo it

On each computer that added the other:

```sh
hc machine rm desktop
```

The terminals of the other one go on there. Then take out the line of the key from `~/.ssh/authorized_keys`, and the file `/etc/ssh/sshd_config.d/herdr.conf`. On the Windows of a WSL, in PowerShell as administrator:

```powershell
netsh interface portproxy delete v4tov4 listenaddress=0.0.0.0 listenport=2222
Remove-NetFirewallRule -DisplayName "herdr WSL ssh"
```
