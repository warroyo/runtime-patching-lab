# Python example

The pipeline first ran on a TrueSource Python line (`python-3.14`). It now runs
PHP (see [`pipeline/`](../../pipeline/)); the Python apps are kept here as a
second-language example of the same pattern. They are not deployed.

- `runtimes.yaml`: the `python-3.14` line, to add to `pipeline/platform/runtimes.yaml`
- `apps/`: hello-a, hello-b, hello-c and numpy-api, the same shape as the PHP apps
- `app-src/`: the app volumes; numpy-api resolves its wheels with `pip install --target`
  against the runtime line, so numpy's compiled core (`cp314`) lives in the volume

To run them, move `apps/` and `app-src/` back under `pipeline/`, add the line to
the pointer, and add `numpy-api` to the matrix in `.github/workflows/app-volumes.yaml`.
