#!/usr/bin/env python3
"""Wrapper: 调用 domino.soft_prompt.train.main()"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from domino.soft_prompt.train import main

if __name__ == "__main__":
    main()
