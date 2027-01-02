"""Bind the updated MinIO and Loki locks and their immutable review baseline."""
import hashlib

from scripts.go_stdlib_rebuild_20261112 import require
from scripts.review_snapshot import GO_SOURCE as PREVIOUS, review_snapshot


LOCKS = {
    'deployment/vendors/loki/go.mod': 'c86cde42589ea045f9d3bf125585bff33e63c05656ef7556be01f13feb63c60b',
    'deployment/vendors/loki/go.sum': '3a5773d95eef182e84c636a354384039133963c171a275549ebd361554434c6f',
    'deployment/vendors/minio-otel-20261115/go.mod': '4970cda9fc43179cb7013ca32da738306ffb8f4766e46dc830a3c8079f5d96b2',
    'deployment/vendors/minio-otel-20261115/go.sum': '0681d490638b719b87f58e018faabee29b2b3904d5b19d900f642c0542e70ee7',
}
SCAN_INVENTORIES = {
    'deployment/vendors/loki/go.mod': '8018f1e35556ca6878b795dd2e3f6bb2a20dfc936fee90117f0cff14edb0ad7d',
    'deployment/vendors/minio-otel-20261115/go.mod': '54acd3e95cb5fc774bfd7f160dae3587cbe059b6ffea665bf9fc56b9988f6d59',
}


def verify_locks(root):
    for name, digest in LOCKS.items():
        require(hashlib.sha256((root / name).read_bytes()).hexdigest() == digest,
                'The reviewed Go dependency lock changed: ' + name)


def previous_source(root):
    return review_snapshot(root, PREVIOUS)
