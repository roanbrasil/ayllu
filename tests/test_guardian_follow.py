import unittest
from unittest.mock import patch

from ayllu_core.cli import guardian


class GuardianFollow(unittest.TestCase):
    def test_exclusive_recovery(self):
        args = "guardian --repo . --thread pilot --plan checks --watch-qwen --operations-plan ops --follow-branch main"
        with (
            patch("sys.argv", args.split()),
            patch.object(guardian, "Goals") as goals,
            patch("ayllu_core.cli.recover.run") as run,
        ):
            goals.return_value.transaction.return_value.__enter__.return_value = {
                "project": str(guardian.Path.cwd())
            }
            guardian.main()
            run.assert_called_once()
            options, store, _ = run.call_args.args
            self.assertIs(store, goals.return_value)
            self.assertEqual(options.branch, "main")
            self.assertFalse(options.once)

    def test_explicit_recovery_units(self):
        args = "guardian --repo . --thread pilot --plan checks --watch-qwen --operations-plan ops --follow-branch main --recover-unit codex=ayllu-lab-codex.service"
        with (
            patch("sys.argv", args.split()),
            patch.object(guardian, "Goals") as goals,
            patch("ayllu_core.cli.recover.run") as run,
        ):
            goals.return_value.transaction.return_value.__enter__.return_value = {
                "project": str(guardian.Path.cwd())
            }
            guardian.main()
            self.assertEqual(
                run.call_args.args[0].supervised_units,
                [("codex", "ayllu-lab-codex.service")],
            )
