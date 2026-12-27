"""Bind the updated MinIO and Loki locks and their immutable review baseline."""
import hashlib

from scripts.go_stdlib_rebuild_20261112 import require
from scripts.review_snapshot import GO_SOURCE as PREVIOUS, review_snapshot


LOCKS = {
    'deployment/vendors/loki/go.mod': '1e3b70d0f4f326e4646470c5c5933a8794cda1f3a605954d956d2e09d004309c',
    'deployment/vendors/loki/go.sum': '660c2227c740d1a8ad45a17a1c32ddb5c11a6450263f976fa5f651ed0f6a2010',
    'deployment/vendors/minio-otel-20261115/go.mod': '4970cda9fc43179cb7013ca32da738306ffb8f4766e46dc830a3c8079f5d96b2',
    'deployment/vendors/minio-otel-20261115/go.sum': '0681d490638b719b87f58e018faabee29b2b3904d5b19d900f642c0542e70ee7',
}
SCAN_INVENTORIES = {
    'deployment/vendors/loki/go.mod': '316c8f03f2b2d9b3faafdec046396fd7d0619568d8ae9c16f9bf01b60f15a63b',
    'deployment/vendors/minio-otel-20261115/go.mod': '54acd3e95cb5fc774bfd7f160dae3587cbe059b6ffea665bf9fc56b9988f6d59',
}


def verify_locks(root):
    for name, digest in LOCKS.items():
        require(hashlib.sha256((root / name).read_bytes()).hexdigest() == digest,
                'The reviewed Go dependency lock changed: ' + name)


def previous_source(root):
    return review_snapshot(root, PREVIOUS)
