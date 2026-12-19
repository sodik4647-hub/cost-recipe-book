#!/bin/sh
# Run this local workbook from anywhere without installing or opening anything.
set -eu

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
python=${COST_RECIPE_PYTHON:-python3}
if ! command -v "$python" >/dev/null 2>&1; then
    printf '%s\n' 'Cost Recipe Book: Python 3 is required. Set COST_RECIPE_PYTHON to its executable.' >&2
    exit 127
fi

case "${1:-}" in
    --help|-h|inspect-backup|restore-backup)
        exec "$python" -B "$here/server.py" "$@"
        ;;
esac
for argument do
    case "$argument" in
        --db|--db=*)
            exec "$python" -B "$here/server.py" --port 0 "$@"
            ;;
    esac
done

umask 077
if [ "$(uname -s)" = Darwin ]; then
    books="$HOME/Library/Application Support/Cost Recipe Book"
else
    books="${XDG_DATA_HOME:-$HOME/.local/share}/cost-recipe-book"
fi
mkdir -p "$books"
exec "$python" -B "$here/server.py" --db "$books/workspace.json" --port 0 "$@"
