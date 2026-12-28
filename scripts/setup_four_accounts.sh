#!/bin/sh
# One-time owner-run provisioning of the four non-admin macOS accounts (ADR 0012).
#
# Purpose:
#   Creates the four standard (non-admin) local macOS accounts with 0700 home directories
#   (agenthost, agentguard, agentrelay, agentmodel) idempotently without resetting passwords.
#
# Usage Examples:
#   sudo sh scripts/setup_four_accounts.sh
#
# Key Input Dependencies:
#   - macOS administrative privileges (sudo)
#   - Standard macOS tools: dscl, sysadminctl, createhomedir, dsmemberutil, dseditgroup
#
# Key Functions:
#   (Top-level POSIX shell loop; no helper functions.)
set -eu

if [ "$(id -u)" -ne 0 ]; then
  echo "ERROR: Run with sudo: sudo sh scripts/setup_four_accounts.sh" >&2
  exit 1
fi

for acct in agenthost agentguard agentrelay agentmodel; do
  if dscl . -read "/Users/$acct" UniqueID >/dev/null 2>&1; then
    echo "EXISTS: $acct (skipped)"
  else
    echo "Creating standard non-admin account: $acct"
    sysadminctl -addUser "$acct" -fullName "Secure Agent Host ($acct)" -home "/Users/$acct" -shell /bin/zsh
    createhomedir -c -u "$acct" >/dev/null 2>&1 || true
    chmod 700 "/Users/$acct" 2>/dev/null || true
  fi
  if dsmemberutil checkmembership -U "$acct" -G admin | grep -q "is a member"; then
    echo "WARNING: $acct is in admin group — removing from admin" >&2
    dseditgroup -o edit -d "$acct" -t user admin
  fi
done

echo "Four-account ADR 0012 provisioning check complete."
