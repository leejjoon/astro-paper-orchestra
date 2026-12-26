"""Run the dedicated Paper Orchestra Temporal worker."""

import argparse
import asyncio
import logging
import os
from contextlib import aclosing

from pydantic import ValidationError
from scicollab.worker_sdk import CapabilityWorkerHost

from .artifacts import ManuscriptTransport, invalid
from .capabilities.factcheck import Factcheck
from .capabilities.materials import MaterialsReview
from .capabilities.outline import Outline
from .capabilities.staged_outline import StagedOutline, StagedOutline31


class ManuscriptHost(CapabilityWorkerHost):
    def __init__(self, transport, revision: str, task_queue: str | None = None):
        super().__init__([self.capability(revision)], transport, task_queue=task_queue or self.queue)

    def context_for(self, envelope):
        # The SDK validates the operation input before calling execute().
        try:
            return super().context_for(envelope)
        except ValidationError:
            raise invalid("Invalid manuscript operation inputs.") from None


class FactcheckHost(ManuscriptHost):
    capability = Factcheck
    queue = "cap.paper-orchestra.factcheck"


class MaterialsHost(ManuscriptHost):
    capability = MaterialsReview
    queue = "cap.paper-orchestra.materials"


class OutlineHost(ManuscriptHost):
    capability = Outline
    queue = "cap.paper-orchestra.outline-v2"


class StagedOutlineHost(ManuscriptHost):
    capability = StagedOutline
    queue = "cap.paper-orchestra.outline-v3"


class StagedOutline31Host(ManuscriptHost):
    capability = StagedOutline31
    queue = "cap.paper-orchestra.outline-v3-1"


async def main():
    hosts = {
        "factcheck": FactcheckHost,
        "outline": OutlineHost,
        "materials": MaterialsHost,
        "staged-outline": StagedOutlineHost,
        "staged-outline-3.1": StagedOutline31Host,
    }
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", nargs="?", choices=hosts, default="factcheck")
    operation = parser.parse_args().operation
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    # The SDK's default identity belongs to the reference graph worker.
    for name in ("SCICOLLAB_WORKER_ID", "SCICOLLAB_WORKER_KEY_FILE", "PAPER_ORCHESTRA_REVISION"):
        if not os.environ.get(name, "").strip():
            raise SystemExit(f"Set {name} before starting the {operation} worker.")
    revision = os.environ["PAPER_ORCHESTRA_REVISION"]
    async with aclosing(ManuscriptTransport()) as transport:
        host = hosts[operation](transport, revision, os.getenv("TEMPORAL_TASK_QUEUE"))
        await host.serve_temporal_forever()


if __name__ == "__main__":
    asyncio.run(main())
