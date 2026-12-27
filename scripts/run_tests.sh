#!/bin/sh
# Choose tests with tick boxes and go through them one at a time.
#
# Purpose:
#   A short command for the owner. It only starts the skill's choose_tests.py, from any folder.
#
# Usage Examples:
#   sh scripts/run_tests.sh
#   sh scripts/run_tests.sh --list
#
# Key Input Dependencies:
#   - plugins/agent-sandbox/.apm/skills/building-secure-agent-environments/scripts/choose_tests.py
#
# Key Functions:
#   None
cd "$(dirname "$0")/.." || exit 1
exec python3 plugins/agent-sandbox/.apm/skills/building-secure-agent-environments/scripts/choose_tests.py "$@"
