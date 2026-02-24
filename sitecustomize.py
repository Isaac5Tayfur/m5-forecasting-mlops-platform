"""
Project-wide Python startup customizations.

We import setuptools as early as possible so its distutils shim is initialized
before any third-party package imports distutils. This prevents noisy
_distutils_hack warnings and avoids future breakage as setuptools evolves.
"""
import setuptools  # noqa: F401
