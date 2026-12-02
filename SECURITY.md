# Security policy

Marketplace Repository Sync is registration-only. It does not install or execute third-party extensions, remove native catalogue entries, or modify native store storage directly. Third-party repositories remain untrusted. Do not equate catalogue eligibility with a security audit.

Report suspected vulnerabilities privately through GitHub's private vulnerability reporting if enabled; otherwise contact the maintainer through GitHub without posting secrets or exploit details publicly. Include affected version, sanitized reproduction, expected behavior and impact. Never include HA tokens, GitHub tokens, user IDs, private repository names or household data.

Until controlled runtime validation is complete, releases are for supervised evaluation. Incompatible backend capabilities remain blocked for registration; new version numbers alone do not block. Use a public-read GitHub token only if necessary, never a broad-access token. Back up HA before installation and keep automatic registration disabled until preview has been reviewed.

Use version 1.1.1 or later for controlled validation. Security hardening includes complete safety-feed checks, a journal-backed authorization guard, strict credential destinations and bounded storage. Do not delete the journal or consent files to recover from an error. If disk writes fail, disable synchronization and repair storage before reauthorizing. No live penetration test or guarantee of absence of vulnerabilities is claimed.
