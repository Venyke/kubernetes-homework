# eslpkxhw Helm chart

Deploys the two-tier application: Nginx frontend, Python backend (with HPA) and a
load generator that uses the same Python image in `load-generator` mode.

## Install / upgrade

    helm upgrade --install webapp ./helm/webapp --namespace eslpkx --create-namespace

or run `./deploy.sh` from the repository root.

## Uninstall

    helm uninstall webapp -n eslpkx

## Main values (`values.yaml`)

| Value | Default |
|---|---|
| `python.image.repository` / `python.image.tag` | `vencelg/python-homework` / `1.0` |
| `python.replicas` | `2` |
| `python.service.port` | `8472` |
| `python.resources.*` | requests 100m / 128Mi, limits 500m / 256Mi |
| `hpa.minReplicas` / `hpa.maxReplicas` | `2` / `5` |
| `hpa.targetCPUUtilizationPercentage` | `50` |
| `nginx.replicas` | `1` |
| `nginx.service.nodePort` | `31656` |
| `nginx.resources.*` | requests 50m / 64Mi, limits 250m / 128Mi |
| `loadGenerator.replicas` | `1` |
| `loadGenerator.resources.*` | requests 50m / 64Mi, limits 200m / 128Mi |
| `loadGenerator.config.requestInterval` | `1` |
| `loadGenerator.config.computeDuration` | `5` |
| `loadGenerator.config.concurrentRequests` | `3` |

The Nginx config and HTML page live in `files/` and are rendered into the
`nginx-config` ConfigMap. Changing a ConfigMap changes a checksum annotation on the
Pod template, so `helm upgrade` restarts the affected Pods automatically.
