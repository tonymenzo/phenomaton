#!/bin/sh
# A stand-in for podman in the app's tests and its start-page checks. It
# answers the few commands the app runs, from the file `state` beside it
# (absent | stopped | starting | broken | running), and records each call in
# `calls`. A file `local` names an image that is "on this machine", and a file
# `toolkits` holds that image's toolkits label. It runs no containers and no
# virtual machine.
dir=$(dirname "$0")
state=$(cat "$dir/state" 2>/dev/null || echo absent)
echo "$*" >> "$dir/calls"

listing() { # the captured listing of a running machine, with its state set
  sed -e "s/\"Running\": true/\"Running\": $1/" -e "s/\"Starting\": false/\"Starting\": $2/" "$dir/machines.json"
}

case "$1 $2" in
  "info --format")
    [ "$state" = running ] && { echo arm64; exit 0; }
    echo "Cannot connect to Podman. Please verify your connection to the Linux system using \`podman system connection list\`" >&2
    exit 125 ;;
  "machine list")
    case "$state" in
      absent) echo "[]" ;;
      stopped|broken) listing false false ;;
      starting) listing false true ;;
      *) listing true false ;;
    esac ;;
  "machine init")
    echo "Looking up Podman Machine image at quay.io/podman/machine-os:6.2 to create VM"
    echo "Machine init complete"
    echo stopped > "$dir/state" ;;
  "machine start")
    echo "Starting machine \"podman-machine-default\""
    if [ "$state" = broken ]; then echo "Error: vm did not come up" >&2; exit 125; fi
    echo "Machine \"podman-machine-default\" started successfully"
    echo running > "$dir/state" ;;
  "image inspect")
    ref=$(eval "echo \${$#}")
    if [ -f "$dir/local" ] && [ "$(cat "$dir/local")" = "$ref" ]; then
      case "$*" in *org.phenomaton.toolkits*) cat "$dir/toolkits" 2>/dev/null || echo "<no value>"; exit 0 ;; esac
      case "$ref" in */amd64:*) echo amd64 ;; *) echo arm64 ;; esac
      exit 0
    fi
    echo "Error: unable to inspect \"$ref\": failed to find image $ref: image not known" >&2
    exit 125 ;;
  pull\ *)
    ref="$2"
    echo "Trying to pull $ref..." >&2
    case "$ref" in
      */denied:*)
        echo "Error: unable to copy from source docker://$ref: initializing source docker://$ref: Requesting bearer token: received unexpected HTTP status: 403 Forbidden" >&2
        exit 125 ;;
      */slow:*|*/stubborn:*)
        case "$ref" in */stubborn:*) trap '' TERM ;; esac
        echo "Getting image source signatures" >&2
        echo "Copying blob sha256:1111111111111111111111111111111111111111111111111111111111111111" >&2
        echo $$ > "$dir/client"
        sleep 600 &
        echo $! > "$dir/child"
        wait
        exit 1 ;;
    esac
    echo "Getting image source signatures" >&2
    echo "Copying blob sha256:1111111111111111111111111111111111111111111111111111111111111111" >&2
    echo "Copying blob sha256:2222222222222222222222222222222222222222222222222222222222222222" >&2
    echo "Copying config sha256:3333333333333333333333333333333333333333333333333333333333333333" >&2
    echo "Writing manifest to image destination" >&2
    echo "3333333333333333333333333333333333333333333333333333333333333333"
    echo "$ref" > "$dir/local" ;;
  "images --format")
    cat "$dir/images" 2>/dev/null ;;
  rmi\ *)
    [ -f "$dir/hang" ] && { echo $$ > "$dir/client"; sleep 600; }
    ref=$(eval "echo \${$#}")
    if grep -qxF "$ref" "$dir/inuse" 2>/dev/null; then
      echo "Error: image used by 0123456789ab: image is in use by a container: consider listing external containers and force-removing image" >&2
      exit 2
    fi
    awk -F '\t' -v r="$ref" '($1 ":" $2) != r' "$dir/images" > "$dir/images.new"; mv "$dir/images.new" "$dir/images"
    echo "Untagged: $ref" ;;
  *)
    echo "fake podman: not handled: $*" >&2
    exit 125 ;;
esac
