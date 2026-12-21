# Operational security and secret handling rules

Apply this file when handling credentials, local secret stores, file sharing,
encrypted communications, control-plane hosts, or session traces and logs.
Publication limits for infrastructure identifiers and sandbox rules remain in
[core rules](core.md#security).

## Zero raw secret exposure

- Never read, print, echo, log, hash, or paste any secret value, token, API key,
  cookie, mnemonic, session credential JSON, or private key — not even partial
  prefixes, suffixes, lengths, or value hashes — into stdout, stderr, chat,
  prompts, logs, reports, issues, pull requests, commit messages, or Git.
- Never run `cat`, `head`, `tail`, `awk`, `sed`, `grep`, or file-read tools on
  `.env*` secret files, credential JSONs, private keys, or keychain dumps with
  value flags.
- Inspect secret stores strictly with metadata-only parsers that emit variable
  names, non-empty booleans, paths, octal modes, timestamps, Git-ignore status,
  and keychain service labels only.
- On accidental exposure, stop immediately, never repeat the value, record only
  the variable name, surface, line or revision, and timestamp, and queue the
  credential for rotation after explicit operator confirmation
  ([operator asset rules](operator-assets.md#protected-operator-assets)).

## Secret storage and discovery

- Before asking the operator for a credential, check the machine-local
  metadata-only secret manifest (when configured) so existing keys are reused
  rather than requested twice.
- Store owner-only secret files at mode `0600` (private keys `0400` or `0600`)
  inside mode `0700` directories, outside Git repositories whenever tools
  allow; follow [core rules](core.md#security) for repository `.env.local`
  exclusions.
- Never copy secret files, session credentials, or OAuth tokens into handoff
  folders, worktrees, debug directories, container build contexts, archives, or
  support bundles.
- Pass secrets to child processes in memory (environment injection or local
  credential sockets), never on command-line flags.
- Do not repeat the same variable assignment twice in one env file. Keep only
  empty or clearly synthetic templates (such as `.env.example`) tracked in Git.

## Self-hosted file sharing and encrypted communications

- Use a private-by-default, end-to-end encrypted self-hosted service for internal
  reports, logs, datasets, bundles, and deliverables. Gate each share with an
  explicit password, one-time code, or passkey; set an expiration TTL and cap
  downloads for sensitive drops.
- Obtain an explicit operator decision before sensitive-data egress other than
  credentials, as required by [core rules](core.md#security). When a gated
  self-hosted link is available, do not upload internal artifacts or logs to
  third-party drives, public links, pastebins, or chat attachments unless that
  decision explicitly permits the channel.
- Send raw credentials or recovery material only through verified end-to-end
  encrypted channels (such as Signal, verified Matrix E2EE, or encrypted blobs
  on the self-hosted file service with decryption material sent on a separate
  channel), or verified end-to-end encrypted email for external parties. Never send raw secrets via
  plaintext email, SMS, chat rooms, issue trackers, or model prompts.

## Control-host and node baseline

- Configure control-class hosts as default-deny inbound with zero wildcard
  (`0.0.0.0/0` or `[::]/0`) allow rules on SSH, mTLS, dashboard/API, webhook,
  or tunnel ports; mirror host firewall rules at the provider edge when
  available.
- Restrict webhook ports strictly to official sender CIDRs and enrolled hosts.
  Arm a rollback dead-man's-switch timer before changing live firewall rules and
  verify both authorized access and external drop probes before disarming.
- Require key-only SSH (`PermitRootLogin no`, `PasswordAuthentication no`,
  `AllowAgentForwarding no`, `X11Forwarding no`, minimal server banner).
- Keep control-plane hosts free of application workloads, build runners, and
  untrusted code. Avoid placing third-party TLS proxies in front of
  control-plane infrastructure unless explicitly approved.

## Automated secret, infrastructure, and trace scanning

- Private audit or incident reports tracked in a private repository solely for private historical consumption (for example under `docs/reports/` or `audits/`) are exempt from the infrastructure-document publication limit; public repositories have no report-path exemption, and commit messages remain checked even when a private report file is staged.
- Exempt RFC 5737 documentation (`192.0.2.0/24`, `198.51.100.0/24`, `203.0.113.0/24`), RFC 1918 private, loopback, link-local, RFC 6598 shared, unspecified, and multicast/reserved (`224.0.0.0/4`, `240.0.0.0/4`) IPv4 ranges pass the IPv4 scan automatically; synthetic examples matching a provider-hostname or configured pattern need the line-scoped `infra-leak-guard: allow` marker (never for real infrastructure identifiers).
- In every public and private repository, scan tracked or staged files with `python3 -B <house-rules>/scripts/check_public_infra_leaks.py --repo .` in CI or `--git-staged` in pre-commit (from the target project checkout, substituting your installed House Rules path); pass repeatable `--exclude-prefix <dir/>` strictly in private repositories for qualifying private historical report paths (for example `docs/reports/` or `audits/`), and never pass `--exclude-prefix` in a public repository.
- Before publishing from a public or private repository, scan exact outgoing PR titles/bodies, issue text, and comments with `python3 -B <house-rules>/scripts/check_public_infra_leaks.py --stdin`, and commit messages with `--commit-msg <file>`, supplying deployment-specific patterns via `--extra-patterns` or `INFRA_LEAK_EXTRA_PATTERNS`. Note built-in scanning covers IPv4 addresses and known provider hostnames only (avoid public IPv6 host addresses manually), and `.github/workflows/checks.yml` runs tracked-file CI checks only, not outgoing text/commit scans.
- Run `python3 -B <house-rules>/scripts/scan_secret_leaks.py --git-staged`
  from the target project checkout in pre-commit hooks, substituting your
  configured House Rules checkout path for `<house-rules>`.
- Before uploading artifacts or sharing bundles, scan the exact unpacked
  publication inputs with `--tree .`
  or `--files`. The scanner excludes build/cache directories, template env
  filenames, and binary/media suffixes. Explicit archive inputs are rejected
  with exit code `2`; unpack and scan their contents.
- Periodically run `python3 -B <house-rules>/scripts/scan_secret_leaks.py --traces <paths> --state <owner-only-state-file>`
  over local agent transcripts and logs. For example, keep `~/.local/state/secret-scan/state.json` inside a mode `0700` directory.
- Keep scan alerts strictly focused on real secrets (private key blocks,
  recognized provider token formats, high-entropy auth headers, and
  non-placeholder credential assignments). Never alert on `.env.example`,
  `.default.env`, dev defaults, or well-known local test URIs.
- Treat trace-scanning output as redacted evidence (`<source>:<line> [<rule>]`
  only). Quarantine confirmed hits in `0700` storage. Immediately before
  rotating or revoking a credential, state the exact asset and effect and
  obtain explicit confirmation for that action
  ([operator asset rules](operator-assets.md#protected-operator-assets)). Complete and confirm
  rotation or revocation before deleting raw records. Delete only with separate
  explicit approval that identifies the exact target records.

## Quick audit checklist

- Metadata-only inspection used; manifest checked before asking for any key.
- Secret files `0600` inside `0700` dirs; ignored and untracked in Git; no
  secret copies in handoff/worktree/debug directories or build contexts.
- `check_public_infra_leaks.py` and `scan_secret_leaks.py` exit `0` on staged
  diffs, commit messages, outgoing PR/issue text, and exact unpacked publication inputs.
- Control hosts default-deny with zero wildcard allow rules and hardened SSH.
- Verify the default gated self-hosted sharing channel, or honor an explicit
  operator decision for another channel permitted by [core rules](core.md#security).
  Secrets cross end-to-end encrypted channels only.
- Agent traces kept `0700`/`0600` locally and scanned with crash-safe offsets.
