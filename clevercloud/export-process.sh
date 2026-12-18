#!/bin/sh
# Répertoire dédié aux seules commandes d'export ; environnement des imports inchangé.
set -eu
umask 077
: "${EXPORT_TEMP_ROOT:=/tmp/equinoxe-export-tmp}"
mkdir -p "$EXPORT_TEMP_ROOT"
if [ ! -d "$EXPORT_TEMP_ROOT" ] || [ ! -w "$EXPORT_TEMP_ROOT" ] || [ ! -x "$EXPORT_TEMP_ROOT" ]; then
    echo "Répertoire temporaire export inaccessible" >&2
    exit 1
fi
export EXPORT_TEMP_ROOT
export FILE_UPLOAD_TEMP_DIR="$EXPORT_TEMP_ROOT"
export TMPDIR="$EXPORT_TEMP_ROOT"
exec uv run --frozen --no-dev python app-suivi-reconciliation/manage.py "$@"
