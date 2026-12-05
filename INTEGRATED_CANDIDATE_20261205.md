# Bounded Rev38 integration candidate — 2026-12-05

This is an unpublished candidate, not v1.0 or a new update manifest.

- Base official Rev38: da6f6e1faa99c9f2f3c6619862b0f1fc748e731a.
- H02 PR48: 787c30911ca59ae7ee3673d8ab9c5ae84bcf382b; hosted Windows DPAPI GUI recovery PASS 47504481903 / 145625588037. Fixture transport only.
- H06 PR49: 4acde0ac202c174d41dcea547a12b96c7d0c2df4; 47505671583 Windows 145629265145 actual Tk fixture PASS; Ubuntu 145629265272 actual Docker PASS. Windows Linux engine NOT_VERIFIED (unavailable).
- Dot paired offline update: 2cfa3f57242470a7fa328ab34be894ec6291874b; 47121565445 success, independent prior discovery 47120565641. Preserve exact pinned Lab fixtures, no binding migration.
- Integration method: start from H02, replace only two non-overlapping GUI method sections after exact common-base equality checks, reuse H06 test and Dot code/test blobs, combine mandatory workflows. No new engine or widened scope. Run all existing regressions on combined tree; prior per-branch passes do not prove combined pass.
- PR46 RCV/H05/H07/H10 stays independent (different Rev37 base, embedded HLT divergence and fixed baseline packaging). Not silently merged or superseded. Formal release and H12 open. Real GitHub write, real Windows Docker, live AI, actual user-PC acceptance and cross-installation exclusion not established by fixtures. No new grant, market access, or release. Routine user operation 0.
