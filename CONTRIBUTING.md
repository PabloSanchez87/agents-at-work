# Contributing

Thank you for looking at this. It is a personal project: I use it every day and I read everything, but I cannot promise when I will answer, or that a change goes in.

## Before you write code

- **A problem or an idea**: open an issue. For a change of more than a few lines, do it first, so that you do not work for nothing.
- **A security problem**: do not open an issue. See [SECURITY.md](SECURITY.md).
- **A guard that lets something pass**: look first in [what the guards do not stop](docs/guard-limits.md).

## A pull request

1. Fork the repository and work on a branch.
2. Read [CLAUDE.md](CLAUDE.md). It has the rules of the repository, for people and for agents.
3. Run the tests. [tests/README.md](tests/README.md) says how they are written.

   ```sh
   python3 -I tests/run.py --fast    # before each commit
   python3 -I tests/run.py           # before the pull request
   ```

4. Say what you tried and on which system: Linux, WSL or native Windows. Say also what you could not try.

Changes made with AI agents are welcome, if you have read them and you can answer for them.

A change to a guard needs a test that shows the case, and its line in `docs/guard-limits.md` if something is still not covered. A file from another project needs its line in [herdr/THIRD_PARTY.md](herdr/THIRD_PARTY.md) and its licence.

What you send is under the licence of the project, [Apache 2.0](LICENSE).
