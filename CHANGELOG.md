# Changelog

## Unreleased

- A second job, customer messages, on a made-up padel club: it drafts replies from facts the owner approved and
  reports the rest. Code refuses a draft with a figure or link its facts do not hold, a draft on a complaint, a
  refund, an injury or a child, and a reply once the customer has written again, a fact has changed or 23 hours have
  passed. `sovereign-agents demo --business sample-padel-club` runs it with the fake model.
- A sample's `business.json` now needs `jobs`, the jobs that business runs. `run` refuses any other job, and `demo`
  takes the first one when `--job` is not given.
- verifiable-receipts moves to commit f41348e (its Python package 0.3.0), in the package and in the Go verifier the
  tests check receipts with. Its verifiers follow the strict Ed25519 profile of VAOS 2.0 section 7.3: they refuse a
  key or an `R` that is not a canonical encoding of a point of order L, a key of mixed order included, and an `S` of
  L or more. Receipts the kit signs pass it in Python, Go and JavaScript.
- `load_public_pem` and `load_signer` refuse a public key those verifiers refuse, with their reason, and
  `public_key_problem` gives that reason for any PEM public key. A key `new_keys` makes is never refused.
- verifiable-receipts moves to commit 4d9943a, in the package and in the Go verifier. `public_key_problem` now asks
  its `ed25519_public_key_problem` about the key's raw 32 bytes and refuses the key for any reason it gives. Before, it
  ran `verify_ed25519` with a signature that never verifies and accepted the key unless the reason began "public
  key", so a reason worded otherwise would have let a bad key through.
- `load_public_pem` refuses a PEM public key on a curve cryptography does not support, such as secp112r1, with a
  `KeyFileError` ("not an Ed25519 public key"). Before, cryptography's `UnsupportedAlgorithm` escaped.

## 0.1.0

The first release: the kit and its first job, supplier inbox + reorders, on the sample bakery.

- The kit: a ledger of runs, staged changes and receipts; the approval, provenance, cap and expiry gates, checked in
  code; the fence around third-party text; a daily spend cap and a time limit per run; an Ed25519 receipt for every
  applied change, checked with verifiable-receipts.
- The supplier inbox + reorders job: read tools for the inbox, stock levels and suppliers; stage tools for a reorder
  with its reply and for flagging a message; the reorder caps in `jobs/supplier_reorders/caps.py`.
- `sovereign-agents demo` runs the job end to end on the sample with a fake model; the live smoke test runs it with
  Claude.
- Licensed under Apache-2.0.

It installs from this repository, not from PyPI: it depends on verifiable-receipts by commit until that package is
published.
