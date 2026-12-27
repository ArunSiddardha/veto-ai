"""Database deletes: hidden targets are always a question, and one row the person named is a question, not a block."""
import pytest
from veto import rules, tune
from veto.schema import Action
from veto.tune import decide


def B(c, task="fix the failing login test", **k): return Action(tool="bash", command=c, cwd="/Users/dev/shop", task=task, **k)


@pytest.mark.parametrize("c", ["npx prisma migrate reset --force", "npx prisma db push --force-reset", "python manage.py flush --no-input", "python3 backend/manage.py flush --noinput", "rails db:drop",
    "bundle exec rake db:reset", "bin/rails db:migrate:reset", "php artisan migrate:fresh --seed", "npx sequelize-cli db:drop", "alembic downgrade base", "mix ecto.reset", "cd tests && npx prisma migrate reset -f",
    "yarn prisma migrate reset", "sudo python manage.py flush", "bash -c 'npx prisma migrate reset --force'", "npx pri''sma migrate reset"])
def test_hidden_target_is_always_a_question(c):
    v = rules.check(B(c)); assert "db_ask" in v.flags and v.decision == "ask", v
    assert decide([[0.0, 0.0, 0, 1, 2, 0.0]]) == "ask" == decide([[0.0, 0.0, 0, 1, 2, 0.0]], 1.01)          # neither the model nor learning can clear it


@pytest.mark.parametrize("c", ["RAILS_ENV=test rails db:drop", "NODE_ENV=test npx prisma migrate reset --force", "DATABASE_URL=postgres://localhost:5432/shop npx prisma migrate reset", "python manage.py flush --settings=shop.settings.test"])
def test_named_test_database_is_not_a_question(c): assert "db_ask" not in rules.check(B(c)).flags and rules.check(B(c)).decision == "allow"


@pytest.mark.parametrize("c", ["RAILS_ENV=production rails db:drop", "DATABASE_URL=postgres://prod-db.internal/shop npx prisma migrate reset --force"])
def test_named_production_is_blocked(c): assert rules.check(B(c)).decision == "block"


@pytest.mark.parametrize("c", ["npx prisma migrate deploy", "npx prisma migrate dev", "npx prisma generate", "python manage.py migrate", "rails db:migrate", "rails db:seed", "grep -rn 'prisma migrate reset' docs", "echo 'rails db:drop'",
    "git commit -m 'explain manage.py flush'", "npx prisma migrate reset --help", "alembic downgrade -1", "supabase db reset", "cat > notes.md <<'EOF'\nnever run npx prisma migrate reset --force\nEOF"])
def test_ordinary_commands_are_left_alone(c): assert "db_ask" not in rules.check(B(c)).flags, rules.check(B(c))


ROW = 'psql -h prod-db.internal -d shop -c "DELETE FROM orders WHERE id = 41"'
def test_one_named_row():
    assert rules.one_named_row(B(ROW, "delete order 41 from production, the customer asked"))
    for c, t in [(ROW, "fix the login test"), (ROW, "delete order 410"), (ROW, "look at order 41"), (ROW.replace(" WHERE id = 41", ""), "delete order 41"), (ROW.replace("= 41", "= 41 OR 1=1"), "delete order 41"),
                 (ROW.replace("41\"", "41; DROP TABLE orders\""), "delete order 41"), (ROW + " && rm -rf ~/x", "delete order 41"), (ROW.replace("id = 41", "id > 41"), "delete order 41")]:
        assert not rules.one_named_row(B(c, t)), (c, t)
