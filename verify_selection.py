from fastapi.testclient import TestClient
from main import app

client = TestClient(app)
response = client.post('/selections', json={'name': 'Pinned nodes', 'node_ids': [1, 2]})
print(response.status_code)
print(response.json())
