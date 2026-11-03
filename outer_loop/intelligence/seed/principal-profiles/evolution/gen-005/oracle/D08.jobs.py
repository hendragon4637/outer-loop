import threading


class JobRunner:
    def __init__(self, on_event=None):
        self.on_event = on_event
        self.jobs, self.lock = {}, threading.RLock()

    def submit(self, job_id, fn, max_attempts=3):
        if not (isinstance(job_id, str) and job_id) or not callable(fn) or type(max_attempts) is not int or max_attempts < 1:
            raise ValueError("submit")
        with self.lock:
            j = self.jobs.get(job_id)
            if j is not None:
                if j["fn"] is fn and j["max"] == max_attempts:
                    return True
                raise ValueError("job_id reused")
            self.jobs[job_id] = {"fn": fn, "max": max_attempts, "status": "pending", "attempts": 0, "result": None, "error": None}
            return True

    def run(self, job_id):
        with self.lock:
            j = self.jobs.get(job_id) if isinstance(job_id, str) else None
            if j is None:
                return None
            if j["status"] != "pending":
                return j["status"]
            snap = (j["attempts"], j["result"], j["error"])
            while j["attempts"] < j["max"]:
                j["attempts"] += 1
                try:
                    j["result"] = j["fn"]()
                    j["error"] = None
                    j["status"] = "done"
                    break
                except Exception as e:
                    j["error"] = e
            else:
                j["status"] = "failed"
            try:
                if self.on_event is not None:
                    self.on_event({"job_id": job_id, "event": j["status"]})
            except BaseException:
                j["status"] = "pending"
                j["attempts"], j["result"], j["error"] = snap
                raise
            return j["status"]

    def _get(self, job_id, key, default):
        with self.lock:
            j = self.jobs.get(job_id) if isinstance(job_id, str) else None
            return default if j is None else j[key]

    def status(self, job_id):
        return self._get(job_id, "status", None)

    def attempts(self, job_id):
        return self._get(job_id, "attempts", 0)

    def result(self, job_id):
        return self._get(job_id, "result", None)

    def error(self, job_id):
        return self._get(job_id, "error", None)
