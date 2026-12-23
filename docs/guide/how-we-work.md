# How I work with several agents

This page is not about commands. It says what I have learned from building this project with AI agents, day after day: what works, what does not, and what it costs.

**One good agent with good instructions is the unit of work.** The next step is to coordinate several: at the same time, on more than one computer, with a review by one that did not do the work, and with limits that do not depend on their good will.

I decide what is built, what is risky and what goes out. The agents design, write, test and review under those rules, and they say what they did not check.

The figures were measured in this project, and they say what happened here. They are not a study. Most of them come from its private history, which is not published: about 260 merged pull requests in three weeks. Where the public code has the test that came out of a case, there is a link.

## Five cases

### 41 seconds without guards

While we were changing the program that installs the guards, a test loaded it to try one function. That program did its work as soon as it was loaded. So the test changed the real settings of my computer, and for 41 seconds one account had no guards. Nothing happened, by luck.

**What changed**: loading a program does nothing, and [a test](../../tests/test_policy.py) loads every one of them in an empty home folder to check it. [Another one](../../tests/test_home_isolation.py) looks for tests that prepare that folder by hand. And no installer writes in a real home from a folder of work in progress.

### Two readers saw nothing, and there were 14 problems

`my-update` takes an installation to a new version, and back. It moves files that every open session uses, so a mistake in it is expensive. The agent that wrote it had tested a failure at every step. Two others had read it all, and one of them had looked for a way to lose something.

Then came a reviewer with one instruction: make it happen before you report it. It found 14 problems, and six of them had to be fixed before merging. After a power cut, for example, our own help message led to a place with no way back.

**What changed**: for what can lose something, reading is not enough. The reviewer gets a copy to break. The cuts and the failures are now in [the tests of the updater](../../tests/test_update.py).

### Asking Git instead of reading the code

The guard that asks before a push to `main` reads the command as text, and a command can be written in many ways. Each review found one more. So we stopped arguing: [a program](../../scripts/gate_trial.py) wrote commands at random, made to be difficult, and ran them with the real Git against a repository made only for that.

The guard was corrected with what came out. Then it was measured with new commands, without touching it again:

| 2,828 new commands | Old guard | New guard |
|---|---|---|
| Moved `main` without a question, of 714 | 622 | 0 |
| Asked without need, of the other 2,114 | 17% | 54% |

Two things to read next to that 0. The commands were new, but they were made of the same pieces used while the guard was being corrected: it says nothing about a kind of command that nobody thought of. And the second line is the price. In real use it is small: 9 more questions in about 9,950 commands with a push or a merge that my sessions had run before.

**What changed**: when a program has to guess what another one will do, we ask the other one. What is known to pass is written in [the limits of the guards](../guard-limits.md).

### Two fast agents, and a slow afternoon

We cut a panel in two, one agent for each half. Each one finished in about seven minutes, and each half was good. After four rounds of review, I used the panel for 27 minutes and found five problems. Renaming a file did not rename it. A key did something else, because the program around it already used that key.

Most of them were where the pieces met each other or the rest of the program. Four reviews had missed them.

**What changed**: one feature, one agent, unless the parts hardly touch. And I use it before a second round of review.

### 195 small notes, two causes

What gets in the way is noted when it happens, in one line, by me or by an agent. After two weeks there were 195 open notes. Read together, two causes made 109 of them: agents in new folders without the libraries of the project (55), and a guard that stopped commands that were fine (54).

We corrected the first one. The second one waits on purpose, because to make a guard easier is how you open a hole in it. We had tried it with another guard, for convenience. Before it went in, a reviewer used it to delete a branch without a question, in a repository made for that. We corrected it, and there were more ways in. So we took the whole thing out, and the question stays.

**What changed**: we count causes, not notes. And some annoyances stay.

## One task from beginning to end

This is how the first version of `my-update` was made, for Linux, in one evening:

1. An agent writes the design and sends it to the agent of the other computer.
2. That one agrees, with eight changes. The most important: ask the person **before** trying the new version, because to try it is already to run it.
3. A third agent writes it, with its tests. It has the design, and a list of what it can never do.
4. The one that coordinates reads it all, and then the one of the other computer. They ask for three small things.
5. A fourth agent, which has not seen any of it, reports the 14 problems. They are corrected.
6. The same reviewer looks again: 3 more, small, inside the corrections. Third look: none.
7. With the tests passing on both computers, it goes in. From the design to the end, 2 hours and 24 minutes.

That was not the end of the problems. The part for Windows had ten more. Later that night, an agent that did not know the project followed the guide on Windows, and the update did not work there: it could not find Python. The tests also showed that it could lose what another program wrote in a file at the wrong moment. Both are corrected, and there will be others.

I did not choose any of those steps that evening. My part came before: the rules, what an agent can never do, how a review is done, and a permission to merge that I typed and that ends by itself. It is a risk that I accept in a tool of mine, which can go back to the version before.

## Six ideas, good with any tool

1. **The work is in the repository, not in a computer.** Agents of different computers send each other short messages, and what counts is written in an issue or a pull request. One of my computers has Linux inside Windows and the other one Windows itself. The agent of each one reviews what the other made, because a mistake about Windows is not seen from Linux. See [Two computers](two-computers.md).
2. **The limits do not depend on the agent.** One that means well can still push to the wrong branch. So [a program](modules/guards.md) looks at each step before it happens, and asks me about the few that matter. We publish [what it does not stop](../guard-limits.md), because a guard that people trust too much is worse than none. A real wall would be each agent in a closed box with only what its task needs, and this is not that.
3. **In parallel, only what does not touch.** Tasks that share no files go at the same time, [each in its own folder](modules/parallel.md), usually four at most.
4. **The one that has not seen the work reviews it.** It reads what is written and not what was meant. Google's [Elephant-Goldfish Model](https://github.com/google/elephant-goldfish-model) describes it well. We add three things: the reviewer runs each problem it can before it reports it; when it is important, and there is one at hand, one of the reviewers is a model of another company; and an approval names the exact commit. That last one is a rule that the agents follow. The merge names the commit too, so GitHub refuses it if there is something newer.
5. **What you explain twice, you write down.** Each skill is one kind of work, such as [writing tests](modules/tests.md), and loads only then. If a rule can be a program, it is a program: a script does not forget.
6. **Small problems are written down, and read together.** [`fric`](modules/feedback.md) writes the note, and a review looks for the causes.

## What I do not know

- Whether this is good for a team. One person has used it, with two computers.
- How much time it saves. I have not measured the same work done without it.
- What it costs, in figures. Several agents and several reviews for one task use a lot of a plan.
- How much of it you need. Start with one agent and [the guards](modules/guards.md). Add the rest when you miss it.
