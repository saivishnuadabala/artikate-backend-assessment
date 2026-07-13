"""
Where "the current tenant" is stored during a request.

This uses a contextvars.ContextVar, not thread-local storage. That choice is the
whole point of Section 3's async question. A ContextVar carries its value across
the exact chain of execution that is running right now, including async tasks
scheduled from it, and each request gets its own independent copy. Thread-local
storage cannot promise that once a single thread starts interleaving several
async requests. See ANSWERS.md, Section 3, for the long version.
"""

from contextvars import ContextVar

# None means "no tenant bound", which the manager treats as "show nothing".
_current_tenant_id: ContextVar[int | None] = ContextVar(
    "current_tenant_id", default=None
)


def set_current_tenant_id(tenant_id):
    """Bind a tenant for the current context. Returns a token used to reset it."""
    return _current_tenant_id.set(tenant_id)


def get_current_tenant_id():
    """The tenant bound right now, or None."""
    return _current_tenant_id.get()


def reset_current_tenant(token):
    """Undo a set_current_tenant_id call using its token."""
    _current_tenant_id.reset(token)


def clear_current_tenant():
    """Force the current context back to 'no tenant'."""
    _current_tenant_id.set(None)
