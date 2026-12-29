#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dev-flow-kit Python CLI 入口。"""
import sys

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace", newline="\n")
    except Exception:
        pass

from flowlib.commands import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
