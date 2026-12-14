# Browser tests

```sh
pnpm test:e2e              # all of them, about a minute and a half
pnpm test:e2e 4-chat       # one file
pnpm test:e2e --headed     # watch them
```

Needs the `db` service and the Clerk keys in the repo's `.env`.

Playwright starts the whole app from source on its own ports (3101, 8100, 8190) with a new
database, `raglab_test_e2e`, so your data isn't touched and the normal app can keep running.

- **Clerk is real.** Three temporary users are created in the development instance and deleted at
  the end. Those left behind by an interrupted run are deleted by the next one.
- **Gemini is not.** `backend/tests/fake_gemini.py` quotes the best matching sentence, so tests are
  free and repeatable. Answer quality is measured by the eval harness instead.
- Files run in order, and later ones use what earlier ones created.
- After a failure, open the trace: `pnpm exec playwright show-trace e2e/.state/results/*/trace.zip`.
