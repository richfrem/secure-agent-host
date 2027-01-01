#!/bin/bash
# Security check for a Mac. Read-only: it changes nothing and needs no password.
# Results may show weaknesses. Keep them out of GitHub.
#
# Purpose:
#   Checks a Mac's security settings, read-only, and prints a PASS, TO DO or ? line for each one, with the
#   System Settings step that fixes it. It counts the results and exits 0 only when nothing is TO DO and
#   nothing is unknown.
#
# Usage Examples:
#   bash plugins/secure-agent-host/.apm/skills/hardening-mac-hosts/scripts/check_mac.sh
#   bash plugins/secure-agent-host/.apm/skills/hardening-mac-hosts/scripts/check_mac.sh > "$TMPDIR/mac-check.txt"    (keep the report out of the repository)
#   bash plugins/secure-agent-host/.apm/skills/hardening-mac-hosts/scripts/check_mac.sh 9333 9223    (also check these ports are closed)
#
# Key Input Dependencies:
#   - Optional: port numbers that your own programs open and that should be closed now
#   - Mac tools on the PATH: fdesetup, csrutil, spctl, sysadminctl, sw_vers, scutil, id, tr, grep, awk, sed,
#     sort, lsof, netstat, ssh-keygen, head, find, stat, basename
#   - The firewall tool at /usr/libexec/ApplicationFirewall/socketfilterfw
#   - Files it reads, never changes: ~/.ssh and its folders (to test each key's passphrase; the key itself is never shown),
#     ~/.ssh/authorized_keys, and ~/.git-credentials (only whether it exists)
#   - Nothing is installed and no password is asked for
#
# Key Functions:
#   ok() - Prints a PASS line and counts it.
#   bad() - Prints a TO DO line with the fix on the next line, and counts it.
#   skip() - Prints a ? line for a check whose result could not be read, and counts it.
#   has() - Looks for a good or bad pattern in one command's output, then prints PASS, TO DO or ?.
#   closed() - Prints PASS when nothing listens on a port, on any of this Mac's addresses, otherwise TO DO.

for port in "$@"; do
  case "$port" in ''|0|0*|*[!0-9]*) echo "Not a port number: $port"; exit 2;; esac
  [ "$port" -le 65535 ] || { echo "Not a port number: $port"; exit 2; }
done
FW=/usr/libexec/ApplicationFirewall/socketfilterfw
pass=0; fail=0; unknown=0
ok()   { echo "PASS  $1"; pass=$((pass+1)); }
bad()  { echo "TO DO $1"; echo "      -> $2"; fail=$((fail+1)); }
skip() { echo "?     $1 (could not tell)"; unknown=$((unknown+1)); }
# has "output" "good pattern" "bad pattern" "name" "how to fix"
# Check the bad pattern first so partial states (e.g. custom SIP or decrypting FileVault) never false-PASS.
has()  {
  if   echo "$1" | grep -qiE "$3"; then bad "$4" "$5"
  elif echo "$1" | grep -qiE "$2"; then ok "$4"
  else skip "$4"; fi
}
# Every address and port that accepts connections. A service can listen only on the home network, so testing 127.0.0.1 isn't enough.
LISTENING=$(netstat -an -p tcp 2>/dev/null | awk '/LISTEN/ {print $4}')
closed() {
  if [ -z "$LISTENING" ]; then skip "$2"
  elif echo "$LISTENING" | grep -qE "\.$1\$"; then bad "$2" "$3"
  else ok "$2"; fi
}

echo "Checking $(scutil --get ComputerName), macOS $(sw_vers -productVersion)"
echo

echo "-- System"
has "$(fdesetup status 2>&1)" "FileVault is On" "FileVault is Off|Decryption in progress" "Disk encryption (FileVault) on" "System Settings > Privacy & Security > FileVault"
has "$(csrutil status 2>&1)" "status: enabled" "disabled|Custom Configuration" "System protection (SIP) on" "Turn on from Recovery: csrutil enable"
has "$(spctl --status 2>&1)" "assessments enabled" "disabled" "Gatekeeper on" "System Settings > Privacy & Security"
has "$(sysadminctl -screenLock status 2>&1)" "immediate" "seconds|minute|hour|off" "Screen locks immediately" "System Settings > Lock Screen > Require password: Immediately"
groups=$(id -Gn 2>/dev/null)
if [ -z "$groups" ]; then skip "Daily account is not an admin"
elif echo "$groups" | tr ' ' '\n' | grep -qx admin; then bad "Daily account is not an admin" "Make a separate admin account, test it, then make this one standard. Do this last"; else ok "Daily account is not an admin"; fi

echo; echo "-- Network"
has "$($FW --getglobalstate 2>&1)" "enabled" "disabled" "Firewall on" "System Settings > Network > Firewall"
has "$($FW --getstealthmode 2>&1)" "mode is on|enabled" "mode is off|disabled" "Stealth mode on" "Network > Firewall > Options > Enable stealth mode, then OK"
has "$($FW --getallowsigned 2>&1)" "downloaded signed software DISABLED" "downloaded signed software ENABLED" "Downloaded apps must ask before accepting connections" "Network > Firewall > Options > turn off Automatically allow downloaded signed software, then OK"
list=$($FW --listapps 2>/dev/null)
apps=$(echo "$list" | awk '/^ *[0-9]+ *:/ {sub(/^ *[0-9]+ *: */,""); sub(/ +$/,""); app=$0} /\(Allow/ {print app}' | grep -iE '/(node|python[^/]*|ruby|java|ollama|llama-server|splash|nginx|oauth2-proxy|openshell|bun|deno|go|perl|php|nc|socat)$' | sed 's|.*/||' | sort -u | paste -s -d ' ' -)
if ! echo "$list" | grep -q "Total number of apps"; then skip "Script tools can't accept connections"
elif [ -n "$apps" ]; then bad "Script tools can't accept connections" "Firewall > Options, block these unless needed: $apps"; else ok "Script tools can't accept connections"; fi
closed 22   "Remote Login (SSH) off" "General > Sharing > Remote Login"
closed 445  "File Sharing off" "General > Sharing > File Sharing, unless used"
closed 5900 "Screen Sharing off" "General > Sharing > Screen Sharing, unless used"
closed 9222 "Browser remote debugging off" "Chrome: untick it at chrome://inspect/#remote-debugging, then restart Chrome. Otherwise quit the browser started with it"
for port in "$@"; do closed "$port" "Port $port closed" "Quit the program using it: lsof -nP -iTCP:$port -sTCP:LISTEN"; done

echo; echo "-- Passwords and keys"
if [ -e ~/.git-credentials ]; then bad "No plain-text Git passwords" "Move to Keychain, replace the tokens, then delete ~/.git-credentials"; else ok "No plain-text Git passwords"; fi
found=0
[ -d ~/.ssh ] && [ ! -r ~/.ssh ] && { found=1; skip "SSH keys have a passphrase"; }
while IFS= read -r k; do
  if [ -f "$k" ] && [ ! -r "$k" ]; then found=1; skip "SSH file $(basename "$k") is safe"; continue; fi
  { [ -f "$k" ] && head -n 1 "$k" 2>/dev/null | grep -q "PRIVATE KEY"; } || continue
  found=1
  # Tries an empty passphrase. The key itself is never shown. Only a refused passphrase is a pass.
  if answer=$(ssh-keygen -y -P "" -f "$k" 2>&1 >/dev/null </dev/null); then bad "SSH key $(basename "$k") has a passphrase" "ssh-keygen -p -f $k"
  elif echo "$answer" | grep -q "incorrect passphrase"; then ok "SSH key $(basename "$k") has a passphrase"
  elif echo "$answer" | grep -qi "UNPROTECTED PRIVATE KEY\|bad permissions"; then bad "SSH key $(basename "$k") permissions are too open" "chmod 600 $k"
  else skip "SSH key $(basename "$k") has a passphrase"; fi
done <<EOF
$(find ~/.ssh -maxdepth 3 -type f 2>/dev/null)
EOF
[ $found = 0 ] && ok "No SSH private keys to protect"
if [ -d ~/.ssh ] && [ ! -r ~/.ssh ]; then skip "No keys allowed to sign in to this Mac"
elif [ -s ~/.ssh/authorized_keys ] || [ -s ~/.ssh/authorized_keys2 ]; then bad "No keys allowed to sign in to this Mac" "Review ~/.ssh/authorized_keys"; else ok "No keys allowed to sign in to this Mac"; fi
if [ "$(stat -f '%Lp' ~)" = 700 ]; then ok "Home folder private"; else bad "Home folder private" "chmod 700 ~"; fi

echo; echo "-- Programs that other devices can reach (check you know each one)"
lsof -nP -iTCP -sTCP:LISTEN 2>/dev/null | awk 'NR > 1 && $9 !~ /^(127\.|\[::1\]|localhost)/ {n=split($9,a,":"); print "      " $1 "  port " a[n]}' | sort -u
echo "      ControlCe on 5000 and 7000 is AirPlay Receiver. rapportd is Apple's."
echo "      Note: non-root lsof only shows your own programs. For root/other accounts and localhost model servers, run: sudo lsof -nP -iTCP -sTCP:LISTEN"

echo; echo "-- Check these by hand"
cat <<'T'
      [ ] Updates: General > Software Update > automatic, including security files
      [ ] Background Security Improvements: Privacy & Security > automatic
      [ ] AirPlay: General > AirDrop & Handoff > Allow AirPlay Receiver off (or Current User only if used)
      [ ] AirDrop: Contacts Only (or Receiving Off)
      [ ] Accessories: Privacy & Security > Allow accessories to connect: Ask for New Accessories (or Always)
      [ ] Automatic Login: Users & Groups > Automatically log in: Off
      [ ] Find My Mac on (Apple Account > iCloud)
      [ ] App permissions: Full Disk Access, Accessibility, Screen Recording, Input Monitoring
      [ ] Login items: nothing unfamiliar
      [ ] Two-factor sign-in on email and the Apple Account
      [ ] Encrypted backup made (check: tmutil latestbackup)
      [ ] Local model server (if running): listens on 127.0.0.1 only and rejects requests without its API key
      [ ] brew outdated: update what is listed
T
echo; echo "$pass passed, $fail to do, $unknown unknown"
[ $fail = 0 ] && [ $unknown = 0 ]
