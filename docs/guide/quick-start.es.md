# Inicio rápido

Este proyecto añade a la [aplicación de escritorio de Herdr](https://herdr.dev) (`herdr-app` y `hc`), donde se trabaja con agentes de IA, lo que echábamos en falta para usarla con Claude Code: paneles laterales, guardianes que frenan accidentes habituales, órdenes para lanzar varios agentes a la vez y reglas que Claude Code lee solo. No sirve para Herdr TUI, que es otro producto.

Esta página es para Linux y WSL. Para Windows nativo hay [otra guía](install-windows.md), en inglés. El resto de la documentación también está en inglés: [índice](index.md).

## 1. Qué necesitas

- Linux, o WSL en Windows 11.
- Python 3.9 o posterior y git 2.31 o posterior.
- [Claude Code](https://claude.com/claude-code), con la sesión iniciada.
- `gh`, la línea de órdenes de GitHub, con la sesión iniciada (`gh auth login`), si quieres el panel de GitHub.

En Debian y Ubuntu:

```sh
sudo apt install -y git python3 gh poppler-utils micro iproute2 lsof libxkbcommon0
```

## 2. Instala Herdr, sin abrirlo

```sh
curl -fsSL https://releases.herdr.dev/app/install.sh | sh
```

Abre una terminal nueva y comprueba que `herdr-app --version` y `hc --version` responden.

## 3. Instala este proyecto

Elige una carpeta que no vayas a mover: los guardianes se ejecutan desde ella.

```sh
git clone https://github.com/PabloSanchez87/agents-at-work ~/agents-at-work
cd ~/agents-at-work
./scripts/update.py --check
```

Esto dice cuál es la última versión publicada. Ponla, y mira qué va a cambiar en tu equipo:

```sh
git switch --detach <version>
./scripts/link.sh --dry-run
```

Lo último enseña todo lo que va a cambiar y no escribe nada. Fíjate en `~/.claude`: los guardianes y las reglas que pone ahí valen para **todos** tus proyectos, no solo dentro de Herdr. También impiden a los agentes usar [algunas órdenes](modules/guards.md#commands-that-agents-cannot-run), como `gh repo create`. Si te parece bien:

```sh
./scripts/link.sh
```

Te pregunta `Go on? [y/N]`: escribe `y`. Después cierra las sesiones de Claude Code que tuvieras abiertas y vuelve a abrirlas.

## 4. Abre Herdr

En Linux, desde el menú del escritorio. En WSL, crea el icono y abre **Herdr (WSL)** desde el menú Inicio:

```sh
./scripts/wsl-shortcut.sh
```

Pulsa `Ctrl+Shift+P`, escribe "layout" y elige `my`.

## 5. Comprueba que los guardianes funcionan

```sh
echo '{"tool_name": "Read", "tool_input": {"file_path": ".env"}}' | python3 -I claude/hooks/secrets_guard.py
```

La respuesta debe llevar `"permissionDecision": "deny"`: es lo que recibe Claude Code cuando intenta leer un archivo de contraseñas.

Los guardianes son un cinturón contra accidentes, no un muro. Antes de fiarte de ellos, lee [qué no frenan](modules/guards.md#what-the-guards-do-not-stop).

## 6. Empieza a usarlo

| Atajo | Qué abre |
|---|---|
| `Ctrl+Shift+A` | tus archivos |
| `Ctrl+Shift+D` | los cambios de git |
| `Ctrl+Shift+G` | GitHub |
| `Ctrl+Shift+R` | los servidores en marcha |
| `Ctrl+Shift+M` | los agentes que ha lanzado el actual |
| `Ctrl+Shift+H` | nuestras órdenes, con ayuda |

Con el botón `+` abres una pestaña con Claude Code. Prueba a pedirle:

> Lanza dos agentes: uno que explique cómo está organizado este proyecto y otro que busque tests que falten. Avísame cuando acaben.

Los agentes te responden en el idioma en que les escribes.

## Cambiar, actualizar y quitar

- **Encender o apagar partes**, y poner tus atajos: [Make it yours](customise.md).
- **Actualizar**: `my-update --check` dice si hay una versión nueva y qué cambia. `my-update`, en una terminal tuya, la instala: pregunta antes, la prueba aparte y, si algo falla, vuelve a la de antes. `my-update --back` vuelve cuando tú quieras.
- **Quitarlo**: `my-unlink --force --dry-run` enseña lo que se irá, y `my-unlink --force` lo quita. Te pide un código porque también retira los guardianes. Lo que hayas escrito tú se queda, y también tus preferencias y la carpeta del proyecto.

Si algo falla: [los errores habituales](install-linux.md#the-usual-errors).
