# Password denylist (A-6)

SCREED rejects passwords found on an offline list of common and breached passwords. This applies at registration, password reset and password change. The check runs locally. It makes no external API call and sends nothing derived from the password anywhere.

## What ships

- **File:** `apps/api/src/screed_api/auth/data/common-passwords.txt.gz`. It is gzip-compressed UTF-8 with one entry per line and is about 149 KB.
- **Contents:** 46,862 unique entries. Each entry is stripped and case-folded, between 8 and 128 characters long, and printable.
- **Matching:** the candidate password is stripped and case-folded, then checked for exact membership in an in-memory `frozenset`, loaded once per process.
- **Rejection:** HTTP 422 with `code: invalid_input` and the generic message "this password is too common or has appeared in a data breach; choose another".
- **Privacy:** the password is never logged, persisted or echoed. Argon2id hashing and the minimum length of 12 (`AUTH_PASSWORD_MIN_LENGTH`) are unchanged.

## Provenance and licence

The list was built on 2026-12-20 from two files in [SecLists](https://github.com/danielmiessler/SecLists) (MIT licence, © 2018 Daniel Miessler):

| Source file | SHA-256 at build time |
|---|---|
| `Passwords/Common-Credentials/100k-most-used-passwords-NCSC.txt` (the UK NCSC's top 100k passwords from Have I Been Pwned breach data) | `c2e5696882c603b76bb67a47ee970897e5a76fc4c3f5547abe3d0ca340c576e0` |
| `Passwords/Common-Credentials/10k-most-common.txt` | `68782d6a4a19a4768d5f15dd66bd534e7a33055cc755411e33f16d18c50fdcce` |

Only passwords are included. The files contain no usernames, emails or other personal data. Entries shorter than 8 characters are dropped because the configurable minimum length can never be below 8, so they could never be accepted anyway.

## Updating

1. Download the source files from SecLists, record their SHA-256, and check the licence is unchanged.
2. Rebuild deterministically. The gzip `mtime=0` setting keeps the output reproducible:
   ```python
   import gzip
   s = set()
   for f in SOURCES:
       for line in open(f, encoding="utf-8", errors="ignore"):
           w = line.strip().casefold()
           if 8 <= len(w) <= 128 and w.isprintable():
               s.add(w)
   with gzip.GzipFile("common-passwords.txt.gz", "wb", mtime=0) as g:
       g.write(("\n".join(sorted(s)) + "\n").encode())
   ```
3. Update the counts and hashes in this file, run `tests/test_password_denylist_unit.py` and the full API suite, and open a PR.

Existing accounts are not affected by an update. The new list only applies the next time a password is set.

## Limitations

- **Coverage.** A static list cannot catch passwords breached after it was built, or uncommon passwords from breaches it does not cover. A k-anonymity lookup against Have I Been Pwned would cover more, but it is an external call and is not used.
- **Matching rules.** Matching is exact after case-folding and stripping. Simple variations such as a suffix digit or leetspeak may get through if they are not listed themselves.
- **Length.** With the minimum length of 12, only about 1,300 entries are long enough to ever match. The list mainly protects against long, well-known patterns such as keyboard walks and digit runs. Length remains the main defence.
- **Existing passwords.** Passwords set before this control are not re-checked.
