#!/bin/zsh -l
cd "${0:A:h}" || exit 1
(sleep 1; open "http://127.0.0.1:4517") &
exec python3 toolbox/server.py
