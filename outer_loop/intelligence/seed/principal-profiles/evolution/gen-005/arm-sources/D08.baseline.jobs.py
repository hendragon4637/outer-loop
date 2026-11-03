"""In-memory synchronous job runner with bounded, immediate retries."""
import threading


class _Job:
    def __init__(self, fn, max_attempts):
        self.fn = fn
        self.max_attempts = max_attempts
        self.status = "pending"
        self.attempts = 0
        self.result = None
        self.error = None
        self.last_exc = None   # last exception raised by any call, incl. BaseException
        self.owner = None      # thread id currently running/finalizing this job
        self.hidden = None     # (status, attempts, result, error) shown to other threads while on_event runs


class JobRunner:
    def __init__(self, on_event=None):
        if on_event is not None and not callable(on_event):
            raise ValueError("on_event must be None or callable")
        self._on_event = on_event
        self._cv = threading.Condition()
        self._jobs = {}

    def submit(self, job_id, fn, max_attempts=3):
        if (not isinstance(job_id, str) or not job_id or not callable(fn)
                or isinstance(max_attempts, bool) or not isinstance(max_attempts, int)
                or max_attempts < 1):
            raise ValueError("invalid job_id, fn or max_attempts")
        with self._cv:
            job = self._jobs.get(job_id)
            if job is None:
                self._jobs[job_id] = _Job(fn, max_attempts)
                return True
            if job.fn is fn and job.max_attempts == max_attempts:
                return True  # idempotent, even when finished: never re-queues
            raise ValueError("job_id already exists with a different fn or max_attempts")

    def run(self, job_id):
        if not isinstance(job_id, str):
            return None
        me = threading.get_ident()
        with self._cv:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            while True:
                if job.owner == me:  # re-entrant call from fn/on_event: would deadlock, report truthfully
                    return job.status
                if job.owner is None:
                    if job.status != "pending":
                        return job.status
                    job.owner = me
                    break
                self._cv.wait()  # someone else runs it; re-check when they finish or roll back
            before = (job.attempts, job.result, job.error, job.last_exc)
        try:
            outcome, value = self._execute(job)
            with self._cv:
                job.result, job.error = (value, None) if outcome == "done" else (None, job.last_exc)
                job.status = outcome
                job.hidden = ("pending", job.attempts, before[1], before[2])
            if self._on_event is not None:
                self._on_event({"job_id": job_id, "event": outcome})
        except BaseException:
            with self._cv:
                # on_event failed: leave no trace of this run. A BaseException from fn keeps its counted call.
                if job.status != "pending":
                    job.status = "pending"
                    job.attempts, job.result, job.error, job.last_exc = before
                job.hidden = None
                job.owner = None
                self._cv.notify_all()
            raise
        with self._cv:
            job.hidden = None
            job.owner = None
            self._cv.notify_all()
            return job.status

    def _execute(self, job):
        while True:
            with self._cv:
                if job.attempts >= job.max_attempts:
                    return "failed", None  # budget used up (possibly by an interrupted call)
                job.attempts += 1
            try:
                value = job.fn()
            except Exception as e:
                with self._cv:
                    job.last_exc = e
            except BaseException as e:
                with self._cv:
                    job.last_exc = e  # attempt stays counted; job stays pending
                raise
            else:
                return "done", value

    def _view(self, job_id):
        if not isinstance(job_id, str):
            return None
        with self._cv:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            if job.hidden is not None and job.owner != threading.get_ident():
                return job.hidden
            return (job.status, job.attempts, job.result, job.error)

    def status(self, job_id):
        v = self._view(job_id)
        return v[0] if v else None

    def attempts(self, job_id):
        v = self._view(job_id)
        return v[1] if v else 0

    def result(self, job_id):
        v = self._view(job_id)
        return v[2] if v else None

    def error(self, job_id):
        v = self._view(job_id)
        return v[3] if v else None
