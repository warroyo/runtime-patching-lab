#!/usr/bin/env bash
# Fleet exposure: which apps run which runtime, and are they on the line's
# current pointer? Reads the pointer ConfigMap and the running Pods (imageID is
# the digest the node actually pulled). Usage: fleet.sh [namespace]
set -euo pipefail
ns=${1:-demo-ns}
pointer=$(kubectl -n platform-runtimes get configmap platform-runtimes -o json | jq '.data')
kubectl -n "$ns" get pods -o json | jq -r --argjson ptr "$pointer" '
  [.items[] | select(.metadata.deletionTimestamp == null)
   | (.metadata.labels["runtime.example.com/line"] // "none") as $line
   | (.status.containerStatuses[] | select(.name == "app") | .imageID | split("@")[1]) as $running
   | {app: .metadata.labels.app, line: $line, running: $running,
      state: (if ($ptr[$line] // "" | split("@")[1]) == $running then "current" else "BEHIND" end)}]
  | group_by(.line, .running)[]
  | "\(.[0].line)\t\(.[0].running[0:19])\t\(.[0].state)\tpods=\(length)\tapps=\([.[].app] | unique | join(","))"' \
| column -t -s $'\t'
