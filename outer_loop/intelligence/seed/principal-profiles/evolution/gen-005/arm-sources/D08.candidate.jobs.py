"""In-memory, synchronous background-job runner with bounded retries. Stdlib only."""
import threading

PENDING, DONE, FAILED = "pending", "done", "failed"


class _Job:
    def __init__(self, fn, max_attempts):
        self.fn = fn
        self.max = max_attempts
        # committed = what other threads see; live = the running thread's uncommitted view.
        # "last" is the last raise while still pending (only used if a BaseException used up the budget).
        self.c = {"status": PENDING, "attempts": 0, "result": None, "error": None, "last": None}
        self.live = None
        self.owner = None  # thread id of the caller currently running the job


class JobRunner:
    def __init__(self, on_event=None):
        if on_event is not None and not callable(on_event):
            raise ValueError("on_event must be None or callable")
        self._on_event = on_event
        self._jobs = {}
        self._cv = threading.Condition()  # one lock for the registry; fn and on_event run outside it

    def submit(self, job_id, fn, max_attempts=3):
        if (not isinstance(job_id, str) or not job_id or not callable(fn)
                or not isinstance(max_attempts, int) or isinstance(max_attempts, bool)
                or max_attempts < 1):
            raise ValueError("invalid job_id, fn or max_attempts")
        with self._cv:
            job = self._jobs.get(job_id)
            if job is None:
                self._jobs[job_id] = _Job(fn, max_attempts)
            elif job.fn is not fn or job.max != max_attempts:
                raise ValueError("job_id already exists with a different fn or max_attempts")
            return True

    def run(self, job_id):
        if not isinstance(job_id, str):
            return None
        me = threading.get_ident()
        with self._cv:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            while job.owner not in (None, me):
                self._cv.wait()
            if job.owner == me:  # re-entrant call from fn or on_event: never run twice at once
                return job.live["status"]
            if job.c["status"] != PENDING:
                return job.c["status"]
            job.owner = me
            live = job.live = dict(job.c)
        try:
            self._execute(job, live)
        except BaseException as e:  # BaseException from fn: keep spent attempts, job stays pending
            with self._cv:
                job.c.update(attempts=live["attempts"], last=e)
                self._release(job)
            raise
        try:
            if self._on_event is not None:
                self._on_event({"job_id": job_id, "event": live["status"]})
        except BaseException:  # leave no trace: committed state was never touched
            with self._cv:
                self._release(job)
            raise
        with self._cv:
            job.c = live
            self._release(job)
        return live["status"]

    @staticmethod
    def _execute(job, live):
        while live["status"] == PENDING:
            if live["attempts"] >= job.max:  # a BaseException consumed the last attempt earlier
                live.update(status=FAILED, error=live["last"])
                return
            live["attempts"] += 1
            try:
                live.update(result=job.fn(), error=None, status=DONE)
            except Exception as e:
                live["last"] = e
                if live["attempts"] >= job.max:
                    live.update(status=FAILED, error=e)

    def _release(self, job):
        job.owner = job.live = None
        self._cv.notify_all()

    def _field(self, job_id, key, default):
        if not isinstance(job_id, str):
            return default
        with self._cv:
            job = self._jobs.get(job_id)
            if job is None:
                return default
            return (job.live if job.owner == threading.get_ident() else job.c)[key]

    def status(self, job_id):
        return self._field(job_id, "status", None)

    def attempts(self, job_id):
        return self._field(job_id, "attempts", 0)

    def result(self, job_id):
        return self._field(job_id, "result", None)

    def error(self, job_id):
        return self._field(job_id, "error", None)
