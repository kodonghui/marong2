#!/bin/sh
set -eu
python -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-discord.txt
(cd tools/discord_voice && npm ci)
(cd apps/android && npm ci && npm run sync)
