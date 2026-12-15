# runtime-patching-lab

Experiments for patching language runtimes (Python here) on Kubernetes
without rebuilding every app, compared against the Cloud Foundry model where
the platform owns the runtime and recycles apps.

| Directory | Approach |
|---|---|
| `cnb/` | Cloud Native Buildpacks: `pack rebase` onto a patched run image |
| `image-volume/` | Runtime as the container image, app as an image volume |
| `gitops/` | Image volumes plus a runtime pointer in git: an Argo CD ApplicationSet sets the runtime image on every app with `kustomize.images` |
| `native/` | An image volume carrying numpy (native `.so` files) on the unmodified Python runtime |
| `brewlet/` | [Brewlet](https://github.com/microsoft/brewlet): node-resident runtimes, rotated by the platform |
| `app/` | The demo app (a stdlib HTTP server that prints its Python version) |

App images in the manifests were pushed to `ttl.sh` and expire after 24 hours.
Rebuild them with `app/Containerfile.volume` (image volume), `pack` (CNB) or
`brewlet build` (Brewlet) and update the references.

Tested on VKS with Kubernetes 1.37 (`ImageVolume` on), Argo CD 3.4 (kustomize
5.8) and Brewlet 0.14.2.
