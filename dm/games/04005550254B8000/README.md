# FATAL FRAME II: Crimson Butterfly REMAKE (`04005550254B8000`)

## Status

Provisional Switch 2 profile for 1.04.00 (`v524288`), SDK 20.5.14 (Ounce). The game uses Koei Tecmo's Katana Engine / KTGL, DLSS, NintendoSDK_movie and NVN2. See the [build IDs and memory settings](game.tsv) and the [upstream game note](https://github.com/seedds/nxnative/blob/98e313f7f5f96d93bdb5b520d7d31c55c6fe496f/dm/games/04005550254B8000/README.md).

## Preparation

The [manifest](pso_manifest.tsv) lists 360 upstream pipeline keys. Prepare must generate Android shaders from the matching dump. The [selection](shader_seen.tsv) covers only shaders seen upstream.

## Open on Android

Check module rewriting, graphics initialization and the first playable scene on system and Turnip drivers. Gameplay has yet to be verified here.
