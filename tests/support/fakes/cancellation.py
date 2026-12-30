import httpx

TASK = "tsk_cancel"
PID = "upstream-42"


class Backend:
    outcome = "confirmed"

    def __init__(self):
        self.calls = []

    async def __call__(self, request):
        path = request.url.path
        self.calls.append((request.method, path))
        if path == f"/api/jobs/{PID}/cancel":
            if self.outcome == "offline":
                raise httpx.ConnectError("offline", request=request)
            if self.outcome == "bad-ack":
                return httpx.Response(200, json={"cancelled": "yes"})
            return httpx.Response(
                200, json={"cancelled": self.outcome not in {"completed", "unknown"}}
            )
        if path == f"/history/{PID}":
            status = {"completed": True, "status_str": "success"}
            return httpx.Response(
                200,
                json={
                    PID: {
                        "status": status,
                        "outputs": {
                            "7": {"videos": [{"filename": "sample.mp4"}]},
                            "2": {"images": [{"filename": "sample.png"}]},
                        },
                    }
                }
                if self.outcome == "completed"
                else {},
            )
        if path == "/queue":
            queue = {"queue_running": [[1, "unrelated"]]}
            if self.outcome != "bad-queue":
                queue["queue_pending"] = [[2, PID]] if self.outcome == "active" else []
            return httpx.Response(200, json=queue)
        raise AssertionError(f"Unexpected ComfyUI request {request.method} {path}")
