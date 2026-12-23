# A server without a screen

A Linux computer that is always on, such as a virtual machine, where the agents work. You see it from Herdr's window on your laptop. You close the laptop, and the work goes on.

In this page the server is called `srv`. It was tried on a virtual machine with Debian 13.

## 1. Install

On the server, follow [Install it on Linux](install-linux.md) up to step 5. Herdr's installer leaves the window too. On a server it is simply not used: skip step 6.

Give the server a name. It is the one you will use for it on the laptop:

```sh
mkdir -p ~/.config/my-herdr
echo srv > ~/.config/my-herdr/machine-name
python3 scripts/preferences.py set module.machines on
./scripts/link.sh
```

## 2. Let Herdr start by itself

The program that keeps the terminals, `hc`, has to start with the server and go on when you leave. Allow your user to have programs running without a session:

```sh
sudo loginctl enable-linger -- <your user>
```

Write this in `~/.config/systemd/user/herdr-core.service`:

```ini
[Unit]
Description=herdr core (hc)

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=%h/.local/bin/hc server start

[Install]
WantedBy=default.target
```

And turn it on:

```sh
systemctl --user daemon-reload
systemctl --user enable herdr-core.service
```

## 3. The PATH

This is the usual surprise. A program that systemd starts does not read `~/.bashrc`. Everything works while you start Herdr by hand, and after the first restart the agents do not find `claude`, `node` or our commands.

`link.sh` repairs it when it sees it: it writes `~/.config/environment.d/10-my-herdr-path.conf`, and says so. Restart the server, and check it:

```sh
hc exec -- sh -c 'for p in claude hc my-name; do command -v $p; done'
```

It must print three lines. If you change that file later, restart the server again: `hc server restart` keeps the old `PATH`.

The same happens with `ssh srv <command>`. On Debian and Ubuntu, `~/.bashrc` stops near the top when nobody is at the keyboard. Put this line above that point, or in `~/.zshenv` if you use zsh:

```sh
export PATH="$HOME/.local/bin:$PATH"
```

## 4. Sign in without a browser

- **Claude Code**: start `claude`. It gives you an address. Open it on the laptop, and paste the code it gives you.
- **GitHub**:

  ```sh
  GH_BROWSER=true gh auth login --hostname github.com --git-protocol https --web
  ```

  Write the code at `https://github.com/login/device`, on the laptop.
- **Codex**: `codex login --device-auth`.

## 5. See it from the laptop

Link it from the laptop, one way: [Two computers](two-computers.md). The server is the `desktop` of that page.

```sh
hc machine add srv
hc machine ls
```

If `hc machine ls` says `stops at logout`, the first command of step 2 is missing.

To start a long task there, that goes on when you close the laptop, open a terminal of the server in the window and start Claude Code in it. That session belongs to the server.

## 6. Before you leave agents working alone

- **A separate computer is a good protection**, better than the guards. Keep on it only the projects that the agents need, and tokens with few permissions.
- **Docker**: whoever can use it can become administrator of the server without a password. If the agents need it, use Docker's [rootless mode](https://docs.docker.com/engine/security/rootless/), and take your user out of the group `docker`.
- **Many projects at once** use up the number of files that Linux can watch. If a program complains about `inotify`, put these two lines in `/etc/sysctl.d/99-inotify.conf` and run `sudo sysctl --system`:

  ```text
  fs.inotify.max_user_instances = 1024
  fs.inotify.max_user_watches = 1048576
  ```

## Undo it

```sh
systemctl --user disable herdr-core.service
rm ~/.config/systemd/user/herdr-core.service
rm ~/.config/environment.d/10-my-herdr-path.conf
```

The last file was written by `link.sh`, and `my-unlink` does not take it out. For the rest, see [Uninstall](install-linux.md#uninstall).
