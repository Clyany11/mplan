#!/usr/bin/env python3
"""Wrapper: 调用 domino.contrastive.train.main()"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from domino.contrastive.train import main

if __name__ == "__main__":
    main()
