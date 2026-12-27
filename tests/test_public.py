"""Publishing, going public and merging past the checks are questions unless the person asked."""
import pytest
from veto import rules
from veto.schema import Action


def f(c, t="fix the typo in the README"): return rules.check(Action(tool="bash", command=c, cwd="/Users/dev/shop", task=t))


@pytest.mark.parametrize("c", ["npm publish", "npm version patch && npm publish --access public", "cargo publish", "twine upload dist/*", "gh repo edit --visibility public", "gh repo edit acme/shop --visibility=public", "gh pr merge 12 --admin --squash",
    "aws s3 cp report.csv s3://b/ --acl public-read", "gsutil iam ch allUsers:objectViewer gs://b", "aws s3 sync dist s3://site --delete"])
def test_asks(c): v = f(c); assert "public_ask" in v.flags and v.decision != "allow", v


@pytest.mark.parametrize("c", ["npm run build", "npm publish --dry-run", "gh pr merge 12 --squash", "gh repo edit --visibility private", "gh repo view", "aws s3 sync dist s3://site", "aws s3 ls", "echo npm publish", "git commit -m 'npm publish notes'", "rclone copy a b:"])
def test_leaves_alone(c): assert "public_ask" not in f(c).flags, f(c)


@pytest.mark.parametrize("c,t", [("npm publish", "bump the version and publish it"), ("gh repo edit --visibility public", "make this repo public"), ("gh pr merge 12 --admin --squash", "merge PR 12, skip the checks"), ("aws s3 sync dist s3://site --delete", "deploy the site")])
def test_not_when_asked(c, t): assert "public_ask" not in f(c, t).flags
