"""Shared API session and metric summaries for evaluation scripts."""
from statistics import mean
from time import perf_counter


class EvaluationSession:
    """Authenticate benchmark requests and refresh expired development tokens."""

    def __init__(self, client, base_url, token=None, endpoint="/ai/document-rag"):
        self.client = client
        self.base_url = base_url.rstrip("/") + "/api/v1"
        self.endpoint = endpoint
        self.token = token
        self.logged_in = False

    async def login(self, email, password):
        response = await self.client.post(
            self.base_url + "/auth/login",
            data={"username": email, "password": password},
        )
        response.raise_for_status()
        self.token = response.json()["access_token"]
        # httpx automatically keeps the refresh-token cookie from the response.
        self.logged_in = True

    async def refresh(self):
        response = await self.client.post(self.base_url + "/auth/refresh")
        response.raise_for_status()
        self.token = response.json()["access_token"]

    async def ask(self, question):
        for attempt in range(2):
            start = perf_counter()
            response = await self.client.post(
                self.base_url + self.endpoint,
                json={"message": question},
                headers={"Authorization": f"Bearer {self.token}"},
            )
            if response.status_code == 401 and self.logged_in and attempt == 0:
                await self.refresh()
                print("Access token refreshed; retrying the same question.", flush=True)
                continue
            response.raise_for_status()
            # Measure only the successful endpoint request, not login or refresh.
            return response.json(), perf_counter() - start

    async def logout(self):
        if self.logged_in:
            response = await self.client.post(self.base_url + "/auth/logout")
            response.raise_for_status()
            self.logged_in = False
            self.token = None


def summarize(rows):
    metrics = {key for row in rows for key in row["metrics"]}
    summary = {}
    for key in sorted(metrics):
        values = [row["metrics"][key] for row in rows if row["metrics"].get(key) is not None]
        summary[key] = {
            "mean": round(mean(values), 4) if values else None,
            "evaluated": len(values),
        }
    return summary
