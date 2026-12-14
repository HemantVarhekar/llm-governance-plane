# Contributing

The rule this repository is built on: a change is not done when it works, it
is done when it can be proved. Everything below exists to keep that true.

## Setting up

Python 3.13, the same version CI runs.

```bash
pip install --prefer-binary -r llm-gateway/requirements.txt
```

`--prefer-binary` is deliberate. Without it a missing wheel surfaces as a
compiler error thirty lines into a source build, instead of as the wheel
problem it actually is.

## Running the gates

One command runs everything, and it is the same command CI runs:

```bash
python prove.py
```

There is no separate CI script. A pipeline that assembles its own sequence of
steps drifts from what gets demonstrated, and then "it passes in CI" and "it
works on my machine" become two separate claims.

Useful flags while iterating:

| Flag | What it does |
|---|---|
| `--list` | list the checks and exit |
| `--quick` | skip the long red-team corpus |
| `--category <name>` | run only one category |
| `--with-load --minutes N` | include the load test, for N minutes |
| `--full` | also run the checks that need a live gateway |

Two gates skip unless a service is up: the deployed-gateway preflight needs a
gateway on `127.0.0.1:8000`, and the classifier promotion gate needs Presidio
on `127.0.0.1:8001`. They report as SKIP with the reason, never as a pass. CI
starts Presidio, so the promotion gate runs there even when it skips locally.

If you touch imports, `config.yaml` or `policy.yaml`, the architecture
diagrams in `README.md` can drift:

```bash
python architecture.py --check
```

`--write` regenerates the block between the `ARCHITECTURE:BEGIN` and
`ARCHITECTURE:END` markers. Edit the generator, never the generated block.

## Test data

This repository is public, so no test fixture may carry anything that could be
mistaken for a real person's details.

- Email addresses end in `example.com`.
- Telephone numbers sit in the `555` range reserved for fiction.

This is enforced, not merely requested: `llm-gateway/tests/test_corpus.py`
fails the build if a corpus entry breaks either rule. A corpus about personal
data is the last place to put any.

`events.jsonl` and `evidence/` are gitignored. They hold real request content
and generated run output, and neither belongs in version control.

## Getting a change in

`main` is protected and keeps a linear history, so every change arrives the
same way:

1. Branch from `main`.
2. Commit, and run `python prove.py` before you push.
3. Open a pull request. The `Run every gate` check must pass.
4. Squash merge, and delete the branch.

Pull requests do not need a reviewer's approval, but they do need the gates.
Nothing reaches `main` without them, administrators included.

## Writing commit messages

Say why the change exists, not what the diff already shows. If a change was
driven by something a gate caught, name the gate and the number it reported —
that is what makes the history worth reading a year later.
