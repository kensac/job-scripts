"""The worker process's lifecycle: `claims` claims tasks and requeues those a
lost worker held, `execution` runs a held task and settles its completion,
parking or failure, `scheduling` enqueues each cycle's work, and `drain`
stops the worker without throwing away what it holds.
"""
