"""Background jobs in lanes (face analysis, speech, rendering, posting) so the
window never freezes. Callbacks are delivered on the Tk thread."""
import itertools
import queue
import threading
import traceback

from ..util import CancelToken, Cancelled, log

_ids = itertools.count(1)


class Job:
    def __init__(self, lane, title, fn, pid=None, on_done=None, on_error=None, on_cancel=None):
        self.id = next(_ids)
        self.lane, self.title, self.fn, self.pid = lane, title, fn, pid
        self.on_done, self.on_error, self.on_cancel = on_done, on_error, on_cancel
        self.progress, self.message, self.status = 0.0, "Waiting…", "queued"
        self.cancel = CancelToken()
        self.started = None      # when it began running (for "x s so far, about y left")
        self.result = None
        self.error = ""

    def update(self, frac=None, msg=None):
        if self.started is None:
            import time
            self.started = time.time()
        if frac is not None:
            self.progress = max(0.0, min(1.0, float(frac)))
        if msg:
            self.message = msg


class JobManager:
    def __init__(self, root, lanes, on_change):
        self.root = root
        self.on_change = on_change
        self.ui_q = queue.Queue()
        self.jobs = []
        self.queues = {}
        self.lock = threading.Lock()
        for lane, n in lanes.items():
            q = queue.Queue()
            self.queues[lane] = q
            for _ in range(n):
                threading.Thread(target=self._worker, args=(q,), daemon=True).start()
        self._pump()

    def submit(self, lane, title, fn, pid=None, on_done=None, on_error=None, on_cancel=None):
        """Exactly one of on_done(job) / on_error(job, e) / on_cancel(job) is called when it's over."""
        job = Job(lane, title, fn, pid, on_done, on_error, on_cancel)
        with self.lock:
            self.jobs.append(job)
        self.queues[lane].put(job)
        self.call(self.on_change, job)
        return job

    def call(self, fn, *args):
        """Run fn(*args) on the Tk thread."""
        self.ui_q.put((fn, args))

    def active(self, pid=None, lane=None):
        with self.lock:
            return [j for j in self.jobs if j.status in ("queued", "running")
                    and (pid is None or j.pid == pid) and (lane is None or j.lane == lane)]

    def cancel_all(self, pid=None):
        for j in self.active(pid):
            self.cancel(j)

    def cancel(self, job):
        """Stop a job: one that's waiting is over at once, a running one stops at its next check."""
        job.cancel.cancel()
        with self.lock:
            waiting = job.status == "queued"
            if waiting:
                job.status = "cancelled"
        if waiting:
            self._cancelled(job)

    def _cancelled(self, job):
        job.message = "Cancelled"
        if job.on_cancel:
            self.call(job.on_cancel, job)
        self.call(self.on_change, job)

    def _worker(self, q):
        while True:
            job = q.get()
            with self.lock:
                if job.status != "queued":        # cancelled while it waited
                    continue
                job.status = "running"
            self.call(self.on_change, job)

            def progress(frac=None, msg=None, _job=job):
                _job.update(frac, msg)
                self.call(self.on_change, _job)

            try:
                job.result = job.fn(job, progress)
                job.status = "done"
                job.progress = 1.0
                if job.on_done:
                    self.call(job.on_done, job)
            except Cancelled:
                job.status = "cancelled"
                self._cancelled(job)
                continue
            except Exception as e:
                if job.cancel.cancelled:          # stopping it is what broke it: nothing to report
                    job.status = "cancelled"
                    log.info("Job %s cancelled (%s)", job.title, e)
                    self._cancelled(job)
                    continue
                job.status = "failed"
                job.error = str(e) or type(e).__name__
                job.message = job.error.splitlines()[0][:200]
                log.error("Job %s failed: %s\n%s", job.title, e, traceback.format_exc())
                if job.on_error:
                    self.call(job.on_error, job, e)
            self.call(self.on_change, job)
            with self.lock:
                done = [j for j in self.jobs if j.status not in ("queued", "running")]
                for j in done[:-50]:
                    self.jobs.remove(j)

    def _pump(self):
        try:
            for _ in range(200):
                fn, args = self.ui_q.get_nowait()
                try:
                    fn(*args)
                except Exception:
                    log.exception("UI callback failed")
        except queue.Empty:
            pass
        self.root.after(120, self._pump)
