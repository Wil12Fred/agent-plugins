"""The architecture diagram is derived from standard Kubernetes objects, not drawn and not
read from one chart's own conventions."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from opscore.errors import ConfigError, NotFoundError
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
    assert "EDGE0 --> EDGE1" in rendered and "EDGE1 --> api_example_com" in rendered


def test_mermaid_node_ids_drop_the_characters_mermaid_rejects() -> None:
    assert k8s._node_id("api.example.com") == "api_example_com"
    assert k8s._node_id("auth-service") == "auth_service"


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
    assert result.exit_code != 0 and "--out" in result.output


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
