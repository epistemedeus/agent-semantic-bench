#!/bin/bash
set -u
mkdir -p /logs/verifier
python3 /tests/test_receive.py
