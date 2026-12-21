# Static read-only review boundary

- Review and audit statically: do not edit files, do not build, test, or run target code, and do not add verification changes.
- Where a dispatcher selects a sandboxed or Warden-style review boundary, use only the supplied read-only checkout and contact only the model provider; the review responsibility grants no external-write authority ([External writes](external-writes.md)).
