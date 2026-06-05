
import os
from google.cloud import pubsub_v1

# Set Emulator Host
os.environ["PUBSUB_EMULATOR_HOST"] = "localhost:8085"
os.environ["PUBSUB_PROJECT_ID"] = "physioai-b5805"

PROJECT_ID = "physioai-b5805"
TOPIC_JOBS = "scan-jobs"
TOPIC_EVENTS = "scan-events"

SUBSCRIPTIONS = {
    "sub-mediapipe-work": {"topic": TOPIC_JOBS, "filter": 'attributes.type = "mediapipe"'},
    "sub-movenet-work": {"topic": TOPIC_JOBS, "filter": 'attributes.type = "movenet"'},
    "sub-smpl-work": {"topic": TOPIC_JOBS, "filter": 'attributes.type = "smpl"'},
}

publisher = pubsub_v1.PublisherClient()
subscriber = pubsub_v1.SubscriberClient()

def create_topic(topic_id):
    topic_path = publisher.topic_path(PROJECT_ID, topic_id)
    try:
        publisher.create_topic(request={"name": topic_path})
        print(f"Created topic: {topic_id}")
    except Exception as e:
        print(f"Topic {topic_id} exists or error: {e}")

def create_subscription(sub_id, config):
    topic_path = publisher.topic_path(PROJECT_ID, config["topic"])
    sub_path = subscriber.subscription_path(PROJECT_ID, sub_id)
    
    try:
        request = {
            "name": sub_path,
            "topic": topic_path,
            "filter": config.get("filter")
        }
        subscriber.create_subscription(request=request)
        print(f"Created subscription: {sub_id} with filter {config.get('filter')}")
    except Exception as e:
        print(f"Subscription {sub_id} exists or error: {e}")

if __name__ == "__main__":
    import time
    print("Initializing Pub/Sub Emulator resources...")
    
    max_retries = 10
    for i in range(max_retries):
        try:
            create_topic(TOPIC_JOBS)
            create_topic(TOPIC_EVENTS)
            break
        except Exception as e:
            print(f"Waiting for emulator... ({i+1}/{max_retries}) - Error: {e}")
            time.sleep(2)
    
    for sub, config in SUBSCRIPTIONS.items():
        create_subscription(sub, config)
    
    print("Done.")
