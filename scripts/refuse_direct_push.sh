#!/bin/sh
# Refuse a push that goes straight to the main branch.
#
# Purpose:
#   Stops an accidental push to main or a deletion of it, so changes go through a pull request. Git runs this before every push.
#   It only covers this copy of the project. It can't stop a merge on GitHub's website.
#
# Usage Examples:
#   ln -s ../../scripts/refuse_direct_push.sh .git/hooks/pre-push    (once in each copy of the project)
#
# Key Input Dependencies:
#   - git, which sends one line for each branch: local name, local commit, remote name, remote commit
#
# Key Functions:
#   None
while read -r _ _ remote _; do
  if [ "$remote" = refs/heads/main ]; then
    echo "Stopped: no direct push to main. Push a branch and open a pull request." >&2
    exit 1
  fi
done
exit 0
