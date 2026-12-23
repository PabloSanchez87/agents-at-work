#!/bin/sh
# Viewer engine: turns a document into one image per page for the "my-viewer" mod
# to paint with image(). Everything goes through PDF:
#   pdf                      → PNG pages (pdftoppm)
#   docx doc odt rtf pptx…   → PDF with LibreOffice (faithful to the document) → pages
#   html htm                 → PDF with headless Chrome (whole page) → pages
#   png jpg gif webp svg…    → copied as is
#
# Usage:
#   my-herdr-render render <file> <cache-folder>   → prints JSON {kind, pages:[{path,w,h}], total, error?}
#   my-herdr-render open <file-or-url>             → opens it in the usual browser
#
# The "pages" paths are relative to the herdr app folder if the cache is inside it
# (what image() wants); the mod passes a cache that is already inside.
# Windows app in WSL mode: the cache arrives as a Windows path (appHome() stays on C:\…);
# here it is translated to /mnt/c/… for writing, and the "pages" paths come back as C:/… so
# the mod can relate them to appHome(). Mods call it by name (my-herdr-render, installed by
# scripts/link.sh), because Windows links under mods/ are not followed from the distro.
set -u
MAX_PAGES=${MY_VIEWER_MAX_PAGES:-40}
DPI=${MY_VIEWER_DPI:-110}

# Escapes for a JSON string: \ and ", and every control character (tab, newline, etc.).
json_str() {
  printf '%s' "$1" | awk 'BEGIN { ORS = "" }
    { gsub(/\\/, "\\\\"); gsub(/"/, "\\\""); for (c = 1; c < 32; c++) if (c != 10) gsub(sprintf("%c", c), sprintf("\\u%04x", c))
      if (NR > 1) printf "\\n"; printf "%s", $0 }'
}
# Hash of the cache key (sha256; fallback: shasum, and cksum as a last resort).
hash_str() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum | cut -c1-32
  elif command -v shasum >/dev/null 2>&1; then shasum -a 256 | cut -c1-32
  else cksum | cut -d' ' -f1; fi
}
# Expiry: deletes from the cache what is older than CACHE_DAYS days. Only inside a folder named
# my-viewer-cache, with an absolute path; never with an empty path, the root or the home.
CACHE_DAYS=${MY_VIEWER_CACHE_DAYS:-30}
prune_cache() {
  d=${1%/}
  case "$d" in ''|/|"${HOME:-/}"|"${HOME:-/}/") return 0;; /*/my-viewer-cache) ;; *) return 0;; esac
  [ -d "$d" ] || return 0
  # Old files (except soffice's lock and profile) and leftovers of interrupted conversions.
  find "$d" -mindepth 1 -maxdepth 1 -type f -mtime +"$CACHE_DAYS" ! -name soffice.lock -delete 2>/dev/null
  find "$d" -mindepth 1 -maxdepth 1 -type d \( -name '*.tmp' -o -name '*.pages' \) -mtime +1 -exec rm -rf {} + 2>/dev/null
  return 0
}
# Native Windows (Git Bash): paths and programs go through cygpath instead of wslpath.
NATIVE=0; [ -n "${MSYSTEM:-}" ] && command -v cygpath >/dev/null 2>&1 && NATIVE=1
# winget's Poppler adds its folder to the user PATH, which programs opened before the install
# (herdr) do not see until they restart: look for it there too.
if [ "$NATIVE" = 1 ] && ! command -v pdfinfo >/dev/null 2>&1; then
  for b in "${LOCALAPPDATA:-}"/Microsoft/WinGet/Packages/oschwartz10612.Poppler_*/poppler-*/Library/bin; do
    [ -x "$b/pdfinfo.exe" ] && { PATH="$(cygpath -u "$b"):$PATH"; break; }
  done
fi
WINCACHE=0
out_path() { # page path for the mod
  if [ "$WINCACHE" = 1 ]; then wslpath -m "$1"; elif [ "$NATIVE" = 1 ]; then cygpath -m "$1"; else printf '%s' "$1"; fi
}
fail() { printf '{"kind":"%s","pages":[],"total":0,"error":"%s"}\n' "$1" "$(json_str "$2")"; exit 0; }

# Chrome: in WSL, the Windows one; on Linux, whichever is installed.
find_chrome() {
  for c in "/mnt/c/Program Files/Google/Chrome/Application/chrome.exe" \
           "/mnt/c/Program Files (x86)/Google/Chrome/Application/chrome.exe" \
           "/c/Program Files/Google/Chrome/Application/chrome.exe" \
           "/c/Program Files (x86)/Google/Chrome/Application/chrome.exe" \
           "/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"; do
    [ -x "$c" ] && { printf '%s' "$c"; return 0; }
  done
  for n in google-chrome google-chrome-stable chromium chromium-browser; do
    command -v "$n" >/dev/null 2>&1 && { command -v "$n"; return 0; }
  done
  return 1
}
is_windows_exe() { case "$1" in /mnt/[a-z]/*) return 0;; esac; return 1; }
# A path the program understands: Windows (UNC) if it is a Windows .exe under WSL; C:/… on native Windows.
for_prog() {
  if is_windows_exe "$1" && command -v wslpath >/dev/null 2>&1; then wslpath -w "$2"
  elif [ "$NATIVE" = 1 ]; then cygpath -m "$2"
  else printf '%s' "$2"; fi
}
url_esc() { sed 's/%/%25/g; s/ /%20/g; s/#/%23/g; s/?/%3F/g; s/&/%26/g'; } # just enough so file:// does not break (and & never goes through bare)
file_url() { # $1 = local path; prints a file:// URL valid for the browser in use
  if [ -n "${2:-}" ] && is_windows_exe "$2"; then printf 'file:%s' "$(wslpath -w "$1" | tr '\\' '/' | url_esc)"
  elif [ "$NATIVE" = 1 ]; then printf 'file:///%s' "$(cygpath -m "$1" | url_esc)"
  else printf 'file://%s' "$(printf '%s' "$1" | url_esc)"; fi
}

png_size() { # "width height" of a PNG, from its header
  od -An -tu1 -j16 -N8 "$1" | awk '{printf "%d %d", $1*16777216+$2*65536+$3*256+$4, $5*16777216+$6*65536+$7*256+$8}'
}
img_size() { # "width height" of any image; "0 0" if unknown (e.g. SVG)
  case "$1" in *.png|*.PNG) png_size "$1"; return;; esac
  # `file` prints "…, 1000x500, …" (JPEG, WebP) or "…, 100 x 50" (GIF, BMP): the last pair.
  file -b "$1" 2>/dev/null | grep -oE '[0-9]+ ?x ?[0-9]+' | tail -1 | tr -d ' ' | awk -Fx 'NF==2 {printf "%d %d", $1, $2; ok=1} END {if (!ok) printf "0 0"}'
}
# Serializes a section: one LibreOffice at a time (they share a profile) and one
# conversion per file. Without flock (macOS), it goes on without locking.
with_lock() { lock=$1; shift; if command -v flock >/dev/null 2>&1; then flock "$lock" "$@"; else "$@"; fi; }

pdf_pages() { # $1 = pdf, $2 = folder, $3 = prefix, $4 = kind
  total=$(pdfinfo "$1" 2>/dev/null | awk '/^Pages:/ {print $2}')
  [ -n "$total" ] || fail "$4" "Could not read the PDF."
  last=$total; [ "$last" -gt "$MAX_PAGES" ] && last=$MAX_PAGES
  # Pages go to a temporary folder and, when done, are moved and the ".done" mark is set:
  # an interrupted conversion never leaves partial pages that look like the whole document.
  if [ ! -e "$2/$3.done" ]; then
    pt="$2/$3.$$.pages"; rm -rf "$pt"; mkdir -p "$pt"
    if ! with_lock "$2/$3.lock" pdftoppm -r "$DPI" -png -f 1 -l "$last" "$1" "$pt/$3" 2>/dev/null; then
      rm -rf "$pt"; fail "$4" "pdftoppm failed to convert the PDF."
    fi
    rm -f "$2/$3"-*.png
    mv "$pt"/*.png "$2"/ 2>/dev/null; rm -rf "$pt"
    ls "$2/$3"-*.png >/dev/null 2>&1 || fail "$4" "pdftoppm produced no pages."
    : > "$2/$3.done"
  fi
  touch "$2/$3.done" 2>/dev/null   # recently used: does not expire
  printf '{"kind":"%s","total":%s,"pages":[' "$4" "$total"
  sep=""
  # Glob (not `ls`): paths with spaces. pdftoppm pads with zeros, so the order is the page order.
  for p in "$2/$3"-*.png; do
    [ -e "$p" ] || continue
    touch "$p" 2>/dev/null; set -- $(png_size "$p") ; printf '%s{"path":"%s","w":%s,"h":%s}' "$sep" "$(json_str "$(out_path "$p")")" "$1" "$2"; sep=","
  done
  printf ']}\n'
}

render() {
  src=$1; cache=$2
  case "$cache" in
    [A-Za-z]:[\\/]*) # Windows path (appHome() in WSL mode, or native Windows)
      if [ "$NATIVE" = 1 ]; then cache=$(cygpath -u "$cache") || fail "?" "Could not translate the cache folder."; else
      command -v wslpath >/dev/null 2>&1 || fail "?" "Cache folder is a Windows path and wslpath is missing."
      cache=$(wslpath -u "$(printf '%s' "$cache" | tr '\\' /)") || fail "?" "Could not translate the cache folder."
      WINCACHE=1; fi ;;
  esac
  case "$src" in [A-Za-z]:[\\/]*) [ "$NATIVE" = 1 ] && src=$(cygpath -u "$src") ;; esac
  [ -r "$src" ] || fail "?" "File not found or not readable."
  mkdir -p "$cache"
  prune_cache "$cache"
  # Key from path + mtime + size: if the file changes, it is converted again.
  key=$(printf '%s %s' "$src" "$(stat -c '%Y %s' "$src" 2>/dev/null || stat -f '%m %z' "$src")" | hash_str)
  ext=$(printf '%s' "${src##*.}" | tr 'A-Z' 'a-z')
  case "$ext" in
    pdf) pdf_pages "$src" "$cache" "$key" pdf ;;
    png|jpg|jpeg|gif|webp|bmp|svg)
      out="$cache/$key.$ext"
      if [ ! -e "$out" ]; then cp "$src" "$out.$$.tmp" && mv "$out.$$.tmp" "$out" || { rm -f "$out.$$.tmp"; fail image "Could not copy the image."; }; fi
      touch "$out" 2>/dev/null
      set -- $(img_size "$out")
      printf '{"kind":"image","total":1,"pages":[{"path":"%s","w":%s,"h":%s}]}\n' "$(json_str "$(out_path "$out")")" "$1" "$2" ;;
    docx|doc|odt|rtf|pptx|ppt|odp|xlsx|xls|ods)
      soffice=$(command -v soffice || command -v libreoffice || true)
      [ -n "$soffice" ] || { [ -x "/c/Program Files/LibreOffice/program/soffice.exe" ] && soffice="/c/Program Files/LibreOffice/program/soffice.exe"; }
      [ -n "$soffice" ] || fail office "LibreOffice is needed to show .$ext. Install it with: sudo apt install -y libreoffice-writer-nogui libreoffice-calc-nogui libreoffice-impress-nogui"
      pdf="$cache/$key.pdf"
      if [ ! -e "$pdf" ]; then
        tmp="$cache/$key.$$.tmp"; mkdir -p "$tmp"
        # Own profile (does not clash with an open LibreOffice) and one soffice at a time:
        # two conversions with the same profile fail.
        if [ "$NATIVE" = 1 ]; then prof="file:///$(cygpath -m "$cache/lo-profile" | url_esc)"; else prof="file://$(printf '%s' "$cache/lo-profile" | url_esc)"; fi
        with_lock "$cache/soffice.lock" "$soffice" -env:UserInstallation="$prof" \
          --headless --convert-to pdf --outdir "$(for_prog "$soffice" "$tmp")" "$(for_prog "$soffice" "$src")" >/dev/null 2>&1
        [ -e "$pdf" ] || mv "$tmp"/*.pdf "$pdf" 2>/dev/null; rm -rf "$tmp"
        [ -e "$pdf" ] || fail office "LibreOffice could not convert the document."
      fi
      touch "$pdf" 2>/dev/null; pdf_pages "$pdf" "$cache" "$key" office ;;
    html|htm)
      chrome=$(find_chrome) || fail html "Chrome not found to render the HTML."
      pdf="$cache/$key.pdf"
      if [ ! -e "$pdf" ]; then
        tpdf="$cache/$key.$$.part.pdf"; rm -f "$tpdf"
        timeout 60 "$chrome" --headless=new --disable-gpu --no-pdf-header-footer \
          --print-to-pdf="$(for_prog "$chrome" "$tpdf")" "$(file_url "$src" "$chrome")" >/dev/null 2>&1
        rc=$?
        # Timed out (124) or no valid PDF: nothing goes to the cache.
        if [ "$rc" = 124 ] || [ ! -s "$tpdf" ] || ! pdfinfo "$tpdf" >/dev/null 2>&1; then rm -f "$tpdf"; fail html "Chrome could not render the HTML."; fi
        mv "$tpdf" "$pdf"
      fi
      touch "$pdf" 2>/dev/null; pdf_pages "$pdf" "$cache" "$key" html ;;
    *) fail "$ext" "Can't show .$ext files." ;;
  esac
}

open_ext() { # opens in the usual browser / program
  target=$1
  case "$target" in
    http://*|https://*|file://*) url=$target ;;
    *://*|*:*//*) echo '{"ok":false,"error":"only http, https and file links are opened"}'; return ;;
    /*) url="" ;;
    *) echo '{"ok":false,"error":"not a link or an absolute path"}'; return ;;
  esac
  if grep -qi microsoft /proc/version 2>/dev/null; then
    # WSL: Windows' Chrome/viewer. NEVER through cmd.exe: it would treat & | ^ < > as commands
    # ("https://x/?a=1&ver" ran `ver`). rundll32 hands the URL as is to the associated
    # program, with no command interpreter.
    [ -n "$url" ] || url=$(file_url "$target" "/mnt/c/x.exe")
    rundll32.exe url.dll,FileProtocolHandler "$url" >/dev/null 2>&1 && echo '{"ok":true}' || echo '{"ok":false}'
  elif [ -n "${MSYSTEM:-}" ] && command -v rundll32.exe >/dev/null 2>&1; then
    # Native Windows (Git Bash): the same rundll32 as in WSL, never cmd.exe.
    [ -n "$url" ] || url=$(cygpath -w "$target")
    rundll32.exe url.dll,FileProtocolHandler "$url" >/dev/null 2>&1 && echo '{"ok":true}' || echo '{"ok":false}'
  elif command -v xdg-open >/dev/null 2>&1; then
    xdg-open "${url:-$target}" >/dev/null 2>&1 & echo '{"ok":true}'
  elif command -v open >/dev/null 2>&1; then
    open "${url:-$target}" && echo '{"ok":true}'
  else
    echo '{"ok":false}'
  fi
}

usage() {
  echo "usage: my-herdr-render render <file> <cache-folder>   (one image per page of the document, and their list in JSON)"
  echo "       my-herdr-render open <file-or-url>             (in your usual browser)"
}
case "${1:-}" in
  render) render "$2" "$3" ;;
  open) open_ext "$2" ;;
  -h|--help) usage ;;
  *) usage >&2; exit 2 ;;
esac
