"""Gunicorn settings for the Bite summarizer on the model VPS.

    gunicorn -c ../deploy/gunicorn.conf.py wsgi:app      # run from bite_service/

EXACTLY ONE WORKER, and this file refuses anything else. The job queue lives in the worker
process (app/jobs.py): two workers would be two queues, each sending a job to the model server at
the same time, and both jobs would run at half speed while each queue reported the wrong
place in line.

Threads, not workers, provide concurrency. Every open preview stream holds a thread while it
waits (SSE), so threads must cover queue.max_waiting + 1 running + a few for job polling and
/ready. This service does almost no CPU work of its own - the model is a separate process -
so 32 threads cost nothing.
"""
import os

workers = 1
if os.environ.get("GUNICORN_WORKERS", "1") != "1":
    raise SystemExit("bite-api must run with exactly one gunicorn worker (the queue is in-process)")

worker_class = "gthread"
threads = int(os.environ.get("GUNICORN_THREADS", "32"))
bind = os.environ.get("GUNICORN_BIND", "127.0.0.1:8090")

# With gthread the worker heartbeats from its main thread, so a long SSE response does not trip
# this; it only bounds a wedged worker.
timeout = 60
graceful_timeout = 30
keepalive = 75

accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("GUNICORN_LOGLEVEL", "info")
# Access lines carry the path and status only - never request bodies, which hold article text.
access_log_format = '%(h)s "%(r)s" %(s)s %(b)s %(M)sms'
