#!/usr/bin/env bash
# Fail if a credential-like literal is committed. Variable names in .env.example are fine.
set -euo pipefail
cd "$(dirname "$0")/.."

PATTERN='(sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|gho_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----|(api[_-]?key|token|password|secret)[[:space:]]*[:=][[:space:]]*[^[:space:]#]{16,})'

if grep -rInE --exclude-dir=.git --exclude-dir=.venv --exclude-dir=__pycache__ \
	--exclude='*.jsonl' --exclude='.env.example' "$PATTERN" .; then
	echo "secret-scan: potential credential found" >&2
	exit 1
fi
echo "secret-scan: clean"
