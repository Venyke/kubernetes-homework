# Kubernetes homework (ESLPKX)

## 1. Application overview

A two-tier web application deployed in the namespace `eslpkx`:

- **Nginx frontend**: serves an HTML page and reverse-proxies `/api/message`, `/api/info`,
  `/api/compute` and `/health` to the Python backend (Deployment, NodePort Service 31656, ConfigMap).
- **Python backend**: Flask app (`APP_MODE=server`), Deployment with 2 to 5 replicas, ClusterIP Service
  `python-backend` on port 8472, HPA `python-hpa`.
- **Load generator**: the same Docker image as the backend, started with `APP_MODE=load-generator`.
  It sends requests to the backend Service and is configured through a ConfigMap.

## 2. Architecture

```
 Browser / curl
      |  http://<node-ip>:31656
      v
+--------------------+  NodePort Service nginx-frontend (80)
|  Nginx frontend    |  1 replica, ConfigMap: nginx.conf + index.html
+---------+----------+
          |  http://python-backend:8472  (Service DNS)
          v
+--------------------+  ClusterIP Service python-backend (8472 -> 5000)
|  Python backend    |<-------------------------------------+
|  2-5 replicas, HPA |                                      |
+--------------------+                    http://python-backend:8472
                                                            |
                                          +-----------------+---------+
                                          |  Python load generator    |
                                          |  same image, 1 replica,   |
                                          |  ConfigMap-controlled     |
                                          +---------------------------+
```

## 3. Docker image creation

```
cd python-app
docker buildx build --platform linux/amd64 -t vencelg/python-homework:1.0 --push .
```

The same image is used for the backend and the load generator. `APP_MODE` selects the mode
(`server` or `load-generator`).

## 4. Kubernetes deployment

```
kubectl create namespace eslpkx
kubectl apply -f k8s/python-deployment.yaml -f k8s/python-service.yaml -f k8s/python-hpa.yaml
kubectl apply -f k8s/nginx-configmap.yaml -f k8s/nginx-deployment.yaml -f k8s/nginx-service.yaml
kubectl apply -f k8s/load-generator-configmap.yaml -f k8s/load-generator-deployment.yaml
kubectl get all -n eslpkx
```

The frontend is reachable at `http://<node-ip>:31656`.

## 5. Load generation

The load generator reads its configuration from the ConfigMap `load-generator-config` (through `envFrom`):

| Parameter | Meaning | Initial value |
|---|---|---|
| `BACKEND_URL` | backend Service URL | `http://python-backend:8472` |
| `REQUEST_INTERVAL` | delay between request batches (s) | `1` |
| `COMPUTE_DURATION` | duration of each `/api/compute` call (s) | `5` |
| `CONCURRENT_REQUESTS` | simultaneous requests per batch | `3` |

It sends a batch of `/api/compute` requests, waits `REQUEST_INTERVAL`, and repeats forever, logging
results and errors. After changing the ConfigMap the Deployment must be restarted
(`kubectl rollout restart deployment/python-load-generator -n eslpkx`), because environment
variables of a running container are not updated.

Experiments: low (10 / 1 / 1), medium (8 / 2 / 1) and high (1 / 10 / 10) for
`REQUEST_INTERVAL` / `COMPUTE_DURATION` / `CONCURRENT_REQUESTS`.

## 6. Resource management

| Component | CPU request | CPU limit | Memory request | Memory limit |
|---|---|---|---|---|
| Python backend | 100m | 500m | 128Mi | 256Mi |
| Nginx frontend | 50m | 250m | 64Mi | 128Mi |
| Load generator | 50m | 200m | 64Mi | 128Mi |

1. **CPU request vs limit:** the request is the amount reserved by the scheduler (and the base of the
   HPA utilization). The limit is the maximum CPU the container may use.
2. **Above the CPU limit:** the container is throttled, not killed.
3. **Above the memory limit:** the container is OOM-killed and restarted.
4. **Why requests matter for HPA:** utilization is calculated as current usage / requested CPU.
5. **Most CPU in the high-load experiment:** the Python backend (397 to 455 m per Pod); the load generator
   used about 2 m and Nginx 0 m.

## 7. HPA

`python-hpa` (`autoscaling/v2`) targets the Deployment `python-backend` with 2 to 5 replicas and a 50%
CPU utilization target. The backend requests 100 m CPU, so 50% means about 50 m per Pod. Utilization
is current usage divided by the request, so a Pod using 358 m is at 358%. The HPA computes
`ceil(current replicas x current utilization / target)` and clamps it to 2..5.

Scaling demonstration (screenshots in section 10): 2 replicas under low load, scale-up to 5 replicas
(maximum) under high load, and back to 2 replicas after the load was stopped.

## 8. Fault tolerance

- **Python Pod deleted:** the ReplicaSet created a replacement Pod; the Service and Nginx kept answering.
- **Nginx Pod deleted:** a new Pod was created and the frontend became reachable again.

Explanations:

- **Deployment:** declares the desired state (image, replicas, probes, resources) and manages rolling
  updates through ReplicaSets.
- **ReplicaSet:** keeps the desired number of identical Pods running and recreates missing ones.
- **Service:** a stable virtual IP and DNS name that load-balances to the Pods matching its selector.
- **Why deleting a Pod does not break the application:** the ReplicaSet recreates it, and meanwhile the
  Service routes traffic to the remaining ready Pods.
- **HPA when a Python Pod is deleted:** the HPA only sets the Deployment's desired replica count; deleting a
  Pod does not change it, so the ReplicaSet simply restores the Pod.

## 9. Helm

The chart is in `helm/webapp` (chart name `eslpkxhw`); settings are in `helm/webapp/values.yaml`.

```
helm lint ./helm/webapp
helm template webapp ./helm/webapp --namespace eslpkx
./deploy.sh                                   # installs, or upgrades if the release exists
helm list -n eslpkx
helm status webapp -n eslpkx
helm get values webapp -n eslpkx
helm uninstall webapp -n eslpkx
```

`deploy.sh` checks that Helm is installed, installs or upgrades the release
(`--namespace eslpkx --create-namespace`) and shows the release status.

Upgrade: a value in `values.yaml` (`loadGenerator.config.requestInterval`) was changed and `./deploy.sh`
was run again (revision 2); the load-generator Pod restarted with the new value.

Uninstall: `helm uninstall` removes all resources created by the release (Deployments, ReplicaSets, Pods,
Services, ConfigMaps, HPA). The namespace is not deleted and stays `Active`. The application was
installed again with `./deploy.sh`.

## 10. Test results

**Working Nginx frontend and communication with the Python backend**

![](kepernyokepek/01-frontend.png)

**Two or more different Python backend hostnames**

![](kepernyokepek/03-backend-hostnames.png)

**CPU consumption during load generation** (low, medium and high load)

![](kepernyokepek/09-low-load.png)
![](kepernyokepek/10-medium-load.png)
![](kepernyokepek/12-high-load-cpu.png)

**HPA scaling from 2 to more replicas (maximum 5)**

![](kepernyokepek/11-hpa-scale-up.png)

**HPA scaling back to 2 replicas**

![](kepernyokepek/13-hpa-scale-down.png)

**Successful Helm installation**

![](kepernyokepek/19-helm-install.png)

**Successful Helm upgrade**

![](kepernyokepek/21-helm-upgrade.png)
![](kepernyokepek/23-helm-upgrade-config-in-app.png)
