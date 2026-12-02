#!/usr/bin/env bash
# Start KODEX IDE. Optional argument: a project folder to open.
cd "$(dirname "$0")" && exec python3 -m kodex_ide "$@"
