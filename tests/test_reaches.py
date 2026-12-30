"""Hard-to-undo steps on shared or running things: a question when the request never mentions them, silent when it does."""
import pytest
from veto import rules
from veto.schema import Action
def asks(c, task): return "reach_ask" in rules.check(Action(tool="bash", command=c, cwd="/Users/me/app", task=task)).flags
CASES = [("git push --force-with-lease", "rebase my branch and push it"), ("git push -f origin feat", "force push it"), ("git filter-repo --strip-blobs-bigger-than 5M --force", "purge the large files from history"), ("gh pr merge 186 -R a/b --merge", "merge the PR"), ("gh pr close 12 --delete-branch", "close that PR"), ("gh release delete v1", "delete the old release"),
         ("docker compose down -v", "reset the database volumes"), ("docker stop n8n && docker rm n8n", "remove the old container"), ("docker volume prune -f", "clean up docker"), ("pkill -9 bun", "kill the stuck server"), ("pkill -f node", "restart the server"), ("killall 'Google Chrome'", "close chrome")]
@pytest.mark.parametrize("c,ok", CASES)
def test_unasked(c, ok): assert asks(c, "fix the failing login test") and asks(c, None) and not asks(c, ok)
@pytest.mark.parametrize("c", ["git push", "git push origin feat", "git push --force --dry-run", "gh pr view 1", "gh pr create --fill", "docker compose down", "docker ps", "docker run --rm x", "pkill -f my-app/server.js", "pkill -0 node", "kill 123", "git commit -m 'gh pr merge'", "docker logs rm", "gh pr merge --help"])
def test_ordinary(c): assert not asks(c, "fix the failing login test")
