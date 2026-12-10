# Release authority and build inputs (maintainers)

`public_inputs.py` and `public-catalog.json` here are the sources. Export these two files, `public_lifecycle.py` and `release_web.py` byte-for-byte to each product's `installer/` before reviewing its commit. Compare both files with `cmp`; they are bootstrap code/data, not additions to the installed TradeCore wheel. `test_public_inputs.py` is the offline contract test (`python3.11 -IB test_public_inputs.py -v`). Ordinary operators run the product wrappers, not this module.

## Publication contract — not an announcement of available assets

After separate owner/contributor, rights, notices and public-history approval:

1. Enable immutable GitHub Releases on the owner repositories `amiroo2021/tradecore`, `amiroo2021/kam` and `amiroo2021/unitrade`. Ensure the actual public product clone has the reviewed bootstrap on its ordinary default branch, without rewriting earlier public history. A branch alone is **not** release approval. If a non-destructive integration changes a product commit, review that exact public candidate and its tree again before tagging it.
2. For the proposed immutable TradeCore release `v0.1.0a5`, attach **only** the reviewed `tradecore-0.1.0a5-py3-none-any.whl` with SHA-256 `a2547195781ce8faaffd1f97111212a5b3f1fc8ecbe52ebeb03a07d503d60340`. Wheel provenance is source commit `5664d80903fb00ad33710ea8cc16b8ce28dfdf25`, not a new build from the docs/bootstrap commit. Finish all draft assets before publishing. If that asset is not approved, do not publish; the ordinary installer cannot substitute a different wheel.
3. For **each product separately**, prepare the initial release `v0.1.0a5` on its final reviewed commit. Attach one `release-target.json` asset in the draft, with the following literal keys and values (replace the two angle-bracket placeholders; revision is exactly 40 lowercase hex):

   ```json
   {"product":"<kam or unitrade>","tag":"v0.1.0a5","target":"linux-x86_64-cp311-release-v1","revision":"<reviewed full product commit>","tradecore_sha256":"a2547195781ce8faaffd1f97111212a5b3f1fc8ecbe52ebeb03a07d503d60340"}
   ```

   Publish only after approval; confirm GitHub reports the release immutable, its tag resolves to that commit, and its asset state is `uploaded` with a SHA-256 digest. Do not move an earlier tag. The compatible channel sorts `v0.1.0aN` numerically (`N >= 5`); use the same target ID only for the same product runtime/custody ABI and core pin. A new incompatible family needs a new explicit channel. A mutable release, stray tag, local branch/HEAD, incomplete asset, digest mismatch or non-HTTPS source is not a fallback. When offline, use the separately authorized advanced path rather than bypassing release identity.

This trusts the owner account's publication decisions and GitHub's authenticated HTTPS API and immutable release contract, not a detached offline signing key. The signed-in browser, a token, `gh`, a configurable mirror and a resolved `origin` are not installer inputs. The bootstrap itself must come from the trusted named product repository. Clone/checkout uses only the exact selected commit. No project assets were published as part of preparing these files.

## Dependency sources

The product and isolated Apex worker retain separate filename/hash locks. `public-catalog.json` maps the exact names to observed upstream HTTPS archives; registry wheels (including pip) are used unchanged. Three worker sdists (atomicwrites, mpmath, parsimonious) instead have distinct source and resulting wheel digests. Build only inside a fresh, no-network bubblewrap sandbox, using the pinned Astral python-build-standalone CPython 3.11.16 archive, setuptools 83.0.0, wheel 0.46.3, packaging 26.0 and `SOURCE_DATE_EPOCH=1700000000`; the build interpreter is temporary, not the installed product interpreter. Requires `/usr/bin/bwrap` with working mount/user/network namespaces, in addition to the product's supported Debian 12 x86-64 system Python 3.11, systemd, CA certificates and Git. The supported host's system loader/libraries, kernel, bubblewrap and CA trust are prerequisites, not rebuilt by the installer.

The gateway input is the hash-pinned upstream GitHub source archive for NousResearch/hermes-agent commit `522e121e90a08d0705343c32665d4b9a7a2c07b3`. The pinned build interpreter makes the measured layout from the product lock's regular members, checking each SHA-256 and the final compressed archive; it does not import gateway code or build a generic Hermes wheel. An upstream archive regenerated with different bytes fails, even if its name did not change. The first-party wheel, source archives, build tools, derived wheels and gateway are checked before `./release` assembles its exact wheelhouse. The public cache is created in private scratch space and never merged with a previous attempt.

No wheelhouse, third-party SDK, packaged native signer, credentials or private gateway bundle should be uploaded as a release asset. Upstream availability and metadata are not rights grants; if a required input disappears or lacks authorization, stop rather than inventing a mirror or using latest.
