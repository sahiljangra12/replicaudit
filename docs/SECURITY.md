# Security

Submitted code, data, documents and links are treated as hostile.

| Control | How | Tested |
|---|---|---|
| Separate user, process tree, IPC, network | `isolation.py`: `unshare`, `setpriv`, `prlimit` | `tests/test_safety.py` |
| No credentials | empty environment; other processes not visible | yes |
| No privileges | `no_new_privs`, no capabilities, sudo refused | yes |
| No network for submitted code | own network namespace; only package installation has network | yes |
| Limits | 5 minutes, 12 GB memory, 1,024 processes, 2 GB per file | time and file size |
| Refuses to run without isolation | `REPLICAUDIT_REQUIRE_ISOLATION=1` in the workflow | yes |
| Archives | path checks, 6 GB and 50,000 files at most, links removed | yes |
| Links | http(s) to public addresses only, also after redirects | yes |
| Uploads | readable only with this repository's workflow identity on `main`; fixed after sending | `tests/test_intake_api.py` |
| Between jobs | one-time RSA key, AES-256, HMAC | `tests.yml`, two real machines |
| Secrets in results | known key formats removed before saving | yes |
| Prompt injection | materials marked as data; the AI cannot change a number or a verdict | by design |

## Known gaps

- The kernel and file system are shared with the runner. A kernel exploit could escape. World-readable files can be read; the runner holds only this one audit. For private work use a virtual machine per job.
- Package installers run with network access and could send out what they can read, which includes the package itself.
- There is no total disk limit beyond the size of the runner.
- Actions are pinned to tags, and Ollama is installed by its own script.

Report a problem to sfnu1@jh.edu. Please do not open a public issue for it.
