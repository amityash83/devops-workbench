# Personal repo next to work repos: two GitHub accounts on one machine

*Learned: 10 Dec 2026 · Applies to: this notes folder (`~/code/devops-workbench`) pushed to a personal GitHub
account, while work repos keep using the work account*

## Problem

- Work repos (`<work-org>/*`) push with the work GitHub account and SSH key.
- This notes folder should go to a **personal** GitHub account.
- With one SSH key, git always signs in as the same account, so a push to the personal repo is refused, or goes
  out under the wrong identity.

## Cause

- All SSH connections to `github.com` pick up the same key.
- GitHub works out *who you are* from that key, not from the repo URL.
- The commit author (`user.email`) is a separate setting. It comes from the global git config unless a repo
  sets its own.

## Fix

### 1. A second SSH key for the personal account

```bash
ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519_personal -C "personal"
cat ~/.ssh/id_ed25519_personal.pub     # paste into personal GitHub → Settings → SSH and GPG keys
```
Only the `.pub` file is ever shared. The private key never leaves `~/.ssh`.

### 2. A host alias in `~/.ssh/config`

```
Host github-personal
  HostName github.com
  User git
  IdentityFile ~/.ssh/id_ed25519_personal
  IdentitiesOnly yes
```
- `github-personal` is just a name. SSH still connects to github.com, but with the personal key.
- `IdentitiesOnly yes` stops SSH from trying the work key first.
- Work repos keep using plain `github.com` and the work key, so nothing changes for them.

### 3. Set up the repo with its own identity

```bash
cd ~/code/devops-workbench
git init -b main
git config user.name  "<your name>"
git config user.email "<personal email or GitHub noreply address>"   # this repo only
git remote add origin git@github-personal:<personal-user>/devops-workbench.git
```
The GitHub repo must be **private**. Create it on github.com first, without a README, so the first push is clean.

### 4. `.gitignore` before the first commit

```
# real config and anything secret
config.env
*.env
!config.example.env
*.pem
*.key
*.pfx
*.p12
pass.txt
# local junk
__pycache__/
*.pyc
.DS_Store
```

### 5. Check before the first push

```bash
gitleaks dir ~/code/devops-workbench            # must find nothing (older gitleaks: gitleaks detect --no-git --source .)
git status --ignored                         # confirm config.env and keys are ignored
git add -A && git diff --cached --stat       # read the file list
grep -rnE '[0-9]{12}' --include='*.md' --include='*.env' .   # stray AWS account IDs?
git commit -m "Initial notes and tools"
git push -u origin main
```

## Result / check

```bash
ssh -T git@github-personal    # "Hi <personal-user>! …"
ssh -T git@github.com         # "Hi <work-user>! …"
git -C ~/code/devops-workbench config user.email               # personal
git -C ~/code/<work-repo> config user.email                 # work
```

## Good to know

- **Company content:** keep the repo generic: no employer, client, product or project names, hosts or IDs
  (they go in the local `config.env` / `context.md`). Check that company policy allows even generic work notes
  in a personal account. Never push `~/.config/workbench/config.env`,
  `~/.config/workbench/context.md`, certificates, keys, logs, or any customer or personal data.
- **Clone on a new machine:** `git clone git@github-personal:<personal-user>/devops-workbench.git ~/code/devops-workbench`,
  then follow [tools/local-scripts.md](../tools/local-scripts.md) → *New machine setup*.
- **Wrong author on a commit?** Before pushing: `git commit --amend --reset-author --no-edit`, after fixing
  `user.email`.
- **HTTPS instead of SSH:** the GitHub CLI can hold two accounts (`gh auth login`, then `gh auth switch`), but
  you have to remember to switch. The SSH alias picks the right account automatically, so prefer it.
- **Optional safety net:** `git config --global user.useConfigOnly true` and remove the global `user.email`.
  Git then refuses to commit in any repo without its own identity, so nothing goes out under the wrong one.
  The catch is that every work repo then needs its own `user.email`.
