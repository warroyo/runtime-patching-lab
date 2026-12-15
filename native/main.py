import platform

import numpy

# numpy's compiled core is a .so loaded from the image volume.
core = numpy._core._multiarray_umath.__file__
print(f"numpy {numpy.__version__} on Python {platform.python_version()}")
print(f"native core: {core}")
print(f"sum check: {numpy.arange(10).sum()}", flush=True)
