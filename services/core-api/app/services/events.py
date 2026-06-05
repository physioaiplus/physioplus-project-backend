import json
import logging
import os
from typing import Dict, Optional

from google.cloud import pubsub_v1

logger = logging.getLogger("uvicorn")

# Environment variables
PROJECT_ID = os.getenv("GOOGLE_CLOUD_PROJECT", "physio-project")
TOPIC_ID = os.getenv("PUBSUB_TOPIC_JOBS", "scan-jobs")

publisher = None


def get_publisher():
    global publisher
    if publisher:
        return publisher

    try:
        if os.getenv("PUBSUB_EMULATOR_HOST"):
            logger.info("Using PubSub Emulator at %s", os.getenv("PUBSUB_EMULATOR_HOST"))

        publisher = pubsub_v1.PublisherClient()
        return publisher
    except Exception as e:
        logger.error("Failed to init PubSub: %s", e)
        return None


def publish_job(
    scan_id: str,
    job_type: str,
    payload: dict,
    attributes: Optional[Dict[str, str]] = None,
):
    """
    Publishes a job to the scan-jobs topic.
    scan_id: ID of the scan
    job_type: 'mediapipe', 'movenet', or 'smpl'
    payload: Dict containing job details
    attributes: Optional Pub/Sub attributes (string values)
    """
    client = get_publisher()
    if not client:
        logger.error("PubSub not initialized")
        return False

    topic_path = client.topic_path(PROJECT_ID, TOPIC_ID)
    data = json.dumps(payload).encode("utf-8")

    attrs = {
        "scan_id": str(scan_id),
        "type": str(job_type),
    }
    if attributes:
        attrs.update({str(k): str(v) for k, v in attributes.items() if v is not None})

    try:
        future = client.publish(topic_path, data, **attrs)
        logger.info("Published job %s for scan %s. Msg ID: %s", job_type, scan_id, future.result())
        return True
    except Exception as e:
        logger.error("Failed to publish: %s", e)
        return False