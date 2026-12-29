"""The fallback health gate decides per HTTP state, with a stub ``curl`` and no network.

``scripts/fallback-gate.sh`` is the one implementation both copies in ``claude-code-review.yml`` run
(the reviewer's ``fallback-gate`` and the responder's ``respond-fallback-gate``). Before it was
extracted, each copy inlined ``curl -sf``, which exits non-zero on *any* 4xx: a gateway that was up
and simply demanding a bearer token was reported as "unreachable" and the fallback was skipped. That
is the whole of knowledge-extraction #34, and it was invisible because nothing tested the gate's
states — only that a gate existed.

Each test pins one state and the ``fallback-reason`` it must emit, so a future edit that collapses
two states back together fails here rather than in a run.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "fallback-gate.sh"
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(BASH is None, reason="bash is required to run the gate script")


def _stub(tmp_path: Path, body: str, status: str) -> Path:
    """A ``curl`` that writes ``body`` and reports ``status``, the way the real one does with -w."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "curl"
    stub.write_text(
        '#!/usr/bin/env bash\nprintf \'%s\\n%s\' "$STUB_BODY" "$STUB_STATUS"\n',
        encoding="utf-8",
    )
    stub.chmod(0o755)
    return bin_dir


def _run(
    tmp_path: Path,
    body: str,
    status: str,
    *,
    url: str = "http://gw.test",
    model: str = "claude-house",
    token: str = "test-token",
) -> dict[str, str]:
    work = tmp_path / f"run-{len(list(tmp_path.iterdir()))}"
    work.mkdir()
    out = work / "gh_output"
    out.write_text("", encoding="utf-8")
    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{_stub(work, body, status)}{os.pathsep}{env.get('PATH', '')}",
            "STUB_BODY": body,
            "STUB_STATUS": status,
            "GITHUB_OUTPUT": str(out),
            "FALLBACK_BASE_URL": url,
            "FALLBACK_MODEL": model,
            "FALLBACK_AUTH_TOKEN": token,
        }
    )
    done = subprocess.run([BASH or "bash", str(SCRIPT)], env=env, capture_output=True, text=True)
    assert done.returncode == 0, f"the gate must never fail the job: {done.stderr}"
    pairs = dict(line.split("=", 1) for line in out.read_text(encoding="utf-8").splitlines() if "=" in line)
    return pairs


def test_a_401_without_a_token_is_alive_but_unusable(tmp_path: Path) -> None:
    """The bug in #34: `-f` turned this into "unreachable" and the reason blamed the network.

    The host answered, so it is alive; with no credential wired the retry would 401 as well, so the
    fallback skips — but with a reason that names the credential, not the gateway.
    """
    assert _run(tmp_path, '{"detail":"missing required scope"}', "401", token="") == {
        "fallback": "skip",
        "fallback-reason": "unauthorized-no-token",
    }


def test_a_403_without_a_token_is_the_same_case(tmp_path: Path) -> None:
    assert _run(tmp_path, '{"detail":"forbidden"}', "403", token="")["fallback-reason"] == (
        "unauthorized-no-token"
    )


def test_a_401_that_sent_a_token_is_a_bad_token_not_a_doomed_retry(tmp_path: Path) -> None:
    """The probe carries the same credential the retry will, so a 401 with a token set is conclusive.

    knowledge-extraction #46/#47: `HOUSE_GATEWAY_TOKEN` held a value the gateway rejected
    (`Invalid token: Not a dc_ token`), the gate reported `ready`, the fallback fired and 401'd, and
    the whole thing surfaced as a tooling failure. Skipping with its own reason names the real cause.
    """
    assert _run(tmp_path, '{"detail":"Invalid token: Not a dc_ token"}', "401") == {
        "fallback": "skip",
        "fallback-reason": "unauthorized-bad-token",
    }


def test_a_403_that_sent_a_token_is_also_a_bad_token(tmp_path: Path) -> None:
    assert _run(tmp_path, '{"detail":"forbidden"}', "403")["fallback-reason"] == "unauthorized-bad-token"


def test_a_401_without_a_configured_token_skips_with_its_own_reason(tmp_path: Path) -> None:
    """Alive is not the same as usable: with no bearer wired, the retry would 401 as well.

    The reason must not be `unreachable` — the host answered. It must not be bare `unauthorized`
    either, because that reason means "proceed anyway, the token authenticates it".
    """
    assert _run(tmp_path, '{"detail":"missing required scope"}', "401", token="") == {
        "fallback": "skip",
        "fallback-reason": "unauthorized-no-token",
    }


def test_a_connection_failure_is_unreachable(tmp_path: Path) -> None:
    assert _run(tmp_path, "", "000") == {"fallback": "skip", "fallback-reason": "unreachable"}


def test_a_2xx_proceeds_only_when_the_model_is_routed(tmp_path: Path) -> None:
    routed = _run(tmp_path, '{"data":[{"id":"claude-house"}]}', "200")
    assert routed == {"fallback": "ready", "fallback-reason": "routed"}
    unrouted = _run(tmp_path, '{"data":[{"id":"other"}]}', "200", model="claude-house")
    assert unrouted == {"fallback": "skip", "fallback-reason": "model-not-routed"}


def test_any_other_status_is_a_gateway_error_not_a_skip_because_it_is_down(tmp_path: Path) -> None:
    """A 500 answered by the gateway is not "unreachable"; the reason must say so."""
    assert _run(tmp_path, "oops", "500") == {
        "fallback": "skip",
        "fallback-reason": "gateway-error(http 500)",
    }


def test_no_url_configured_skips_without_probing(tmp_path: Path) -> None:
    """The caller left `fallback-base-url` empty; there is nothing to probe."""
    assert _run(tmp_path, "", "200", url="") == {"fallback": "skip", "fallback-reason": "no-url"}


def test_a_2xx_without_a_model_skips_rather_than_guessing(tmp_path: Path) -> None:
    assert _run(tmp_path, '{"data":[]}', "200", model="")["fallback-reason"] == "no-model"
