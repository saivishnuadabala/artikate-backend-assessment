# Written Answers

- Section 3 async question is answered first (it belongs with the multi-tenant code).
- Section 4 asks for any two of three. I answered Question A (admin performance)
  and Question C (file upload security).

---

## Section 3: Why thread-local tenant scoping breaks under async, and what fixes it

**The setup.** The tenant has to be readable by the model Manager without being
passed around, so it lives in some ambient per-request storage. The obvious choice
is thread-local storage, and under the classic WSGI model it works fine: one HTTP
request is handled start to finish by one worker thread, so "the tenant for this
thread" and "the tenant for this request" are the same thing.

**Where it breaks.** Under ASGI with `async def` views, that one-request-per-thread
assumption is gone. A single thread runs an event loop that interleaves many
requests. Request A sets the thread-local tenant, then hits an `await` (a database
call, an external API). At that `await` the event loop is free to run Request B on
the *same thread*, and B overwrites the thread-local with its own tenant. When A
resumes, it reads B's tenant and queries B's data. That is a silent cross-tenant
leak, and it only shows up under concurrency, so it sails through single-request
testing. A second version of the same bug appears when an async view offloads ORM
work with `sync_to_async`: that runs in a thread-pool thread which is not the
thread that set the tenant, so the value is missing or belongs to whoever used
that pooled thread last.

**The fix: `contextvars`.** Python's `contextvars.ContextVar` is built for exactly
this. A ContextVar's value is scoped to the current logical context, not the
physical thread. `asyncio` gives every Task its own copy of the context, so
Request A and Request B each carry their own tenant across every `await`, even
though they share a thread. Crucially, asgiref (what Django's async layer is built
on) propagates the context across the async/sync boundary, so a value set in the
async view is still visible after a `sync_to_async` hop, which thread-locals cannot
promise. That is why this project stores the tenant in a ContextVar
(`tenancy/context.py`), sets it in middleware, and resets it with the returned token
in a `finally` block. The manager reads the ContextVar at query time, so scoping
stays correct whether the view is sync or async.

---

## Section 4, Question A: Django admin slow at 500,000+ rows

An index on the primary key does not touch the three things that usually make a
large admin changelist crawl. Here are three, each with the specific fix.

**1. The full-table `COUNT(*)` on every page load.** The admin's default paginator
runs `SELECT COUNT(*)` over the whole (filtered) table to render "Page 1 of N",
plus a second count for the "N total" label. On 500k rows that count is a full scan
on every single page view. Fix: set `show_full_result_count = False` on the
`ModelAdmin`, which drops the second unfiltered count, and swap in a custom
`paginator` whose `count` returns an estimate instead of a live `COUNT`. On Postgres
that estimate comes from `pg_class.reltuples`. This alone often takes the page from
seconds to instant.

**2. N+1 queries from `list_display`.** Every column in `list_display` that reads a
`ForeignKey` (or a `__str__` that does) fires one query per row, so a 100-row page
is 100+ extra queries. Fix: `list_select_related` on the `ModelAdmin` to JOIN those
relations into the changelist query, and for reverse or many-to-many columns,
override `get_queryset` to add `prefetch_related`.

**3. Foreign-key dropdowns and heavy `list_filter`.** A `ForeignKey` shown as a
`<select>` on the change form loads every related row into an option list, and a
`list_filter` on a high-cardinality or unindexed column runs an expensive
`SELECT DISTINCT`. Fix: use `autocomplete_fields` (or `raw_id_fields`) for the FK so
options load on demand instead of all at once, restrict `list_filter` to columns
that carry a `db_index=True`, and drop `date_hierarchy` on unindexed date columns.

Together these target the three real costs: counting, joining, and filtering.

---

## Section 4, Question C: Five file-upload attack vectors and Django-layer mitigations

**1. Uploading executable content that gets served back.** A user uploads
`invoice.php` or an HTML file that later runs or renders in a browser. Mitigate at
the app layer with an allow-list of extensions in a Django validator, confirm the
real type by reading magic bytes (`python-magic`) rather than trusting the
`Content-Type` header, and serve uploads through a view that sets
`Content-Disposition: attachment` and `X-Content-Type-Options: nosniff` so the
browser downloads rather than executes them.

**2. Path traversal through the filename.** A filename like `../../settings.py` can
escape the upload directory if you build the path from user input. Fix: never use
the raw filename for storage. Set `upload_to` to a function that generates a name
(for example `uuid4().hex`), and rely on `Storage.get_valid_name`, which strips
directory components, so the attacker never controls the path.

**3. Denial of service via size or decompression bombs.** A multi-gigabyte upload,
or a tiny image that expands to billions of pixels, can exhaust memory. Fix: cap
requests with `DATA_UPLOAD_MAX_MEMORY_SIZE` and `FILE_UPLOAD_MAX_MEMORY_SIZE`, add a
form or model validator on `file.size`, and set `Image.MAX_IMAGE_PIXELS` (Pillow) so
oversized images raise instead of decoding.

**4. Stored XSS through a polyglot or SVG.** An `.svg` can carry `<script>` and runs
if served inline. Fix: validate that images are really the type claimed with
Pillow's `Image.verify()`, disallow SVG (or sanitize it server-side), and serve all
uploads with the `attachment` disposition and `nosniff` header from point 1.

**5. Overwriting files and predictable names.** Predictable storage keys let an
attacker guess or clobber another user's file. Fix: generate unguessable names in
`upload_to` and let `Storage.get_available_name` resolve collisions, so uploads never
overwrite and cannot be enumerated. Do not let the client choose the storage key.
