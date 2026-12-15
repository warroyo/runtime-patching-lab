# Runtime pipeline: Cloud Foundry-style runtime patching on VKS

The image-volume pattern from `../gitops/`, built out into an end-to-end
pipeline from off-the-shelf parts. The platform owns one digest-pinned runtime
image per **runtime line**. Apps name a line, never an image. A runtime patch
is one commit to the pointer file. Renovate makes that commit, and the Argo CD
Service rolls it out. A runtime CVE needs no app rebuild.

| Piece | Tool | File |
|---|---|---|
| Golden runtime images | TrueSource (Tanzu Hub) `photon-5/python`, pulled by the cluster through a Harbor proxy cache | `platform/runtimes.yaml` |
| Runtime pointer | One ConfigMap-shaped YAML file in git | `platform/runtimes.yaml` |
| New patches arrive | Renovate regex manager, patch bumps automerge | `../renovate.json` |
| Only signed runtimes | cosign signature + SLSA provenance check on the pointer PR, gates automerge | `../.github/workflows/verify-runtime.yaml` |
| Injection | Argo CD Service (Supervisor) ApplicationSet, matrix generator, `kustomize.images` | `bootstrap/applicationset.yaml` |
| Apps never name a runtime | ValidatingAdmissionPolicy, pointer ConfigMap as param | `platform/runtime-policy.yaml` |
| App code + dependencies | App volume (`FROM scratch`) built by GitHub Actions, scanned with Trivy | `app-src/`, `../.github/workflows/app-volumes.yaml` |
| Which apps run which runtime | kube-state-metrics `kube_pod_container_info`, Argo CD Applications | see Experiment 6 |

## Layout

```
pipeline/
  bootstrap/                  applied once by hand on the Supervisor: cluster registration,
                              the platform Application, the ApplicationSet
  platform/                   synced by the platform Application
    namespaces.yaml           platform-runtimes, demo-ns (managed, PSA restricted)
    runtimes.yaml             THE runtime pointer
    runtime-policy.yaml       ValidatingAdmissionPolicy + binding
  apps/<app>/                 one directory per app (the app team's repo, in real life)
    app.yaml                  runtime line, read by the ApplicationSet
    kustomization.yaml        pins the app volume digest (CI writes it)
    deployment.yaml           runtime container (placeholder image) + app image volume
  app-src/<image>/            app volume sources (Containerfile, code, requirements.txt)
```

| App | Runtime line | App volume |
|---|---|---|
| hello-a | python-3.14 | hello |
| hello-b | python-3.14 | hello |
| hello-c | python-3.14 | hello |
| numpy-api | python-3.14 | numpy-api (numpy native `.so`, `requests` with a known CVE) |

Every app runs on TrueSource. Broadcom publishes one Python minor for
Photon 5 (3.14: `3.14.7`, `3.14.10`, `3.14.11` builds), so there is one line.
The first runs (experiments 1 to 8 before 2026-12-15 22:38Z) used a second
line on the Docker Official `python:3.13-slim` image; experiment 5 still
reports that run, because it needs a second minor.

## Setup

Tested on VKS 1.37.1 (`ImageVolume` on, `ImageVolumeWithDigest` off) with the
Argo CD Supervisor Service instance (3.4.4+vmware.1) in the Supervisor
namespace `platform-9pq9n`.

The cluster is registered with Argo CD by a plain cluster Secret built from
the VKS cluster's admin kubeconfig (out of scope for the post; a ManagedEntity
is the supported way). Nothing secret is in git:

```sh
K=brewlet-test.kubeconfig   # kubectl -n brewlet-test get secret brewlet-test-kubeconfig -o jsonpath='{.data.value}' | base64 -d
jq -n --arg server "$(yq '.clusters[0].cluster.server' $K)" \
      --arg ca "$(yq '.clusters[0].cluster."certificate-authority-data"' $K)" \
      --arg cert "$(yq '.users[0].user."client-certificate-data"' $K)" \
      --arg key "$(yq '.users[0].user."client-key-data"' $K)" '{
  apiVersion: "v1", kind: "Secret",
  metadata: {name: "cluster-brewlet-test", namespace: "platform-9pq9n",
             labels: {"argocd.argoproj.io/secret-type": "cluster"}},
  stringData: {name: "brewlet-test", server: $server,
    config: ({tlsClientConfig: {caData: $ca, certData: $cert, keyData: $key}} | tojson)}}' \
 | kubectl apply -f -

# Then the platform Application and the ApplicationSet
kubectl apply -f pipeline/bootstrap/
```

Why no rollout waves: Argo CD's Progressive Syncs (RollingSync) are off by
default even in upstream v3.6.7 and need
`applicationsetcontroller.enable.progressive.syncs`. The Service's `ArgoCD` CR
can't set it (`applicationSet` takes only `enabled`, `replicas`, `resources`,
`proxy`). Each app is still protected by its own rolling update:
`maxUnavailable: 0`, a readiness probe and `progressDeadlineSeconds: 60`.

## At scale: rebuild every app vs patch the runtime once

"Faster" here means the work per runtime CVE as the number of apps grows, not
the seconds a rollout takes. This is an estimate from numbers measured in the
lab, not a fleet run.

Measured inputs:

| Input | Value |
|---|---|
| TrueSource `photon-5/python:3.14.11-photon-5-r1`, amd64 | 1 layer, 176 MB compressed |
| `hello` app volume | 384 bytes |
| `numpy-api` app volume (numpy, requests) | 21.6 MB |
| CI build + scan + push per app volume | 28 to 63s (lab apps; real app pipelines with tests take longer) |
| Renovate PR for a runtime patch | 1 PR, automerged in 3s |

**Model A, rebuild:** each app's image is `FROM` the runtime. A runtime CVE
means a new base image in every app.
**Model B, runtime pointer:** the runtime is the container image, the app is
an image volume. A runtime CVE means one pointer commit.

Per runtime CVE, N apps:

| | A: rebuild every app | B: runtime pointer + image volume |
|---|---|---|
| PRs / commits | N (one per app repo) | 1 |
| Approvals | N app teams (or N automerges that each need a green pipeline) | 0 (platform automerge) |
| Image builds | N | 0 |
| Image scans | N, each reporting the same runtime CVE | 1, the runtime, upstream |
| Bytes pushed to the registry | N × (app layer + 176 MB runtime layer, unless the registry mounts it across repos) | 0 (Harbor caches the runtime once, 176 MB) |
| What changes in the app | whatever the rebuild re-resolves: unpinned dependencies drift (the lab's `numpy-api` got a new digest from an unchanged `requirements.txt`) | nothing: the app volume digest is the same |
| Pod restarts | N | N |
| Fleet is patched when | the slowest of N pipelines and N owners is done | one commit has synced |

Worked out at lab build speed (about 1 min per app) with 20 concurrent CI
runners:

| N apps | A: builds | A: CI time | A: wall clock, CI only | A: runtime bytes pushed (no cross-repo mount) | B |
|---|---|---|---|---|---|
| 10 | 10 | 10 min | 1 min | 1.8 GB | 1 commit, 0 builds |
| 100 | 100 | 1.7 h | 5 min | 17.6 GB | 1 commit, 0 builds |
| 1,000 | 1,000 | 17 h | 50 min | 176 GB | 1 commit, 0 builds |

The CI column is the best case. With a 10-minute real pipeline, 1,000 apps
is 167 runner-hours per CVE, and the wall clock is set by review queues and
failing builds, not by runners. Model B's cost doesn't grow with N: the only
per-app work is the Pod restart, which both models pay.

Model B still rebuilds an app when the app changes: its own code, a
dependency CVE (experiment 7), or a move to a new runtime minor (native
extensions need the matching ABI, experiment 5). Those are the app team's
changes, on the app team's schedule. A runtime patch never is.

## Experiments

Every app runs on TrueSource except where an experiment says otherwise.

### 1. Apps never name a runtime: ValidatingAdmissionPolicy

The policy takes the pointer ConfigMap as its param. In namespaces labelled
`runtime.example.com/managed=true`, a Deployment must name a line, and its
`app` container must be digest-pinned and from that line's repository. It
checks the repository, not the exact digest: the pointer ConfigMap and the
apps sync separately during a rollout, and an exact match would reject apps
that sync first. GitOps sets the exact digest.

Result (server dry-run, `demo-ns`):

| Case | Result |
|---|---|
| Image from the platform pointer | allowed |
| A newer digest from the same repository | allowed |
| App picks its own tag, `python:3.14-slim` | denied: `container app must be digest-pinned by the platform (line python-3.14)` |
| TrueSource image by tag, no digest | denied: same message |
| Placeholder `python-runtime` not replaced | denied: same message |
| Digest-pinned image from another repository (Docker Hub `python`) | denied: `container app must run the platform runtime for python-3.14 (depot.kube-system.svc/tanzu-platform-content/containers/photon-5/python)` |
| A line the pointer doesn't have (`python-3.13`) | denied: `unknown runtime line: python-3.13` |
| No `runtime.example.com/line` label | denied: `Deployments here must set the label runtime.example.com/line` |

```
$ kubectl -n demo-ns create deployment rogue --image=python:3.13
error: failed to create deployment: deployments.apps "rogue" is forbidden: ValidatingAdmissionPolicy 'runtime-from-platform' with binding 'runtime-from-platform' denied request: Deployments here must set the label runtime.example.com/line
```

### 2. App volumes from CI (the "restage" path)

`.github/workflows/app-volumes.yaml` builds each app volume on a push to
`pipeline/app-src/**`. Dependencies resolve against the app's runtime line:
the job reads the line from `app.yaml`, then the line's image from the pointer,
and passes it as `RUNTIME` to the `pip install --target` stage. The job pushes
the volume to GHCR, scans it with Trivy, and commits the new digest into every
app's `kustomization.yaml` that uses it.

The pointer holds the in-cluster Harbor name, which a GitHub runner can't
reach. The job swaps the prefix and pulls the same digest from Broadcom, logged
in with the `BROADCOM_REGISTRY_*` repo secrets:

```yaml
image=$(yq ".data[\"$line\"]" pipeline/platform/runtimes.yaml)
echo "image=${image/depot.kube-system.svc\/tanzu-platform-content\//tanzu-platform-content.packages.broadcom.com/}" >> "$GITHUB_OUTPUT"
```

```
#6 [deps 1/3] FROM tanzu-platform-content.packages.broadcom.com/containers/photon-5/python:3.14.10-photon-5-r1@sha256:b72c8f68…
#8 2.608 Downloading numpy-2.3.5-cp314-cp314-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl (16.6 MB)
#8 5.824 Successfully installed certifi-2026.11.20 charset_normalizer-3.5.3 idna-3.22 numpy-2.3.5 requests-2.34.2 urllib3-2.8.1
```

The TrueSource image runs as root at build time with `pip` on its `PATH`
(`/opt/bitnami/python/bin`), and Photon 5 is glibc, so `manylinux` wheels
install. On TrueSource: `hello` built in 45s, `numpy-api` in 58s.

Result: both volumes built (38s and 48s) as public GHCR packages, and the
bot commits pinned the digests (`apps: hello volume sha256:852e8930…`,
`apps: numpy-api volume sha256:7398a90a…`). Trivy reads Python packages from
the `FROM scratch` volume (`deps/requests-2.31.0.dist-info/METADATA`,
`python-pkg`), so the app volume gets its own report, owned by the app team.
With `severity: HIGH,CRITICAL` it showed nothing, because the `requests`
2.31.0 CVEs are MEDIUM; the scan now includes MEDIUM.

### 3. First rollout: TrueSource runtime + app volumes

`kubectl apply -f pipeline/bootstrap/` on the Supervisor: the ApplicationSet
generates one Application per app, and the policy admits every Deployment.
The line starts on `3.14.10-photon-5-r1`, one patch behind, so experiment 4
has a real patch to make.

```
$ kubectl -n demo-ns get pods -o json | jq -r '.items[] | "\(.metadata.labels.app)\t\(.status.containerStatuses[0].imageID)"' | sort -u
hello-a    depot.kube-system.svc/tanzu-platform-content/containers/photon-5/python@sha256:b72c8f68e439aa8875f5ec93a23e5b8c90a7ba188f1c60f59ad5c3572afa3103
hello-b    depot.kube-system.svc/tanzu-platform-content/containers/photon-5/python@sha256:b72c8f68e439aa8875f5ec93a23e5b8c90a7ba188f1c60f59ad5c3572afa3103
hello-c    depot.kube-system.svc/tanzu-platform-content/containers/photon-5/python@sha256:b72c8f68e439aa8875f5ec93a23e5b8c90a7ba188f1c60f59ad5c3572afa3103
numpy-api  depot.kube-system.svc/tanzu-platform-content/containers/photon-5/python@sha256:b72c8f68e439aa8875f5ec93a23e5b8c90a7ba188f1c60f59ad5c3572afa3103

$ kubectl -n demo-ns exec deploy/numpy-api -- python -c 'import sys,numpy; print(sys.version.split()[0], numpy.__version__, numpy.__file__)'
3.14.10 2.3.5 /app/deps/numpy/__init__.py
```

The TrueSource (Bitnami, Photon 5) image runs unmodified as the runtime
container, as uid 65532 under `restricted` Pod Security. Its `PATH` puts
`/opt/bitnami/python/bin` first, so `command: ["python", "/app/main.py"]`
works without knowing where Python lives. The image sets `OPENSSL_FIPS=yes`.

Moving every app from the Docker Hub line to `python-3.14` in one commit
showed an ordering rule: the first `numpy-api` sync failed with
`unknown runtime line: python-3.14`, because the generated app synced before
the `platform` Application had applied the new pointer ConfigMap (the
policy's param). It synced on the next refresh. A new line has to land in the
pointer before apps move to it.

### 4. Runtime patch: Renovate PR, automerge, rollout

**4a. Lookup (local dry run, no GitHub).** Renovate reads the pointer with a
regex manager and a regex versioning, because TrueSource tags are
`<python>-photon-5-r<build>`. Docker versioning treats `photon-5-r1` and
`photon-5-r11` as different suffixes and never offers one for the other.

TrueSource tags are looked up through the Harbor proxy cache by the same name
the cluster uses (`depot.kube-system.svc`), with Harbor's CA:

```sh
curl -sk https://<harbor>/api/v2.0/systeminfo/getcert -o harbor-ca.pem   # Harbor's CA (public)
docker run --rm --add-host depot.kube-system.svc:<harbor-ip> \
  -v "$PWD/harbor-ca.pem:/ca/harbor-ca.pem:ro" -e NODE_EXTRA_CA_CERTS=/ca/harbor-ca.pem \
  -v "$PWD:/repo" -w /repo renovate/renovate:latest \
  renovate --platform=local --dry-run=lookup
```

Result:

| Line | Current | Offered | Type |
|---|---|---|---|
| python-3.14 | `3.14.10-photon-5-r1` | `3.14.11-photon-5-r1` | patch (automerge) |
| numpy-api deps | `numpy==2.3.5`, `requests==2.31.0` | `2.5.5`, `2.34.2` | minor (app team reviews) |

Findings:
- Without `separateMinorPatch` on the runtime lines, Renovate offers only the
  newest version (a minor), which the "new minor = new line" rule disables, so
  no patch is ever proposed. Seen on the earlier Docker Hub line (3.13.8 had
  3.15.3 available); TrueSource has only one minor today, but it will need the
  same rule once 3.15 ships. `separateMinorPatch` can't sit in the same rule
  as `matchUpdateTypes`; it needs its own rule.
- `renovate --platform=local` reads only committed files.
- Renovate warns that a request to an internal host (the Harbor IP) will be
  blocked by default in a future major; add a `hostRules` entry with
  `allowInternal: true` for the registry.
- A Harbor proxy cache lists only tags it has cached. Renovate sees a new
  TrueSource tag only once something has pulled it through the proxy, or if it
  queries the upstream registry with its own login.
- TrueSource tags move: `3.14.10-photon-5-r1` first resolved to an amd64-only
  index (`sha256:026afbb6…`), and later to a new index (`sha256:b72c8f68…`)
  that adds arm64 with the same amd64 image. Pin by digest; expect digest-only
  updates.

**4b. PR, automerge, rollout.** `.github/workflows/renovate.yaml` runs
`renovatebot/github-action` hourly (and on demand) with a fine-grained PAT
(`RENOVATE_TOKEN`: Contents, Pull requests, Issues, Workflows, Commit statuses
read/write). The TrueSource manager keeps the Harbor path in the file but looks
tags up on Broadcom's registry (`packageNameTemplate` rewrites
`depot.kube-system.svc/tanzu-platform-content/` to
`tanzu-platform-content.packages.broadcom.com/`), with the Broadcom login as a
`hostRules` entry from repo secrets. Upstream lists every release; Harbor
lists only what it has cached.

Run of 2026-12-15 22:43:47Z (`gh workflow run renovate.yaml`), PR #5
"update runtime …/photon-5/python to v3.14.11-photon-5-r1", created 22:44:25Z,
automerged 22:44:28Z:

```diff
 data:
-  python-3.14: depot.kube-system.svc/tanzu-platform-content/containers/photon-5/python:3.14.10-photon-5-r1@sha256:b72c8f68e439aa8875f5ec93a23e5b8c90a7ba188f1c60f59ad5c3572afa3103
+  python-3.14: depot.kube-system.svc/tanzu-platform-content/containers/photon-5/python:3.14.11-photon-5-r1@sha256:c0c7077ccee48d5151b973bc35e8e9dd2151e81c325e52e035ca205d152db480
```

- The Harbor path stayed; only tag and digest changed. The digest Broadcom
  returned (`c0c7077c…`) is the one Harbor serves for that tag.
- The Harbor proxy also had `3.14.10-photon-5-r5` and `-r11` cached. The
  regex versioning ranks them below `3.14.11-photon-5-r1`, so Renovate went
  straight to the newest patch.
- The app-team PR "update dependency numpy to v2.5.5" stays open for review
  (no automerge).

Rollout (Argo CD Service, default polling, no webhook):

| After merge | What happened |
|---|---|
| 167s | all four Applications synced (22:47:15Z) |
| 181s | all 8 Pods Ready on `sha256:c0c7077c…`, nobody touched an app repo |

```
hello on Python 3.14.11 (/opt/bitnami/python/bin/python)
numpy-api on Python 3.14.11: numpy 2.3.5 (/app/deps/numpy/_core/_multiarray_umath.cpython-314-x86_64-linux-gnu.so), requests 2.34.2
```

numpy's native extension, built against 3.14.10, loads unchanged on 3.14.11:
patch releases keep the ABI, so a runtime patch needs no app rebuild. (The
earlier Docker Hub run showed the same from 3.13.8 to 3.13.18, with the apps
synced 69 to 124s after the merge.)

**Reproducibility.** CI rebuilds of `hello` gave the same digest
(`digest unchanged`, `SOURCE_DATE_EPOCH=0`, `rewrite-timestamp=true`). The
`numpy-api` volume got a new digest from an identical `requirements.txt`,
because transitive dependencies are not pinned. Use a hash-pinned lock file for
the app volume.

**4c. Verify Broadcom's signature and provenance before automerge.**
TrueSource images are signed with cosign and carry a SLSA v1 provenance
attestation (`.sig` and `.att` next to each digest; the Harbor proxy caches
both). `.github/workflows/verify-runtime.yaml` runs on every pointer PR and
verifies each runtime line at Broadcom's registry with the public key from
Broadcom's docs (committed as `.github/cosign/truesource.pub`, thumbprint
`D0:C7:C4:58:…:50:52:F2:4E`). The signatures are not in a public transparency
log, so the docs' command uses `--insecure-ignore-tlog`.

```sh
cosign verify --key .github/cosign/truesource.pub --insecure-ignore-tlog "$ref" > /dev/null
cosign verify-attestation --key .github/cosign/truesource.pub --insecure-ignore-tlog \
  --type slsaprovenance1 "$ref" > /dev/null
```

`renovate.json` no longer sets `ignoreTests`, so Renovate automerges only once
the check is green, and `platformAutomerge: false` makes Renovate merge itself:
the repo has no required checks, so GitHub's native auto-merge would merge
before the check finished.

| Case | Result |
|---|---|
| Renovate PR #6 (`3.14.11-photon-5-r1`, `sha256:c0c7077c…`) | `verify` passed: signature verified against the key, SLSA provenance verified |
| PR #7: right tag, a digest Broadcom never signed | `verify` failed: `Error: no signatures found` (exit 10) |

The provenance names the build (`predicateType: https://slsa.dev/provenance/v1`)
and its base image by digest, and its subjects are the index and each
platform manifest.

One check covers the whole fleet: in a rebuild model, every app pipeline
would have to verify its own base image.

Finding: Renovate did not automerge PR #6 even with the check green:
`Disabling automerge because PR was merged previously`. The same version
(PR #5) had been merged and then reverted in experiment 8. After a rollback,
Renovate won't push that version back on its own; a person merges it. PR #6
was merged by hand at 23:37:38Z.

### 5. Bad runtime: the rollout stalls, old Pods keep serving

Not rerun on TrueSource: Broadcom publishes one Python minor for Photon 5, so
there is no wrong minor to point the line at. This is the earlier run on the
Docker Official line. Once a second TrueSource minor exists, the same test is
one hand commit to `python-3.14`.

A hand commit moved the `python-3.13` line to `python:3.14.2-slim` (a wrong
minor; the policy admits it because the repository is the same). Pushed
13:26:39 local.

| After push | What happened |
|---|---|
| 169s | `hello-a`, `hello-b`, `hello-c` rolled to 3.14.2 and run fine (pure Python) |
| 169s | the first new `numpy-api` Pod crash-loops |
| 227s | `numpy-api` Deployment `Progressing=False ProgressDeadlineExceeded`; the Argo CD Application goes `Degraded` |
| throughout | the two old `numpy-api` Pods on 3.13.18 stay Ready and serve (`maxUnavailable: 0`) |

```
$ kubectl -n demo-ns get pods -l app=numpy-api
NAME                        READY   STATUS             RESTARTS        AGE
numpy-api-8d6cc585d-f2wr8   1/1     Running            0               10m
numpy-api-8d6cc585d-jfb7z   1/1     Running            0               10m
numpy-api-b5dc44f98-26lsw   0/1     CrashLoopBackOff   5 (2m22s ago)   5m24s

$ kubectl -n demo-ns logs numpy-api-b5dc44f98-26lsw --previous
    import numpy
  File "/app/deps/numpy/__init__.py", line 117, in <module>
    raise ImportError(msg) from e
ImportError: Error importing numpy: you should not try to import numpy from
        its source directory; please exit the numpy source tree, and relaunch
        your python interpreter from there.
```

The `cp313` extension in the app volume can't load on 3.14: a new minor is a
new line, and apps with native dependencies need a rebuild against it. The
error message is numpy's generic one; the cause is the ABI.

Without waves, the bad runtime reached every app on the line at once. Pure
Python apps survived it; the one with a native dependency stalled safely.

### 6. Fleet exposure: which apps run which runtime

`scripts/fleet.sh` groups running Pods by runtime line and the digest the node
actually pulled (`imageID`), and compares it with the pointer ConfigMap:

```
$ pipeline/scripts/fleet.sh demo-ns
python-3.14  sha256:b72c8f68e439  current  pods=8  apps=hello-a,hello-b,hello-c,numpy-api
```

Right after the patch in experiment 4 it said:

```
python-3.14  sha256:c0c7077ccee4  BEHIND  pods=8  apps=hello-a,hello-b,hello-c,numpy-api
```

The Pods were already on the new digest; the pointer ConfigMap was not (see
the caveat below).

With Prometheus, kube-state-metrics (already on VKS clusters in
`tanzu-system-monitoring`) gives the same answer from `kube_pod_container_info`:

```promql
count by (image_spec) (kube_pod_container_info{namespace="demo-ns", container="app"})
```

```
kube_pod_container_info{namespace="demo-ns",pod="hello-a-6794dc58f5-vqhwf",...,container="app",image_spec="depot.kube-system.svc/tanzu-platform-content/containers/photon-5/python:3.14.11-photon-5-r1@sha256:c0c7077ccee48d5151b973bc35e8e9dd2151e81c325e52e035ca205d152db480",...,image_id="depot.kube-system.svc/tanzu-platform-content/containers/photon-5/python@sha256:c0c7077ccee48d5151b973bc35e8e9dd2151e81c325e52e035ca205d152db480"} 1
```

So "which apps run the vulnerable runtime" is one query on one label: the
runtime is a container image, and image volumes don't appear in
`kube_pod_container_info`, so app findings and runtime findings never mix.

Caveat: right after a pointer change, `fleet.sh` says `BEHIND` even though
the Pods have moved, because the `platform` Application (which applies the
pointer ConfigMap) has not refreshed The Argo CD Service polls git every `timeout.reconciliation=300s` with
`120s` jitter; once it took 3m48s. The generated apps move faster (69 to 265s)
because the ApplicationSet controller re-reads git every 30s
(`requeueAfterSeconds`) and rewrites their `kustomize.images`, which makes
Argo CD refresh them at once.

### 7. Dependency CVE: rebuild only the app volume

Trivy on the `numpy-api` volume reported three MEDIUM CVEs in `requests`
2.31.0 (CVE-2024-35195, fixed 2.32.0; CVE-2024-47081, fixed 2.32.4;
CVE-2026-25645, fixed 2.33.0). Renovate opened "update dependency requests to
v2.34.2" (PR #4) for the app team, without automerge.

| Time (UTC) | Step |
|---|---|
| 20:58:58 | app team merges PR #4 (`requests==2.31.0` to `requests==2.34.2`) |
| 21:00:22 | CI rebuilt the volume against the line's current runtime, Trivy shows `deps/requests-2.34.2.dist-info/METADATA ... 0`, bot commit `apps: numpy-api volume sha256:bfcd1070…` (84s) |
| 21:10:00 | Argo CD syncs `numpy-api` |
| 21:10:09 | both new Pods Ready |

```
numpy-api on Python 3.13.18: numpy 2.3.5 (/app/deps/numpy/_core/_multiarray_umath.cpython-313-x86_64-linux-gnu.so), requests 2.34.2
```

Run on the earlier Docker Hub line; the path doesn't touch the runtime. On
TrueSource the same volume rebuild (experiment 2) took 58s and shows
`requests 2.34.2` on 3.14.

Only `numpy-api` restarted; every other Pod kept running. The runtime didn't
change. The 9.5 minutes from the digest commit to the sync is plain Argo CD
polling (`timeout.reconciliation=300s` + `120s` jitter, plus repo-server
caching): an app's own commit doesn't change its generated Application spec, so
the ApplicationSet doesn't trigger a refresh. A git webhook to Argo CD removes
the wait; the lab can't receive one.

### 8. Rollback with git revert

`git revert` of the Renovate commit from experiment 4 (PR #5), pushed
22:47:59Z: the line goes back to `3.14.10-photon-5-r1`.

```sh
git revert --no-edit $(git log --format=%H -1 --grep='v3.14.11-photon-5-r1')
git push origin main
```

| After push | What happened |
|---|---|
| 256s | all four Applications synced (22:52:15Z) |
| 265s | all 8 Pods Ready on 3.14.10 (`sha256:b72c8f68…`), all Healthy |

The rollback is a normal pointer change: same path as a patch. The time from
push to sync varies with when the ApplicationSet next reads git: 125 to 170s
on the earlier Docker Hub run (reverting the bad bump in experiment 5), 256s
here.

Renovate's next run offers 3.14.11 again, but won't automerge it, because that
version was merged before (see 4c). To hold a line back, close the PR (Renovate
then ignores that version) or add a `packageRules` entry with
`allowedVersions`.
