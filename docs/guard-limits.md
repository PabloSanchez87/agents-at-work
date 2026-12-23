# What the guards do not stop

The guards are guardrails against mistakes. They are not a sandbox or a security boundary.

They are four hooks of Claude Code. Before an agent uses a tool, each one reads the call as text and says nothing, asks you or denies it. They are good at the ordinary slip: an agent that opens a file with passwords, merges too soon, or changes the branch under another agent. They run as your own user, with the same rights as the agent, so whoever wants to go around them can.

This page lists the limits we know, by kind. Each one has a test of the same name in `tests/test_guard_limits.py`: when a limit is closed, its test fails and this page is corrected. There will be others that we do not know.

## What to use besides

If something would really hurt, do not leave it to the guards:

- **A separate account, a container or a virtual machine** for the agents, with only the project inside. What is not there cannot be read or deleted.
- **Tokens with few permissions**: for one repository, with an end date, and without the right to merge or publish if the agent does not need it.
- **Branch protection on GitHub**: a pull request with a review for the default branch, no force pushes, and protected tags and deployment environments. GitHub applies it whatever happens on your computer, as long as the agent's token cannot change it.
- **Secrets out of the project folder**: a password manager, or a service that gives them to the program when it runs.
- **Copies**: commit often and push your branches. The guards do not bring anything back.

## If a guard cannot start

The secrets guard, the publish gate and the remote gate block the call when they cannot run. Then almost everything an agent does is blocked, reading files included. An agent cannot fix that: a person has to. The usual causes:

- Python is missing or was moved. On Windows, also when Git for Windows is missing.
- The my-herdr folder was moved, renamed or deleted, or its drive is not mounted. Then your own prompts are blocked too.
- A file of the guards is broken: a pull cut short, or the marks of a merge that is not finished.
- They do not answer in time. A slow computer may do it once: repeat the call.

The first line of the error, above our text, says which one it is. The ways out, in this order:

1. **Repair it in an ordinary terminal**, outside Claude Code. The guards start again with each call, so the next one works.
   - Python or the folder is now in another place: run `scripts/link.sh` again from the my-herdr folder (`scripts/link.ps1` on Windows).
   - The drive is not mounted: mount it.
   - A broken file: in the my-herdr folder, look at `git status`, then finish the merge or run `git restore claude/hooks`, which throws away changes made there.
2. **For one session only**: write `{"disableAllHooks": true}` in a file, for example `no-hooks.json`, and start with `claude --settings no-hooks.json`.
3. **For all of them, if you cannot repair it now**: open `~/.claude/settings.json` with an editor (in the folder of each profile, if you have several) and set `"disableAllHooks": true`. The sessions that are open take it at once. Take it out as soon as you can.

The last two turn off every hook, and the status line too. Until you go back nothing asks before a merge, a push to `main`, a force push or a command on another computer, so do not leave an agent working alone.

Our installer and uninstaller need Python too, so they are no way out while it is broken.

One case is not noticed: a guard whose file is empty, as a full disk or a power cut may leave it, says nothing, and the call goes on. Running the installer again finds it.

The guard of the shared checkout lets the call through when it fails: the other three stop it already. Only if its file is missing does it block too.

## All four guards

- **Only some tools are looked at.** The secrets guard sees `Bash`, `Read`, `Edit`, `Write`, `MultiEdit`, `NotebookEdit`, `Grep` and `Glob`. The publish gate sees `Bash` and, for the name of the file only, the tools that write. The other two see only `Bash`. The tools of an MCP server or of a browser are not seen. Commands started with the `Monitor` tool reach the guards from Claude Code 2.1.314 on, not before. The `PowerShell` tool is not read by any of them, so a rule turns it off. What you type in a terminal, or what another program or another brand of agent runs, does not pass through here at all.
- **What a program does once it runs is not seen.** The guards read the command, not the script, the build file, the package script or the code that it starts. A program that opens a secret file by itself, or pushes by itself, is not noticed.
- **The content of a file being written is not read.** Writing a script is an ordinary edit, and running it later is an ordinary command. Neither shows what the script does.
- **A name that only the shell knows is not seen.** Before running a command the shell fills in variables and wildcards. The guards see what was typed, and follow only some of these forms.
- **Text that reaches a shell through its input is not read.** The guards read a command given to a shell as an argument. They mostly do not read one that arrives through a pipe or from a file.
- **The guards do not protect their own files.** An agent can edit the hooks, or the settings that turn them on, like any other file. Claude Code may ask before some of those edits; the guards do not.
- **They also stop some harmless commands.** They decide by how a command looks, so one that only mentions a secret file, or an address that resembles one, may be denied. The message says the way out.

## Secrets guard

**Stops**: reading, searching, editing or naming in a command the files that usually hold secrets (environment files, private keys, the folders of SSH and of cloud tools, the credentials files of common programs), the usual commands of GitHub's and git's tools that print a credential, and recursive searches that would print a line of one of those files.

**Does not stop**:

- **A secret in a file with an ordinary name is not known.** It decides by the name of the file, and never opens it. A password in a notes file, in a settings file or in the credentials file of a program that is not on its list looks like any other text. A template of an environment file counts as harmless, even if somebody left a real value in it.
- **The same file under another name is not known.** A copy, or a link with an ordinary name, is judged by that name. Claude Code's own rules do follow links for the tool that reads files, but not for the commands a program runs.
- **The environment is not a file.** Passwords that are already in environment variables can be printed, all of them at once or one by one. Only the most direct way of asking for one is denied.
- **What other programs print is not looked at.** The tools of clouds, containers and clusters can show the secrets they manage, and the history of a repository shows the ones that were once committed. The guard does not read the output of any command.
- **Commands that take a whole folder take its secrets too.** Copying, packing or adding to git everything in a folder does not name the secret file inside it. The same goes for reading "all the files here" with a wildcard.
- **Only some searches are followed.** It looks at what the recursive searches of `grep`, `rg`, `git grep` and `findstr` would read. It does not do it for other search programs, for a search built by joining several commands, for a folder known only when the command runs, for the folders of dependencies and of git unless they are named, or for the `Grep` tool when it is given a folder. For this last one, Claude Code applies its own reading rules as far as it can.
- **What leaves the computer is not looked at.** Once a value is in the conversation, because you pasted it or a program printed it, nothing recognises it when it is sent somewhere.

**Use besides**: keep the secrets out of the reach of the agent's account, give it test credentials instead of the real ones, and replace any value that was ever shown in a conversation. To work with an environment file without showing its values there is `my-env`.

## Publish gate

**Stops**: it asks you before a merge of a pull request, before a push to `main` or `master`, or whose branch it cannot tell, and before a force push or one that deletes a branch. You can lift the first two for a while with `my-grant`, but not the last one. One kind of force push passes without a question, on purpose: the one with a lease that names its branch, when that is not `main` or `master`, as after a rebase. Git itself refuses it if somebody else pushed to that branch since your last `git fetch`.

**Does not stop**:

- **Only main and master are protected.** If your default branch has another name, or you deploy from another branch or from a tag, a push there passes.
- **Only the usual ways of publishing are known.** It knows git's push, the merge of GitHub's command line and some calls to GitHub's API. It does not know the rest of that API, nor another program that calls it, nor publishing a package, an image, a release or a deployment.
- **A variable is read as one word.** A push to `topic/` and a variable passes. What a variable or a command between `$(` and `)` will hold is not known, and the gate sees none of these three: a colon in it starts another destination; a blank, without quotes, starts one more branch; and if it is empty in front of a colon, the push deletes the branch that comes after.
- **Only the usual forms of a redirection are read.** One whose file or number is itself a piece of shell code with blanks or brackets in it may be taken for the name of a branch.
- **Only the usual changes made by the same command are followed.** When a command changes the folder, the branch or git's settings and then pushes, the gate follows it. It does not when a script or another program makes the change, when the folder changes later in a loop, inside `eval`, or between a function and its call, when another program gives the push its last words, when a subshell ends before the change, when the push runs in the background at the same time as the change, or when git's settings change in an unusual way (a whole section, a file they include, the home folder in front of the push).
- **An alias is not known.** A short name for a push, defined in git or in the shell, is read as an unknown command.
- **Work lost on this computer is not its business.** Throwing away changes, deleting files that git does not know and deleting a local branch pass without a question.
- **A command sent to another computer as one text is not read.** What a remote shell receives in quotes is text for this gate.
- **The temporary permission covers every repository.** While it lasts it is valid for all the agents of your account and all your repositories, and it lifts the questions of the remote gate too. Each use is shown and written down. Ask for a short time, and revoke it when you finish.
- **The temporary permission can be forged.** It is a file of your own user. The gate denies the obvious ways of creating it, but a program that writes files can write that one.

**Use besides**: branch protection on GitHub. It is the only one of these measures that does not depend on what the agent's computer says.

## Remote gate

**Stops**: it asks you before an agent runs a command, changes a file or controls a terminal on another computer linked in Herdr, before it types a command into the prompt of another agent or into a shell, and before it shows a local port to your private network.

**Does not stop**:

- **Only the computers linked in Herdr are known.** An `ssh` to any other computer is an ordinary command. So is one to a linked computer under an address that Herdr does not have.
- **Only some ways into another computer are known.** It knows Herdr's own command and `ssh`, `scp`, `sftp` and `rsync`. It does not know other remote shells, tools that manage many servers or remote containers, or a folder of the other computer mounted on this one.
- **Without Herdr the linked computers are not known.** The list of computers comes from Herdr. If it does not answer, an `ssh` to one of them passes. The commands of Herdr itself still ask.
- **Messages and reads are free.** An agent may write to an agent on the other computer, which may do what it is told, and may read files and terminals there. Each computer needs its own guards.
- **Only some ways of publishing a port are known.** It knows `my-web` and Tailscale. It does not know other tunnels, or a server that listens on every address of the computer.

**Use besides**: an SSH key for each use, limited on the other side to what it is for, another account there, and a firewall that decides who can reach each port.

## Shared checkout guard

**Stops**: it asks you before a command changes the branch or the commit of a folder in which another live agent of Herdr is working.

**Does not stop**:

- **Only a change of branch or commit is asked about.** Throwing away the changes of the folder, setting them aside, bringing in new commits, or two agents editing the same file pass without a question, although the other agent may lose work.
- **Only agents that Herdr sees in the folder are counted.** An agent or a person in another program, in a terminal of another computer, or whose terminal is in another folder while it edits here, does not count. It looks once, just before the command.
- **When it cannot tell, it lets the command pass.** This happens outside Herdr, when Herdr does not answer in time, and when the folder of the command is only known as it runs. The other three mostly ask, with exceptions such as the `ssh` of the remote gate when Herdr does not answer.
- **A command inside another command is not read.** It reads the command as it is typed, not the one given to another shell or started by another program.

**Use besides**: one git worktree for each agent, and frequent commits.
