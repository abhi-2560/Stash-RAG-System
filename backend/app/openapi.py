"""Print the API description the frontend's types are generated from:

python -m app.openapi > ../frontend/openapi.json
"""

import json

from app.main import app

if __name__ == "__main__":
    print(json.dumps(app.openapi(), indent=2))
