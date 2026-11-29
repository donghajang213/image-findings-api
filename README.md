# Image Findings API

컨테이너 이미지의 취약점 발견 기록을 이미지 다이제스트별로 저장하고 조회하는 FastAPI 실습 프로젝트다. PostgreSQL을 사용하는 로컬 API에서 시작해 GitHub Actions 테스트, GHCR 이미지 배포, kind에서의 GitOps 및 모니터링까지 구성했다.

| 구성 | 역할 |
| --- | --- |
| FastAPI + PostgreSQL | 이미지 다이제스트와 발견 ID의 조합으로 기록을 저장하거나 갱신한다. |
| GitHub Actions | push와 pull request에서 PostgreSQL을 띄우고 통합 테스트를 실행한다. |
| Docker + Trivy + GHCR | 컨테이너를 빌드하고 이미지 취약점 점검을 실습했다. 배포에 쓰는 이미지는 GHCR에 저장한다. |
| Argo CD + kind | GitHub의 `main`에 있는 `k8s/` 설정을 배포한다. |
| Prometheus + Grafana | API의 요청량, 5xx 오류율, 평균 응답 시간을 확인한다. |

## 로컬 API 실행 및 테스트

필요 도구는 Git, Docker, Python 3.12 이상, uv다. 저장소 루트에서 실행한다. 아래 비밀번호는 로컬에서만 쓰는 예시다.

```bash
docker run -d --name image-findings-db \
  -e POSTGRES_USER=findings -e POSTGRES_PASSWORD=local-findings-dev \
  -e POSTGRES_DB=findings -p 127.0.0.1:5433:5432 postgres:17

docker exec image-findings-db pg_isready -h 127.0.0.1 -U findings -d findings
```

`accepting connections`가 표시되면 스키마를 적용한다. 이미 만들어 둔 DB 컨테이너를 쓰는 경우에는 해당 컨테이너 이름, 포트, 접속 정보를 사용한다.

```bash
docker exec -i image-findings-db psql -U findings -d findings -v ON_ERROR_STOP=1 \
  < sql/001_create_findings.sql

export DATABASE_URL='postgresql://findings:local-findings-dev@127.0.0.1:5433/findings'
uv sync --locked
uv run --locked python -m pytest -q
uv run --locked uvicorn main:app --port 8006
```

| 경로 | 동작 |
| --- | --- |
| `GET /health` | 프로세스의 헬스 응답을 확인한다. |
| `POST /findings` | `image_digest`, `finding_id`, `severity`를 저장하거나 갱신한다. |
| `GET /findings?image_digest=...` | 지정한 다이제스트의 발견 기록을 조회한다. |
| `GET /metrics` | Prometheus 형식으로 요청 지표를 노출한다. |

## kind에서 Argo CD로 배포

kind와 kubectl이 필요하다. `secureops-lab`이 이미 있으면 클러스터 생성은 건너뛴다. Argo CD가 이미 설치되어 있으면 설치 명령도 건너뛴다. [Argo CD 설치 문서](https://argo-cd.readthedocs.io/en/stable/getting_started/)

```bash
kind create cluster --name secureops-lab
kubectl --context kind-secureops-lab create namespace image-findings
kubectl --context kind-secureops-lab create namespace argocd
kubectl --context kind-secureops-lab -n argocd apply \
  --server-side --force-conflicts \
  -f https://raw.githubusercontent.com/argoproj/argo-cd/stable/manifests/install.yaml
kubectl --context kind-secureops-lab wait \
  --for=condition=Established crd/applications.argoproj.io --timeout=120s
```

배포 매니페스트의 이미지는 GHCR 다이제스트로 고정되어 있다. GHCR 패키지가 비공개라면 읽기 권한이 있는 레지스트리 자격 증명으로 `image-findings` 네임스페이스에 `ghcr-pull` Secret을 생성한다. [Kubernetes 이미지 풀 Secret 만들기](https://kubernetes.io/docs/tasks/configure-pod-container/pull-image-private-registry/)

아래는 Bash에서 처음 Secret을 만드는 예시다. 이미 `ghcr-pull`이 있으면 이 블록을 건너뛴다.

```bash
read -rp 'GHCR 사용자 이름: ' ghcr_user
read -rsp 'GHCR 읽기 토큰: ' ghcr_token
printf '\n'
kubectl --context kind-secureops-lab -n image-findings create secret docker-registry ghcr-pull \
  --docker-server=ghcr.io --docker-username="$ghcr_user" --docker-password="$ghcr_token"
unset ghcr_user ghcr_token
```

다음 Application을 kubectl로 등록한다.

```bash
kubectl --context kind-secureops-lab apply -f - <<'YAML'
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: image-findings-api
  namespace: argocd
spec:
  project: default
  source:
    repoURL: https://github.com/donghajang213/image-findings-api.git
    targetRevision: main
    path: k8s
  destination:
    server: https://kubernetes.default.svc
    namespace: image-findings
  syncPolicy:
    automated: {}
YAML
```

Argo CD에서 `Synced / Healthy`와 동기화된 Git 리비전을 확인한 뒤 포트 포워딩을 연다.

```bash
kubectl --context kind-secureops-lab -n argocd get application image-findings-api
kubectl --context kind-secureops-lab -n image-findings \
  rollout status deployment/image-findings-api --timeout=120s
kubectl --context kind-secureops-lab -n image-findings \
  port-forward svc/image-findings-api 8005:8000
```

별도 터미널에서 확인한다.

```bash
curl -fsS http://127.0.0.1:8005/health
curl -fsS http://127.0.0.1:8005/metrics | grep '^http_requests_total{'
```

현재 kind 매니페스트는 API와 Service를 배포한다. PostgreSQL과 `DATABASE_URL`은 로컬 실행 절차에서 구성하므로, 기본 kind 환경의 재현 검증은 `/health`와 `/metrics`를 대상으로 한다.

## Prometheus와 Grafana 확인

```bash
kubectl --context kind-secureops-lab apply \
  -f monitoring/prometheus.yaml -f monitoring/grafana.yaml
kubectl --context kind-secureops-lab -n monitoring \
  rollout status deployment/prometheus --timeout=120s
kubectl --context kind-secureops-lab -n monitoring \
  rollout status deployment/grafana --timeout=120s
```

아래 포트 포워딩은 각각 별도 터미널에서 실행한다.

```bash
kubectl --context kind-secureops-lab -n monitoring port-forward svc/prometheus 9091:9090
kubectl --context kind-secureops-lab -n monitoring port-forward deployment/grafana 3001:3000
```

1. [Prometheus Targets](http://127.0.0.1:9091/targets)에서 `image-findings-api`가 `UP`인지 확인한다.
2. [Grafana](http://127.0.0.1:3001)에서 Prometheus 데이터 소스를 추가하고 URL을 `http://prometheus.monitoring.svc.cluster.local:9090`으로 설정한다.
3. 아래 PromQL을 대시보드에 등록한다. `/metrics` 수집 요청을 제외하고, Kubernetes의 `/health` 요청은 포함한다. Grafana 데이터 소스와 대시보드는 콘솔에서 직접 설정한다.

```promql
sum(rate(http_requests_total{job="image-findings-api",handler!="/metrics"}[2m]))

100 * (
  sum(rate(http_requests_total{job="image-findings-api",handler!="/metrics",status="5xx"}[2m]))
  or vector(0)
) / sum(rate(http_requests_total{job="image-findings-api",handler!="/metrics"}[2m]))

1000 * sum(rate(http_request_duration_seconds_sum{job="image-findings-api",handler!="/metrics"}[2m]))
/ sum(rate(http_request_duration_seconds_count{job="image-findings-api",handler!="/metrics"}[2m]))
```

위 쿼리 순서대로 초당 요청량(req/s), 5xx 오류율(%), 평균 응답 시간(ms)이 표시된다.

## 실습에서 확인한 내용

- readiness 경로를 잘못 설정했을 때 새 Pod가 준비 상태를 통과하지 못했다. `git revert` 후 Argo CD에서 동기화 상태와 실제 HTTP 응답을 확인했다.
- Grafana에서 요청량·5xx 오류율·평균 응답 시간을 확인했다. 실습에서 보인 약 0.2 req/s는 5초 주기의 readiness 요청과 일치했다.
- AWS Lambda와 CloudWatch Logs는 별도 IAM 실습으로 진행했다. 지정한 로그 그룹에 쓰는 권한을 설정하고 실제 메시지 수집을 확인했다.
