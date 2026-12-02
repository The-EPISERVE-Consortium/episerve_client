# Getting started

## Install

Every [release](https://github.com/The-EPISERVE-Consortium/episerve_client/releases/latest)
has a single-file program for Linux, macOS and Windows. It needs no Python.

=== "Linux"

    ```bash
    mkdir -p ~/.local/bin
    curl -fsSL -o ~/.local/bin/episerve \
      https://github.com/The-EPISERVE-Consortium/episerve_client/releases/latest/download/episerve-client-linux
    chmod +x ~/.local/bin/episerve
    episerve --version
    ```

    `~/.local/bin` must be on your `PATH`.

=== "macOS"

    ```bash
    mkdir -p ~/.local/bin
    curl -fsSL -o ~/.local/bin/episerve \
      https://github.com/The-EPISERVE-Consortium/episerve_client/releases/latest/download/episerve-client-macos
    chmod +x ~/.local/bin/episerve
    xattr -d com.apple.quarantine ~/.local/bin/episerve 2>/dev/null || true
    episerve --version
    ```

    The program is not signed. The `xattr` line stops macOS from blocking it.

=== "Windows"

    Download `episerve-client-windows.exe` from the
    [latest release](https://github.com/The-EPISERVE-Consortium/episerve_client/releases/latest),
    rename it to `episerve.exe` and put it in a folder on your `PATH`. Then, in PowerShell:

    ```powershell
    episerve --version
    ```

To run it from the source code instead, see [Development](development.md).

## Configure

The client needs the addresses of the platform. Put them in a file `.env` in the folder where
you work:

```env
EPISERVE_API_URL=https://api.episerve.zib.de
EPISERVE_CKAN_URL=https://data.episerve.zib.de
EPISERVE_DOIP_URL=https://doip.episerve.zib.de
```

You can also set them as environment variables, or pass them as flags (`--api-url` and so on).
A flag wins over an environment variable, and an environment variable wins over `.env`.

!!! warning "Which `.env` is used"
    The client reads the first `.env` it finds in the current folder or, if there is none, in
    the folders above it. A forgotten `.env` in a parent folder, with old addresses or an
    expired token, can therefore be used without you noticing. `login` always writes to
    `./.env` in the current folder.

Check the setup:

```bash
episerve health          # prints {"status": "ok"}
```

A `Connection error` mentioning `my-api-server` means the addresses are not set.

## Log in

Reading needs no account. Commands that start or change something (`trigger-model-run`,
`benchmark create`, `pathogen-card add-record`, ...) need a token:

```bash
episerve login -u <email> -p <password>      # saves EPISERVE_API_KEY in ./.env
episerve login status                        # shows when the token expires
```

The token is valid for one day. `HTTP 401` means there is no token or it has expired: log in
again. `HTTP 403` means your account lacks the right for that command; ask an administrator.

To avoid typing the password, set `EPISERVE_USERNAME` and `EPISERVE_PASSWORD` in `.env`; then
`episerve login` is enough. Keep that file private.

## Output

Every command prints JSON on stdout, so it can be piped into other tools. `--raw` prints it
without indentation:

```bash
episerve --raw list datasets | jq -r '.[].qid'
```

Errors go to stderr as `HTTP <code>: <message>`, and the exit code is not 0.

## Updates

```bash
episerve --version
```

prints the version and checks whether a newer release exists. The exit code is `0` if the
client is current, `1` if a newer release exists, and `2` if the check failed. When you use
the client in a terminal, it also checks once a day by itself and prints a note on stderr when
a new release is out. `--no-update-check`, or `EPISERVE_NO_CLIENT_UPDATE_CHECK=1`, turns that
off. To update, install again as above.
