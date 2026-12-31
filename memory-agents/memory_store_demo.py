# create a memory store demo

from langgraph.store.memory import InMemoryStore
from datetime import datetime, timedelta
from uuid import uuid4

store = InMemoryStore()

tenant_id = "ACME"
userId = "maya"

semantic_namespace = (tenant_id, userId, "semantic") # logical grouping of information

store.put(
    semantic_namespace,
    "preferred_language",{
        "value": "python",
        "source": "user_explicit",
    } 
)

store.put(
    semantic_namespace,
    "preferred_cloud",{
        "value": "aws",
        "source": "user_explicit",
    } 
)

store.put(
    semantic_namespace,
    "response_style",{
        "value": "concise",
        "source": "user_explicit",
    } 
)

memory = store.get(semantic_namespace, "preferred_language")
print(memory.value)

# Retrieve all the preferences

memories = store.search(semantic_namespace)

for item in memories:
    print(item.key, item.value)


store.put(
    semantic_namespace,
    "preferred_cloud",{
        "value": "Azure",
        "source": "user_explicit",
        "expires_at": datetime.now() + timedelta(days=1),
    } 
)

memories = store.search(semantic_namespace)

for item in memories:
    print(item.key, item.value)

episodic_namespace = (tenant_id, userId, "episodic") # logical grouping of information
episode_id = str(uuid4())

store.put(
    episodic_namespace,
    episode_id,
   {
    "incident_id": "INC-101",
    "timestamp": "2026-12-10T10:30:00Z",
    "problem": "Deployment failed",
    "observation": "AccessDeniedException",
    "root_cause": "Missing IAM permission",
    "action_taken": "Corrected execution role permissions",
    "outcome": "Deployment successful"
}
)

store.put(
    episodic_namespace,
    str(uuid4()),
    {
        "incident_id": "INC-102",
        "timestamp": "2026-12-12T14:30:00Z",
        "problem": "API response latency increased",
        "error": "Connection timeout",
        "root_cause": "Connection pool exhaustion",
        "resolution": "Optimized database connection pool",
        "outcome": "Success"
    }
)

episodes = store.search(episodic_namespace)

for episode in episodes:
    print("Incident ID: ", episode.value["incident_id"])
    print("Timestamp: ", episode.value["timestamp"])
    print("Problem: ", episode.value["problem"])
    print("Root Cause: ", episode.value["root_cause"])
    print("Outcome: ", episode.value["outcome"])
    print("--------------------------------")

# Retrieve a relevant experience for a specific incident
incident_id = "INC-101"
experiences= store.search(episodic_namespace, filter= {"incident_id": incident_id})
for experience in experiences:
    print("Incident ID: ", experience.value["incident_id"])
    print("Timestamp: ", experience.value["timestamp"])
    print("Problem: ", experience.value["problem"])
    print("Root Cause: ", experience.value["root_cause"])
    print("--------------------------------")

procedural_namespace = (tenant_id, userId, "procedural") # logical grouping of information
procedure_id = str(uuid4())

store.put(
    procedural_namespace,
    "deployment_investigation",
    {
        "version": "1.0",
        "steps": [
            "Inspect deployment logs",
            "Identify the failing component",
            "Review execution permissions",
            "Check recent configuration changes",
            "Propose remediation",
            "Obtain required approval",
            "Verify the outcome"
        ]
    }
)