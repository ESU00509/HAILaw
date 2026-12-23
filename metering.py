from contextvars import ContextVar

usage=ContextVar("usage",default=None)


def meter(data):
    stats=usage.get()
    if stats is not None:
        stats["calls"]+=1
        stats["input"]+=data.get("prompt_tokens",0)
        stats["output"]+=data.get("completion_tokens",0)
