# Platform matrix

| Target | Candidate scope |
|---|---|
| Linux x86-64, glibc, CPython 3.11.16 | Build and isolated base-wheel checks. Venue extras and native SDKs need separately locked product qualification. |
| Other Linux architectures, musl, other Python versions | Not qualified; do not infer compatibility from the wheel tag. |
| macOS, Windows | Not qualified. POSIX socketpair, filesystem and process semantics are required by some paths. |

`py3-none-any` describes the wheel container only. A production service, systemd/cgroups, recovery after reboot and installed frontend ownership require independent installer evidence. No live venue testing is part of this candidate.
