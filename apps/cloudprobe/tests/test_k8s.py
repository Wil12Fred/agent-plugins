"""The architecture diagram is derived from standard Kubernetes objects, not drawn and not
read from one chart's own conventions."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
from opscore.errors import ConfigError, NotFoundError, ValidationError
from typer.testing import CliRunner

from cloudprobe import k8s
from cloudprobe.cli import app

MANIFESTS = """
apiVersion: apps/v1
kind: Deployment
metadata: {name: auth-service}
---
apiVersion: apps/v1
kind: StatefulSet
metadata: {name: queue-worker}
---
apiVersion: batch/v1
kind: CronJob
metadata: {name: nightly-report}
---
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata: {name: lessons-hpa}
spec:
  scaleTargetRef: {apiVersion: apps/v1, kind: Deployment, name: lessons-service}
---
apiVersion: v1
kind: Secret
metadata: {name: app-secrets}
data: {password: c2VjcmV0}
---
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata: {name: public}
spec:
  rules:
    - host: api.example.com
      http:
        paths:
          - path: /auth
            backend: {service: {name: auth-service, port: {number: 80}}}
          - path: /lessons
            backend: {service: {name: lessons-service, port: {number: 80}}}
"""


@pytest.fixture
def manifests(tmp_path: Path) -> Path:
    path = tmp_path / "rendered.yaml"
    path.write_text(MANIFESTS, encoding="utf-8")
    return path


def test_routes_come_from_standard_ingress_rules(manifests: Path) -> None:
    """Rule: routes are `Ingress.spec.rules[].http.paths[]`, the Kubernetes API — not a
    `values.yaml` key one chart happened to choose."""
    inv = k8s.load(manifests=manifests)
    assert inv.hosts["api.example.com"] == [
        ("/auth", "auth-service"),
        ("/lessons", "lessons-service"),
    ]


def test_workloads_are_every_standard_kind_and_autoscaler_targets(manifests: Path) -> None:
    """Rule: Deployments, StatefulSets, CronJobs… and a workload only an autoscaler names (it is
    deployed by another chart) all count."""
    assert k8s.load(manifests=manifests).workloads == [
        "auth-service",
        "lessons-service",
        "nightly-report",
        "queue-worker",
    ]


def test_only_secret_names_are_read_never_values(manifests: Path) -> None:
    """Rule: a Secret contributes its name and nothing else."""
    inv = k8s.load(manifests=manifests)
    rendered = k8s.render(inv, source="rendered.yaml", stamp=None)
    assert inv.secrets == ["app-secrets"]
    assert "c2VjcmV0" not in rendered and "password" not in rendered


def test_a_workload_with_no_ingress_is_called_out(manifests: Path) -> None:
    """What only the cluster reaches is the useful part of the picture."""
    rendered = k8s.render(k8s.load(manifests=manifests), source="x", stamp=None)
    assert "No public ingress" in rendered and "queue-worker" in rendered


def test_nothing_in_front_of_the_cluster_is_assumed(manifests: Path) -> None:
    """Rule: the manifests do not say what sits before the cluster, so without `--edge` the
    diagram draws no CDN or load balancer, and names no vendor."""
    rendered = k8s.render(k8s.load(manifests=manifests), source="x", stamp=None)
    assert "Request flow" not in rendered and "EDGE0" not in rendered
    assert "Cloudflare" not in rendered and "GCP" not in rendered


def test_the_edges_the_caller_names_are_drawn_in_order(manifests: Path) -> None:
    """The control: what the caller names is drawn, in order, then the hosts."""
    rendered = k8s.render(
        k8s.load(manifests=manifests), source="x", stamp=None, edges=["CDN", "Load balancer"]
    )
    assert "Request flow: **CDN → Load balancer → cluster**" in rendered
    assert "EDGE0 --> EDGE1" in rendered
    assert f"EDGE1 --> {k8s._node_id('api.example.com')}" in rendered


def test_mermaid_node_ids_are_safe_and_never_collide() -> None:
    """Rule: `api-web`, `api.web` and `api_web` are three nodes, not one merged node."""
    ids = {k8s._node_id(n) for n in ("api-web", "api.web", "api_web")}
    assert len(ids) == 3
    assert all(c.isalnum() or c == "_" for i in ids for c in i)
    assert k8s._node_id("web") == "web"


def test_the_output_is_marked_generated_and_stamped(manifests: Path) -> None:
    """Rule: a generated document says so and says which revision it was read at."""
    rendered = k8s.render(
        k8s.Inventory(), source="chart -f values.yaml", stamp="abc1234 2026-01-01"
    )
    assert k8s.MARKER in rendered and "@abc1234 2026-01-01" in rendered
    unknown = k8s.render(k8s.Inventory(), source="x", stamp=None)
    assert "revision unknown" in unknown


def test_outside_a_repository_there_is_no_commit(tmp_path: Path) -> None:
    """An unpacked chart has no revision; inventing one would be a citation nobody can check."""
    assert k8s.chart_commit(tmp_path) is None


def test_a_folder_of_manifests_is_read_whole(tmp_path: Path) -> None:
    (tmp_path / "a.yaml").write_text("kind: Deployment\nmetadata: {name: one}\n")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.yml").write_text("kind: DaemonSet\nmetadata: {name: two}\n")
    assert k8s.load(manifests=tmp_path).workloads == ["one", "two"]


def test_missing_manifests_are_a_not_found(tmp_path: Path) -> None:
    with pytest.raises(NotFoundError):
        k8s.load(manifests=tmp_path / "nope.yaml")


def test_with_no_chart_anywhere_it_refuses_and_names_the_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule: no default chart; the refusal names the variable that fixes it."""
    monkeypatch.delenv(k8s.CHART_VAR, raising=False)
    with pytest.raises(ConfigError, match=k8s.CHART_VAR):
        k8s.resolve_chart(None)


def test_the_environment_is_read_when_the_command_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A variable set after import still reaches it (it used to be bound at import)."""
    monkeypatch.setenv(k8s.CHART_VAR, str(tmp_path))
    assert k8s.resolve_chart(None) == tmp_path


def test_the_diagram_command_needs_an_explicit_output(manifests: Path) -> None:
    """Rule: no default path into some project's docs tree — `--out` is required."""
    result = CliRunner().invoke(app, ["k8s-diagram", "--manifests", str(manifests)])
    plain = re.sub(r"\x1b\[[0-9;]*m", "", result.output)  # CI renders the help in colour
    assert result.exit_code == 2 and "--out" in plain


@pytest.mark.skipif(shutil.which("helm") is None, reason="helm is not installed")
def test_a_real_chart_is_rendered_with_helm_and_its_values_files(tmp_path: Path) -> None:
    """Running the thing: a minimal chart through `helm template`, with an extra values file
    overriding the host — what a chart's own templates produce is what is read."""
    chart = tmp_path / "demo"
    (chart / "templates").mkdir(parents=True)
    (chart / "Chart.yaml").write_text("apiVersion: v2\nname: demo\nversion: 0.1.0\n")
    (chart / "values.yaml").write_text("host: a.example.com\n")
    (chart / "values-other.yaml").write_text("host: b.example.com\n")
    (chart / "templates" / "all.yaml").write_text(
        "apiVersion: apps/v1\nkind: Deployment\nmetadata: {name: web}\n---\n"
        "apiVersion: networking.k8s.io/v1\nkind: Ingress\nmetadata: {name: web}\nspec:\n"
        "  rules:\n    - host: {{ .Values.host }}\n      http:\n        paths:\n"
        "          - path: /\n            backend: {service: {name: web, port: {number: 80}}}\n"
    )
    assert list(k8s.load(chart).hosts) == ["a.example.com"]
    assert list(k8s.load(chart, ["values-other.yaml"]).hosts) == ["b.example.com"]
    with pytest.raises(NotFoundError):
        k8s.load(chart, ["missing.yaml"])


def test_a_workload_behind_a_differently_named_service_is_routed(tmp_path: Path) -> None:
    """Rule: an ingress reaches a workload through its Service's selector, so `web` behind
    `web-svc` is public — never listed as reachable only from inside the cluster."""
    (tmp_path / "m.yaml").write_text(
        "kind: Deployment\nmetadata: {name: web}\nspec:\n  template:\n"
        "    metadata: {labels: {app: web, tier: front}}\n---\n"
        "kind: Service\nmetadata: {name: web-svc}\nspec: {selector: {app: web}}\n---\n"
        "kind: Deployment\nmetadata: {name: worker}\nspec:\n  template:\n"
        "    metadata: {labels: {app: worker}}\n---\n"
        "kind: Ingress\nmetadata: {name: i}\nspec:\n  rules:\n    - http:\n        paths:\n"
        "          - path: /\n            backend: {service: {name: web-svc}}\n"
    )
    inv = k8s.load(manifests=tmp_path / "m.yaml")
    assert inv.backends == {"web-svc": ["web"]}
    rendered = k8s.render(inv, source="m", stamp=None)
    internal = rendered.split("## Workloads with no public ingress")[1]
    assert "`worker`" in internal and "`web`" not in internal


def test_odd_hosts_and_labels_still_make_valid_mermaid(tmp_path: Path) -> None:
    """Rule: a rule with no host (`*`), a wildcard host or a quote in an edge must not
    produce an id or label Mermaid rejects, and two odd names must not share an id."""
    assert k8s._node_id("*") != k8s._node_id("?")
    for name in ("*", "*.example.com", "?"):
        assert all(c.isalnum() or c == "_" for c in k8s._node_id(name))
    rendered = k8s.render(k8s.Inventory(), source="x", stamp=None, edges=['Edge "CDN"'])
    assert 'EDGE0["Edge #quot;CDN#quot;"]' in rendered


def test_invalid_yaml_is_a_clear_error_not_a_traceback(tmp_path: Path) -> None:
    """A chart's templates/ passed as --manifests is not YAML; say so and point at --chart."""
    (tmp_path / "t.yaml").write_text("name: {{ .Values.x }}\n  bad: [\n")
    with pytest.raises(ValidationError, match="not valid YAML"):
        k8s.load(manifests=tmp_path)


def test_manifests_with_chart_or_values_is_refused(manifests: Path) -> None:
    """Rule: two sources are refused, not one silently ignored."""
    result = CliRunner().invoke(
        app, ["k8s-chart", "--manifests", str(manifests), "--values", "prod.yaml"]
    )
    assert result.exit_code != 0


def test_a_tracked_manifest_file_gets_its_commit(tmp_path: Path) -> None:
    """Rule: `--manifests FILE` is stamped like a chart folder (git -C needs a folder)."""
    (tmp_path / "r.yaml").write_text("kind: Deployment\nmetadata: {name: a}\n")
    for command in (
        ["git", "init", "-q"],
        ["git", "add", "-A"],
        [
            "git",
            "-c",
            "user.email=t@example.invalid",
            "-c",
            "user.name=t",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "m",
        ],
    ):
        subprocess.run(command, cwd=tmp_path, check=True, capture_output=True)
    assert k8s.chart_commit(tmp_path / "r.yaml") is not None


@pytest.mark.skipif(shutil.which("helm") is None, reason="helm is not installed")
def test_release_name_and_values_resolve_like_helm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule: `{{ .Release.Name }}` expands to the release (default: the chart folder), and a
    values path is found from the working directory first, as `helm -f` finds it."""
    chart = tmp_path / "shop"
    (chart / "templates").mkdir(parents=True)
    (chart / "Chart.yaml").write_text("apiVersion: v2\nname: shop\nversion: 0.1.0\n")
    (chart / "values.yaml").write_text("n: 1\n")
    (chart / "templates" / "d.yaml").write_text(
        "kind: Deployment\napiVersion: apps/v1\nmetadata: {name: '{{ .Release.Name }}-api'}\n"
    )
    (tmp_path / "envs").mkdir()
    (tmp_path / "envs" / "prod.yaml").write_text("n: 2\n")
    monkeypatch.chdir(tmp_path)
    assert k8s.load(chart, ["envs/prod.yaml"]).workloads == ["shop-api"]
    assert k8s.load(chart, release="live").workloads == ["live-api"]
