#!/bin/bash
# Double-click to install (or update) Scripture on this Mac. Safe to run again.
cd "$(dirname "$0")" && bash scripts/install_mac.sh
echo
read -r -p "Press Return to close this window. " _
