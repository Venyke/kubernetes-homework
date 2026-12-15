# Kubernetes homework: two-tier web application with Nginx, Python, HPA and Helm

Neptun code: **ESLPKX** (namespace `eslpkx`, Helm chart `eslpkxhw`)

> Note on naming: the assignment text uses both `YourNeptunCode` and `webapp` as the namespace.
> Everything here is deployed in the namespace **`eslpkx`**, as required for this homework.
> Docker Hub image: `vencelg/python-homework` (tags `1.0` and `2.0`).
> Chosen ports: backend Service port **8472**, Nginx NodePort **31656**.

## 1. Application overview

| Component | Kubernetes objects | Description |
|---|---|---|
| Nginx frontend | Deployment `nginx-frontend` (1 replica), Service (NodePort 31656), ConfigMap `nginx-config` | Serves an HTML page and reverse-proxies `/api/message`, `/api/info`, `/api/compute`, `/health` to the Python backend. |
| Python backend | Deployment `python-backend` (2 to 5 replicas), Service `python-backend` (ClusterIP 8472), HPA `python-hpa` | Flask app (`APP_MODE=server`) with `/api/message`, `/api/info`, `/api/compute`, `/health`. |
| Load generator | Deployment `python-load-generator` (1 replica), ConfigMap `load-generator-config` | The **same image** as the backend, started with `APP_MODE=load-generator`. Sends concurrent requests to `/api/compute` through the backend Service. |

Repository layout:

```
python-app/   app.py, Dockerfile, requirements.txt
nginx/        index.html, nginx.conf
k8s/          plain Kubernetes manifests (used before Helm)
helm/webapp/  Helm chart (chart name eslpkxhw)
deploy.sh     installs or upgrades the chart
kepernyokepek/ screenshots used in this README
```

Note: the Flask built-in server (`threaded=True`) is used for simplicity. The image is built for `linux/amd64`, which is what the cluster nodes run.

## 2. Architecture

```
 Browser / curl
      |
      |  http://<node-ip>:31656
      v
+--------------------+  NodePort Service nginx-frontend (80 -> 80)
|  Nginx frontend    |  Deployment: 1 replica
|  ConfigMap:        |
|  nginx.conf, html  |
+---------+----------+
          |  http://python-backend:8472   (Kubernetes Service DNS)
          v
+--------------------+  ClusterIP Service python-backend (8472 -> 5000)
|  Python backend    |<--------------------------------------+
|  Deployment: 2-5   |                                       |
|  replicas, HPA 50% |                          http://python-backend:8472
+--------------------+                                       |
                                          +------------------+---------+
                                          |  Python load generator     |
                                          |  same image, APP_MODE=     |
                                          |  load-generator            |
                                          |  ConfigMap-controlled      |
                                          +----------------------------+
```

All components run in the namespace `eslpkx`. The load generator talks directly to the
backend Service, independent of Nginx.

## 3. Docker image creation

The same image is used by the backend and the load generator. `APP_MODE` selects the mode
(`server` is the default, `load-generator` starts the load generator).

```
cd python-app
docker build -t python-homework:1.0 .                      # local test build
docker buildx build --platform linux/amd64 \
  -t vencelg/python-homework:1.0 --push .                  # image for the cluster
```

Version 2.0 (used for the rolling update) is built the same way with the tag `2.0`.

Local test (port 5000 may be taken by macOS AirPlay, so 5001 is used on the host):

```
docker run --rm -p 5001:5000 python-homework:1.0
curl localhost:5001/api/message
```

## 4. Kubernetes deployment (plain manifests)

The manifests are in `k8s/`. All objects are in the namespace `eslpkx`.

```
kubectl create namespace eslpkx
kubectl apply -f k8s/python-deployment.yaml -f k8s/python-service.yaml -f k8s/python-hpa.yaml
kubectl apply -f k8s/nginx-configmap.yaml -f k8s/nginx-deployment.yaml -f k8s/nginx-service.yaml
kubectl apply -f k8s/load-generator-configmap.yaml -f k8s/load-generator-deployment.yaml
kubectl get all -n eslpkx
```

The frontend is available at `http://<node-ip>:31656` (nodes are reached from the jump host at
their internal IP, e.g. `http://10.254.0.88:31656`). Before the Helm installation, the manually
applied objects were removed with `kubectl delete -f k8s/` so that Helm could own them.

## 5. Load generation

The load generator reads its configuration from environment variables, which come from the
ConfigMap `load-generator-config` through `envFrom`:

| Parameter | Meaning | Initial value |
|---|---|---|
| `BACKEND_URL` | backend Service URL | `http://python-backend:8472` |
| `REQUEST_INTERVAL` | delay between request batches (s) | `1` |
| `COMPUTE_DURATION` | duration of each `/api/compute` call (s) | `5` |
| `CONCURRENT_REQUESTS` | simultaneous requests per batch (`ThreadPoolExecutor`) | `3` |

It sends the batch, waits for all responses, sleeps `REQUEST_INTERVAL`, and repeats forever,
logging each result and any connection error. Variables from a ConfigMap are not refreshed in a
running container, so after editing the ConfigMap the Deployment is restarted
(`kubectl rollout restart deployment/python-load-generator -n eslpkx`).

Experiments (ConfigMap values changed with `kubectl patch`, then restart):

| Experiment | `REQUEST_INTERVAL` | `COMPUTE_DURATION` | `CONCURRENT_REQUESTS` | Observed |
|---|---|---|---|---|
| Low | 10 | 1 | 1 | backend CPU 44 m, HPA 23%/50%, 2 replicas |
| Medium | 8 | 2 | 1 | backend CPU 131 m, HPA 31%/50%, scaled to 4 |
| High | 1 | 10 | 10 | HPA 441%/50%, scaled to 5 |

Screenshots: `09-low-load.png`, `10-medium-load.png`, `11-hpa-scale-up.png`, `12-high-load-cpu.png`.
The medium load already scaled the backend. One 2-second request takes a single Pod to about
500 m, which is 500% of its 100 m CPU request, and the HPA reacts to these bursts.

## 6. Resource management

| Component | CPU request | CPU limit | Memory request | Memory limit |
|---|---|---|---|---|
| Python backend | 100m | 500m | 128Mi | 256Mi |
| Nginx frontend | 50m | 250m | 64Mi | 128Mi |
| Load generator | 50m | 200m | 64Mi | 128Mi |

Resource consumption was shown with `kubectl top pods -n eslpkx` and `kubectl top nodes`
(`04-resources-idle.png`, `12-high-load-cpu.png`).

1. **Difference between CPU requests and limits.** The request is the amount the scheduler
   reserves for the container when placing the Pod. It is also the base for the HPA utilization
   percentage. The limit is the maximum CPU the container may use.
2. **Container above its CPU limit.** It is throttled (it just gets less CPU time). It is not
   killed. In the high-load run the backends stayed near their 500 m limit (397 to 455 m).
3. **Container above its memory limit.** Memory cannot be throttled, so the container is
   OOM-killed (`OOMKilled`) and restarted by the kubelet, and its restart count increases.
4. **Why CPU requests matter for HPA.** The HPA computes utilization as *current usage /
   requested CPU*. Without a request there is no utilization to compare with the target.
5. **Which component uses most CPU in the high-load run.** The Python backend: 397 to 455 m per
   Pod, while the load generator used about 2 m and Nginx 0 m.

## 7. HPA

`k8s/python-hpa.yaml` (also templated in the chart): `autoscaling/v2`, target Deployment
`python-backend`, min 2, max 5 replicas, CPU utilization target 50%.

Relationship between requests, utilization and scaling: the backend requests 100 m CPU, so a
50% target means about 50 m average per Pod. A Pod using 358 m is at 358% utilization. The HPA
sets `replicas = ceil(current replicas x current utilization / target)`, clamped to 2..5.
With CPU far above target it scales up to the maximum of 5.

- **Experiment A (minimum replicas):** 2 backend Pods at idle and under low load
  (`04-resources-idle.png`, `09-low-load.png`).
- **Experiment B (scale up):** high load scaled 2 to 4 to 5 replicas and stayed at 5
  (`11-hpa-scale-up.png`, `12-high-load-cpu.png`, `describe hpa` shows `SuccessfulRescale` events
  and `ScalingLimited: TooManyReplicas`).
- **Experiment C (scale down):** after the load generator was scaled to 0, CPU fell to 1% and
  replicas returned from 5 to 3 to 2 after the 5-minute stabilization window
  (`13-hpa-scale-down.png`, `14-back-to-two-replicas.png`).

## 8. Fault tolerance

- **Python Pod deleted:** `kubectl delete pod python-backend-...`. The ReplicaSet created a
  replacement within seconds. The Service kept answering, both directly and through Nginx
  (`05-python-pod-recovery.png`, `08-python-service-still-works.png`).
- **Nginx Pod deleted:** a new Pod was created and the page and API were reachable again
  (`06-nginx-pod-recovery.png`, `07-nginx-frontend-valasz.png`).

Explanations:

- **Deployment:** declares the desired state (image, replicas, probes, resources) and manages
  rolling updates and rollbacks through ReplicaSets.
- **ReplicaSet:** keeps exactly the desired number of identical Pods running and recreates
  missing ones.
- **Service:** a stable virtual IP and DNS name that load-balances traffic to the Pods selected by
  its label selector, regardless of which Pods come and go.
- **Why deleting a Pod does not break the application:** the ReplicaSet notices the missing Pod
  and creates a new one. In the meantime the Service routes traffic to the remaining ready Pods.
- **HPA and a deleted Python Pod:** the HPA only sets the Deployment's desired replica count.
  Deleting a Pod does not change that number, so the ReplicaSet simply restores the Pod count
  (as seen in the screenshots: a replacement Pod appeared).

Configuration and application updates:

- **Nginx page** (`15-nginx-update.png`): the page was edited, the ConfigMap re-applied and the
  Deployment restarted. The new heading was served.
- **Python 1.0 to 2.0** (`16-rolling-update-watch.png`, `17-rolling-update-result.png`):
  `kubectl set image deployment/python-backend python-backend=vencelg/python-homework:2.0`.
  Pods were replaced one at a time (a new Pod became ready before an old one terminated) and
  `/api/message` changed to `Hello from Python v2.0!`, `/api/info` showed version `2.0`.
- **Load-generator ConfigMap:** covered by the load experiments above.

## 9. Helm

Chart: `helm/webapp` (name `eslpkxhw`). All important settings are in `helm/webapp/values.yaml`
(images, replicas, resources, HPA, NodePort, load-generator parameters). Nginx and the
load generator get a checksum annotation, so `helm upgrade` restarts their Pods when the
ConfigMap content changes.

```
helm lint ./helm/webapp
helm template webapp ./helm/webapp --namespace eslpkx
./deploy.sh                                   # install, or upgrade if the release exists
helm list -n eslpkx
helm status webapp -n eslpkx
helm get values webapp -n eslpkx
helm uninstall webapp -n eslpkx
```

`deploy.sh` checks that Helm is installed, installs the release if it does not exist or upgrades
it otherwise (`helm upgrade --install ... --namespace eslpkx --create-namespace`) and prints the
release status. The namespace is created through `--create-namespace`, not by the chart.

**Upgrade demonstration:** `loadGenerator.config.requestInterval` was changed from 1 to 5 in
`values.yaml`, then `./deploy.sh` was run (revision 2). The ConfigMap showed `5` and the
load-generator Pod was restarted. (The value was set back to 1 afterwards, matching the
initial values of the assignment.)

**Uninstall:** `helm uninstall` removes every resource the release created (Deployments,
ReplicaSets, Pods, Services, ConfigMaps, HPA). The namespace `eslpkx` is **not** deleted and stays
`Active`. The application was deployed again with `./deploy.sh`.

## 10. Test results

Screenshots are in `kepernyokepek/`.

| # | Test | Evidence |
|---|---|---|
| 1 | Frontend | ![](kepernyokepek/01-frontend.png) |
| 2 | `/api/message` | ![](kepernyokepek/01-frontend.png) |
| 3 | `/api/info`, different hostnames | ![](kepernyokepek/02-frontend-info.png) ![](kepernyokepek/03-backend-hostnames.png) |
| 4 | `/api/compute` | ![](kepernyokepek/26-api-compute.png) |
| 5, 6 | 2 backend Pods and resource metrics | ![](kepernyokepek/04-resources-idle.png) |
| 7 | Low load | ![](kepernyokepek/09-low-load.png) |
| 7 | Medium load | ![](kepernyokepek/10-medium-load.png) |
| 8 | HPA scale up to 5 | ![](kepernyokepek/11-hpa-scale-up.png) ![](kepernyokepek/12-high-load-cpu.png) |
| 9 | HPA scale down to 2 | ![](kepernyokepek/13-hpa-scale-down.png) ![](kepernyokepek/14-back-to-two-replicas.png) |
| 10 | Delete a Python Pod | ![](kepernyokepek/05-python-pod-recovery.png) ![](kepernyokepek/08-python-service-still-works.png) |
| 11 | Delete the Nginx Pod | ![](kepernyokepek/06-nginx-pod-recovery.png) ![](kepernyokepek/07-nginx-frontend-valasz.png) |
| 12 | Change a ConfigMap (Nginx page) | ![](kepernyokepek/15-nginx-update.png) |
| 13 | Python image rolling update | ![](kepernyokepek/16-rolling-update-watch.png) ![](kepernyokepek/17-rolling-update-result.png) |
| 14 | Helm lint, render, install, inspect | ![](kepernyokepek/18-helm-lint-template.png) ![](kepernyokepek/19-helm-install.png) ![](kepernyokepek/20-helm-inspect.png) |
| 15 | Helm upgrade | ![](kepernyokepek/21-helm-upgrade.png) ![](kepernyokepek/22-helm-upgrade-verify.png) ![](kepernyokepek/23-helm-upgrade-config-in-app.png) |
| 16 | Helm uninstall and reinstall | ![](kepernyokepek/24-helm-uninstall.png) ![](kepernyokepek/25-helm-reinstall.png) |
